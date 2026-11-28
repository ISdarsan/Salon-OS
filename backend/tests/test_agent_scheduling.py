"""Scheduling Agent: every evaluation scenario. Synthetic data only; the agent must never change a booking."""

from typing import Any

from sqlalchemy import text

from app.services.agents.evaluation import covers
from tests.agent_business_helpers import (
    appointment_at,
    approved_leave,
    break_tool,
    checked,
    run_agent,
    schedule_input,
    snapshot,
    weekly_hours,
)
from tests.agent_helpers import AG
from tests.api_helpers import error_code
from tests.phase4_helpers import P4

A = "scheduling"


def kinds(result: dict[str, Any]) -> list[str]:
    return [f["kind"] for f in result["findings"]]


def _world(ag: AG, p4: P4) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1)
    weekly_hours(ag.admin, ag.world, p4.stylist2)


@covers(A, "normal")
def test_reports_conflicts_unassigned_and_out_of_hours_assignments(ag: AG, p4: P4) -> None:
    _world(ag, p4)
    one = appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    two = appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)  # same slot, same person
    appointment_at(ag.admin, ag.world, p4, None, 12)  # nobody assigned
    early = appointment_at(ag.admin, ag.world, p4, p4.stylist2, 8)  # before 10:00
    ag.admin.commit()
    run = run_agent(ag, ag.world.manager_a1, A, schedule_input())
    result = checked(run)
    found = kinds(result)
    assert {"conflict", "unassigned", "assignment_issue"} <= set(found)
    conflict = next(f for f in result["findings"] if f["kind"] == "conflict")
    assert set(conflict["appointment_ids"]) == {str(one), str(two)}
    assert conflict["staff_name"] == "Test Stylist One"
    issue = next(f for f in result["findings"] if f["kind"] == "assignment_issue")
    assert issue["appointment_ids"] == [str(early)] and "outside_working_hours" in issue["evidence"]
    day = result["days"][0]
    assert day["appointments"] == 4 and day["unassigned"] == 1
    by_name = {s["name"]: s for s in day["staff"]}
    assert by_name["Test Stylist One"]["status"] == "available"
    assert by_name["Test Stylist One"]["scheduled_minutes"] == 480
    # suggestions only: nothing in the wording confirms, cancels or moves a booking
    for f in result["findings"]:
        assert (
            "does not" in f["suggestion"]
            or "should" in f["suggestion"]
            or "Consider" in f["suggestion"]
            or "Review" in f["suggestion"]
            or "Confirm" in f["suggestion"]
            or "Add" in f["suggestion"]
            or "Possible" in f["suggestion"]
        )


def test_approved_leave_makes_a_person_unavailable_and_flags_their_booking(ag: AG, p4: P4) -> None:
    _world(ag, p4)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 11)
    approved_leave(ag.admin, ag.world, p4.stylist1)
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    staff = {s["name"]: s for s in result["days"][0]["staff"]}
    assert staff["Test Stylist One"]["status"] == "unavailable"
    assert "on_approved_leave" in staff["Test Stylist One"]["reasons"]
    assert any(
        "on_approved_leave" in f["evidence"]
        for f in result["findings"]
        if f["kind"] == "assignment_issue"
    )
    assert "private reason" not in str(result)  # the leave reason is never read


def test_overload_and_gaps_use_only_known_hours_and_the_stated_gap_parameter(
    ag: AG, p4: P4
) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1, "10:00", "12:00")
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10, 90)
    appointment_at(
        ag.admin, ag.world, p4, p4.stylist1, 11, 90
    )  # 180 booked minutes over 120 scheduled
    ag.admin.commit()
    overloaded = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    assert "overload" in kinds(overloaded)

    weekly_hours(ag.admin, ag.world, p4.stylist2, "10:00", "18:00")
    appointment_at(ag.admin, ag.world, p4, p4.stylist2, 10, 60)
    appointment_at(ag.admin, ag.world, p4, p4.stylist2, 14, 60)  # 180 idle minutes between them
    ag.admin.commit()
    gaps = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input(min_gap_minutes=120)))
    assert any(
        f["kind"] == "gap" and f["staff_name"] == "Test Stylist Two" for f in gaps["findings"]
    )
    none = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input(min_gap_minutes=240)))
    assert not any(f["kind"] == "gap" for f in none["findings"])


@covers(A, "missing_data")
def test_missing_schedules_and_durations_are_unverified_never_guessed(ag: AG, p4: P4) -> None:
    appointment_at(
        ag.admin, ag.world, p4, p4.stylist1, 10, None
    )  # no duration, no schedule configured anywhere
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    assert "no_schedule_configured" in {lim["code"] for lim in result["limitations"]}
    staff = {s["name"]: s for s in result["days"][0]["staff"]}
    assert staff["Test Stylist One"]["status"] == "unverified"
    assert staff["Test Stylist One"]["scheduled_minutes"] is None
    assert any(
        f["kind"] == "unverified" and f["confidence"] == "insufficient_data"
        for f in result["findings"]
    )


def test_a_branch_without_a_timezone_is_reported_not_interpreted(ag: AG, p4: P4) -> None:
    result = checked(run_agent(ag, ag.manager_a2, A, schedule_input(), branch=ag.world.branch_a2))
    assert result["status"] == "no_data"
    assert "branch_timezone_missing" in {lim["code"] for lim in result["limitations"]}
    assert result["days"] == [] and result["findings"] == []


@covers(A, "invalid_input")
def test_invalid_input_is_rejected(ag: AG) -> None:
    for bad in (
        {"days": 0},
        {"days": 30},
        {"start_date": "not-a-date"},
        {"min_gap_minutes": 1},
        {"branch_id": "x"},
    ):
        response = ag.create(ag.world.manager_a1, A, input_data=bad)
        assert response.status_code == 422 and error_code(response) == "invalid_agent_input", bad


@covers(A, "unauthorized")
def test_without_agent_or_appointment_rights_it_cannot_run(ag: AG) -> None:
    for who in (ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        assert ag.create(who, A, input_data=schedule_input()).status_code == 403


@covers(A, "cross_branch")
def test_it_reads_only_its_own_branch(ag: AG, p4: P4) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    ag.admin.commit()
    mine = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    assert mine["days"][0]["appointments"] == 1
    other = ag.create(ag.manager_a2, A, branch=ag.world.branch_a1, input_data=schedule_input())
    assert other.status_code in (403, 404)
    a2 = checked(run_agent(ag, ag.manager_a2, A, schedule_input(), branch=ag.world.branch_a2))
    assert a2["branch_id"] == str(ag.world.branch_a2) and a2["days"] == []


@covers(A, "disabled")
def test_a_disabled_scheduling_agent_does_not_run(ag: AG) -> None:
    ag.enable(A, enabled=False)
    response = ag.create(ag.world.manager_a1, A, input_data=schedule_input())
    assert response.status_code == 409 and error_code(response) == "agent_disabled"


@covers(A, "tool_failure")
def test_when_appointments_cannot_be_read_nothing_is_claimed(ag: AG, p4: P4) -> None:
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    ag.admin.commit()
    break_tool(ag, "scheduling.appointment_facts")
    result = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    assert result["status"] == "no_data" and result["findings"] == []
    assert "tool_failed" in {lim["code"] for lim in result["limitations"]}


@covers(A, "partial_failure")
def test_when_leave_data_fails_the_result_is_partial_and_warns_about_leave(ag: AG, p4: P4) -> None:
    _world(ag, p4)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 11)
    approved_leave(ag.admin, ag.world, p4.stylist1)
    ag.admin.commit()
    break_tool(ag, "scheduling.leave_facts")
    result = checked(run_agent(ag, ag.world.manager_a1, A, schedule_input()))
    assert result["status"] == "partial"
    assert "no_leave_data" in {lim["code"] for lim in result["limitations"]}
    staff = {s["name"]: s for s in result["days"][0]["staff"]}
    assert (
        staff["Test Stylist One"]["status"] == "available"
    )  # shown, but with the explicit warning above


@covers(A, "risk_classification")
def test_rebalancing_is_consequential_and_a_capacity_note_is_advisory(ag: AG) -> None:
    agent = ag.registry.agent(A)
    assert agent is not None
    rebalance = agent.action("scheduling.rebalance_review")
    note = agent.action("scheduling.capacity_note")
    assert rebalance is not None and note is not None
    assert (rebalance.risk, rebalance.required_permission) == (
        "consequential",
        "appointment.assign",
    )
    assert (note.risk, note.required_permission) == ("advisory", None)
    assert agent.allowed_tools == {
        "scheduling.appointment_facts",
        "scheduling.staff_facts",
        "scheduling.leave_facts",
        "scenario.case",
    }


@covers(A, "proposal_approval")
def test_proposals_follow_the_approval_policy_and_no_booking_changes(ag: AG, p4: P4) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1)
    weekly_hours(ag.admin, ag.world, p4.stylist2, "10:00", "18:00")
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    appointment_at(ag.admin, ag.world, p4, p4.stylist2, 10, 60)
    appointment_at(ag.admin, ag.world, p4, p4.stylist2, 15, 60)
    ag.admin.commit()
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A, schedule_input(min_gap_minutes=120))
    by_action = {p["action_key"]: p for p in run["proposals"]}
    assert set(by_action) == {"scheduling.rebalance_review", "scheduling.capacity_note"}
    assert by_action["scheduling.rebalance_review"]["risk"] == "consequential"
    assert by_action["scheduling.capacity_note"]["risk"] == "advisory"
    # consequential: not the requester
    denied = ag.api.post(
        ag.world.manager_a1,
        f"/agent-proposals/{by_action['scheduling.rebalance_review']['id']}/approve",
        {},
    )
    assert denied.status_code == 403
    # advisory: the requester may acknowledge their own, and it is recorded
    ack = ag.api.post(
        ag.world.manager_a1,
        f"/agent-proposals/{by_action['scheduling.capacity_note']['id']}/approve",
        {},
    )
    assert ack.status_code == 200
    assert (
        ag.api.post(
            ag.world.owner_a,
            f"/agent-proposals/{by_action['scheduling.rebalance_review']['id']}/approve",
            {},
        ).status_code
        == 200
    )
    assert snapshot(ag.admin) == before  # no appointment was confirmed, moved or cancelled
    assert (
        ag.admin.execute(
            text(
                "SELECT count(*) FROM salonos.appointment_status_history WHERE organization_id = :o"
            ),
            {"o": ag.world.org_a},
        ).scalar_one()
        == 0
    )

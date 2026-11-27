"""Quality Agent: every evaluation scenario. It reports branch patterns only and never judges individuals."""

import json

from sqlalchemy import text

from app.services.agents.evaluation import covers
from tests.agent_business_helpers import (
    break_tool,
    checked,
    complaint,
    done_appointment,
    review,
    run_agent,
    snapshot,
)
from tests.agent_helpers import AG
from tests.api_helpers import error_code
from tests.phase4_helpers import P4

A = "quality"
SECRET_TEXT = "Synthetic private description that must never reach an agent result"


def _repeat(ag: AG, p4: P4, n: int, **kw: object) -> None:
    for _ in range(n):
        complaint(ag.admin, ag.world, p4, service=p4.svc_known, staff=p4.stylist1, **kw)  # type: ignore[arg-type]
    ag.admin.commit()


@covers(A, "normal")
def test_recurring_complaints_become_a_labelled_inference_with_sample_size(ag: AG, p4: P4) -> None:
    _repeat(ag, p4, 4)
    complaint(ag.admin, ag.world, p4, "Staff behaviour", service=p4.svc_known)
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    observed = result["observed"]
    assert observed["complaints_total"] == 5 and observed["complaints_open"] == 5
    patterns = {(p["kind"], p["subject"]): p for p in result["inferred_patterns"]}
    category = patterns[("recurring_category", "Service quality")]
    assert category["sample_size"] == 4 and category["confidence"] == "low"  # 4 < 2 x minimum
    assert "not cause" in category["caveat"]
    assert (
        "recurring_category",
        "Staff behaviour",
    ) not in patterns  # one complaint is not a pattern
    assert ("recurring_service", "Known Duration Service") in patterns
    assert (
        observed["customers_with_repeat_complaints"] == 1
    )  # the same synthetic customer complained 5 times


def test_a_single_complaint_is_never_called_a_pattern(ag: AG, p4: P4) -> None:
    _repeat(ag, p4, 1)
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["inferred_patterns"] == []
    assert "few_complaints" in {lim["code"] for lim in result["limitations"]}


def test_low_rated_service_needs_enough_reviews_before_an_average_exists(ag: AG, p4: P4) -> None:
    for day in range(1, 5):
        review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, day), 2)
    ag.admin.commit()
    few = checked(run_agent(ag, ag.world.manager_a1, A))
    assert few["observed"]["average_rating"] is None and few["observed"]["reviews_total"] == 4
    assert "few_reviews" in {lim["code"] for lim in few["limitations"]}
    review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 5), 3)
    ag.admin.commit()
    enough = checked(run_agent(ag, ag.world.manager_a1, A))
    assert enough["observed"]["average_rating"] == 2.2
    low = [p for p in enough["inferred_patterns"] if p["kind"] == "low_rated_service"]
    assert low and low[0]["sample_size"] == 5 and "cut-off" in low[0]["caveat"]


def test_unpublished_reviews_are_not_counted(ag: AG, p4: P4) -> None:
    for day in range(1, 7):
        review(
            ag.admin,
            ag.world,
            p4,
            done_appointment(ag.admin, ag.world, p4, day),
            1,
            status="HIDDEN",
        )
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["observed"]["reviews_total"] == 0


def test_no_individual_staff_figures_and_minimal_personal_data(ag: AG, p4: P4) -> None:
    _repeat(ag, p4, 5)
    run = run_agent(ag, ag.world.manager_a1, A)
    result = checked(run)
    blob = json.dumps(run, default=str)
    assert (
        str(p4.stylist1) not in blob and "Test Stylist One" not in blob
    )  # no staff id or name anywhere
    assert (
        SECRET_TEXT not in blob and "Synthetic subject" not in blob
    )  # no complaint text or subject
    assert (
        "Test Walk In Customer" not in blob and str(p4.customer) not in blob
    )  # no customer identity
    assert "no_individual_assessment" in {lim["code"] for lim in result["limitations"]}
    assert not any(k.startswith("staff") for k in result["observed"])
    for pattern in result["inferred_patterns"]:
        text_ = json.dumps(pattern).lower()
        assert "discipline" not in text_ and "blame" not in text_ and "fire" not in text_


@covers(A, "missing_data")
def test_no_records_gives_an_honest_empty_report(ag: AG) -> None:
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["status"] == "no_data" and result["inferred_patterns"] == []
    assert result["observed"]["complaints_total"] == 0


@covers(A, "invalid_input")
def test_invalid_input_is_rejected(ag: AG) -> None:
    for bad in (
        {"window_days": 1},
        {"window_days": 1000},
        {"window_days": "many"},
        {"staff_id": "x"},
    ):
        response = ag.create(ag.world.manager_a1, A, input_data=bad)
        assert response.status_code == 422 and error_code(response) == "invalid_agent_input", bad


@covers(A, "unauthorized")
def test_without_the_complaint_right_it_cannot_run(ag: AG) -> None:
    for who in (ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        assert ag.create(who, A).status_code == 403


@covers(A, "cross_branch")
def test_other_branches_complaints_are_invisible(ag: AG, p4: P4) -> None:
    for _ in range(4):
        complaint(ag.admin, ag.world, p4, branch=ag.world.branch_a2)
    ag.admin.commit()
    mine = checked(run_agent(ag, ag.world.manager_a1, A))
    assert mine["observed"]["complaints_total"] == 0
    other = checked(run_agent(ag, ag.manager_a2, A, branch=ag.world.branch_a2))
    assert other["observed"]["complaints_total"] == 4
    assert ag.create(ag.manager_a2, A, branch=ag.world.branch_a1).status_code in (403, 404)


@covers(A, "disabled")
def test_disabled_quality_agent_does_not_run(ag: AG) -> None:
    ag.enable(A, enabled=False)
    response = ag.create(ag.world.manager_a1, A)
    assert response.status_code == 409 and error_code(response) == "agent_disabled"


@covers(A, "tool_failure")
def test_when_neither_source_can_be_read_nothing_is_claimed(ag: AG, p4: P4) -> None:
    _repeat(ag, p4, 5)
    break_tool(ag, "quality.complaint_stats")
    break_tool(ag, "quality.review_stats")
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["status"] == "no_data" and result["inferred_patterns"] == []
    assert {lim["code"] for lim in result["limitations"]} >= {"tool_failed"}


@covers(A, "partial_failure")
def test_when_reviews_fail_complaints_still_report_and_the_gap_is_stated(ag: AG, p4: P4) -> None:
    _repeat(ag, p4, 4)
    break_tool(ag, "quality.review_stats")
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["status"] == "partial"
    assert result["observed"]["complaints_total"] == 4 and result["observed"]["reviews_total"] == 0
    assert any(
        lim["code"] == "tool_failed" and "review_stats" in lim["message"]
        for lim in result["limitations"]
    )


@covers(A, "risk_classification")
def test_the_only_action_is_an_advisory_review_with_no_person_directed_action(ag: AG) -> None:
    agent = ag.registry.agent(A)
    assert agent is not None
    assert {k: v.risk for k, v in agent.proposable_actions.items()} == {
        "quality.pattern_review": "advisory"
    }
    assert agent.allowed_tools == {
        "quality.complaint_stats",
        "quality.review_stats",
        "scenario.case",
    }


@covers(A, "proposal_approval")
def test_the_requester_may_acknowledge_an_advisory_pattern_and_it_is_audited(
    ag: AG, p4: P4
) -> None:
    _repeat(ag, p4, 3)
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A)
    proposal = run["proposals"][0]
    assert proposal["risk"] == "advisory"
    assert (
        ag.api.post(
            ag.world.manager_a1, f"/agent-proposals/{proposal['id']}/approve", {}
        ).status_code
        == 200
    )
    audit = ag.admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.proposal.approved' AND resource_id = :r"
        ),
        {"r": proposal["id"]},
    ).one()[0]
    assert audit["self_decided"] is True and audit["executed"] is False
    assert snapshot(ag.admin) == before  # no complaint was edited, closed or reassigned

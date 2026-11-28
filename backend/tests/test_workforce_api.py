"""Schedules, attendance, leave and notifications through the API."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code
from tests.helpers import KeyPair, World
from tests.phase4_helpers import P4, at, monday

DAY = monday()


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


def monday_pattern(world: World, **extra: Any) -> dict[str, Any]:
    return {
        "branch_id": str(world.branch_a1),
        "effective_from": "2031-01-01",
        "days": [
            {
                "weekday": 1,
                "start_time": "10:00:00",
                "end_time": "18:00:00",
                "breaks": [{"start_time": "13:00:00", "end_time": "14:00:00"}],
            }
        ],
        **extra,
    }


# =========================================================================== schedules
def test_nothing_is_seeded_and_unconfigured_people_are_flagged(
    api: Api, world: World, p4: P4
) -> None:
    overview = api.get(world.manager_a1, f"/branches/{world.branch_a1}/schedules").json()
    assert overview and all(
        not row["schedule_configured"] and row["rows"] == [] for row in overview
    )


def test_managers_set_weekly_schedules_with_breaks(api: Api, world: World, p4: P4) -> None:
    response = api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", monday_pattern(world))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["schedule_configured"] is True
    assert [(r["weekday"], r["start_time"], r["end_time"]) for r in data["rows"]] == [
        (1, "10:00:00", "18:00:00")
    ]
    assert data["rows"][0]["breaks"] == [{"start_time": "13:00:00", "end_time": "14:00:00"}]


def test_schedule_changes_keep_history_by_end_dating(api: Api, world: World, p4: P4) -> None:
    api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", monday_pattern(world))
    later = monday_pattern(world, effective_from="2031-06-01")
    later["days"] = [{"weekday": 2, "start_time": "08:00:00", "end_time": "12:00:00", "breaks": []}]
    rows = api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", later).json()["rows"]
    by_day = {r["weekday"]: r for r in rows}
    assert by_day[1]["effective_to"] == "2031-05-31"  # the old pattern ended the day before
    assert by_day[2]["effective_from"] == "2031-06-01" and by_day[2]["effective_to"] is None
    # re-submitting for the same start date replaces rather than duplicates
    again = api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", later).json()["rows"]
    assert len([r for r in again if r["weekday"] == 2]) == 1


def test_schedule_validation(api: Api, world: World, p4: P4) -> None:
    path = f"/staff/{p4.stylist1}/schedule"
    reversed_hours = monday_pattern(world)
    reversed_hours["days"][0]["end_time"] = "09:00:00"
    assert api.put(world.manager_a1, path, reversed_hours).status_code == 422
    stray_break = monday_pattern(world)
    stray_break["days"][0]["breaks"] = [{"start_time": "08:00:00", "end_time": "09:00:00"}]
    assert api.put(world.manager_a1, path, stray_break).status_code == 422
    twice = monday_pattern(world)
    twice["days"] = twice["days"] * 2
    assert api.put(world.manager_a1, path, twice).status_code == 422
    bad_day = monday_pattern(world)
    bad_day["days"][0]["weekday"] = 8
    assert api.put(world.manager_a1, path, bad_day).status_code == 422
    assert (
        api.put(world.manager_a1, path, monday_pattern(world, days=[])).status_code == 200
    )  # "not working here"


def test_only_schedule_managers_of_that_branch_can_write(api: Api, world: World, p4: P4) -> None:
    path = f"/staff/{p4.stylist1}/schedule"
    for who in (p4.reception, world.staff_a1, world.customer_a, world.accountant_a_all):
        assert api.put(who, path, monday_pattern(world)).status_code == 403, who.email
    # a manager of branch A1 has no rights on branch A2
    a2 = monday_pattern(world, branch_id=str(world.branch_a2))
    assert api.put(world.manager_a1, f"/staff/{p4.stylist_a2}/schedule", a2).status_code == 403
    # a person must be assigned to the branch being scheduled
    assert (
        api.put(
            world.manager_a1, f"/staff/{p4.stylist_a2}/schedule", monday_pattern(world)
        ).status_code
        == 422
    )
    assert api.put(world.owner_a, f"/staff/{p4.stylist_a2}/schedule", a2).status_code == 200


def test_overrides_day_off_and_custom_hours(api: Api, world: World, p4: P4) -> None:
    path = f"/staff/{p4.stylist1}/schedule-overrides"
    off = api.post(
        world.manager_a1,
        path,
        {
            "branch_id": str(world.branch_a1),
            "on_date": "2031-03-03",
            "kind": "day_off",
            "reason": "Training",
        },
    )
    assert off.status_code == 201, off.text
    assert (
        api.post(
            world.manager_a1,
            path,
            {"branch_id": str(world.branch_a1), "on_date": "2031-03-03", "kind": "day_off"},
        ).status_code
        == 409
    )
    assert (
        api.post(
            world.manager_a1,
            path,
            {
                "branch_id": str(world.branch_a1),
                "on_date": "2031-03-04",
                "kind": "day_off",
                "start_time": "09:00:00",
            },
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.manager_a1,
            path,
            {
                "branch_id": str(world.branch_a1),
                "on_date": "2031-03-04",
                "kind": "custom_hours",
                "start_time": "12:00:00",
                "end_time": "10:00:00",
            },
        ).status_code
        == 422
    )
    assert (
        api.post(
            p4.reception,
            path,
            {"branch_id": str(world.branch_a1), "on_date": "2031-03-05", "kind": "day_off"},
        ).status_code
        == 403
    )

    # the day off changes availability; cancelling it restores the (unverified) state
    api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", monday_pattern(world))

    def check() -> dict[str, Any]:
        return {
            c["staff_id"]: c
            for c in api.get(
                p4.reception,
                f"/branches/{world.branch_a1}/availability",
                starts_at=at(DAY, 11),
                services=[str(p4.svc_known)],
            ).json()["candidates"]
        }

    assert "day_off_override" in check()[str(p4.stylist1)]["reasons"]
    assert (
        api.post(world.manager_a1, f"/schedule-overrides/{off.json()['id']}/cancel", {}).json()[
            "status"
        ]
        == "cancelled"
    )
    assert check()[str(p4.stylist1)]["status"] == "available"
    overview = api.get(
        world.manager_a1, f"/branches/{world.branch_a1}/schedules", staff_id=str(p4.stylist1)
    ).json()
    assert overview[0]["overrides"] == []


def test_staff_see_only_their_own_schedule(api: Api, world: World, p4: P4) -> None:
    api.put(world.manager_a1, f"/staff/{p4.self_staff}/schedule", monday_pattern(world))
    api.put(world.manager_a1, f"/staff/{p4.stylist1}/schedule", monday_pattern(world))
    mine = api.get(world.staff_a1, f"/branches/{world.branch_a1}/schedules").json()
    assert [s["staff_id"] for s in mine] == [str(p4.self_staff)]
    # asking for a colleague still only returns oneself
    sneaky = api.get(
        world.staff_a1, f"/branches/{world.branch_a1}/schedules", staff_id=str(p4.stylist1)
    ).json()
    assert [s["staff_id"] for s in sneaky] == [str(p4.self_staff)]
    assert len(api.get(p4.reception, f"/branches/{world.branch_a1}/schedules").json()) >= 4
    assert api.get(p4.reception_a2, f"/branches/{world.branch_a1}/schedules").status_code in (
        403,
        404,
    )


def test_branch_timezone_is_validated_and_owner_only(api: Api, world: World) -> None:
    path = f"/branches/{world.branch_a2}/settings"
    assert api.patch(world.owner_a, path, {"timezone": "Not/AZone"}).status_code == 422
    assert api.patch(world.manager_a1, path, {"timezone": "Asia/Kolkata"}).status_code == 403
    ok = api.patch(world.owner_a, path, {"timezone": "Asia/Kolkata"})
    assert ok.status_code == 200 and ok.json()["timezone"] == "Asia/Kolkata"
    assert api.patch(world.owner_a, path, {"timezone": None}).json()["timezone"] is None
    assert api.patch(world.owner_b, path, {"timezone": "Asia/Kolkata"}).status_code == 403


# =========================================================================== attendance
def punch(api: Api, who: Any, world: World, kind: str, branch: uuid.UUID | None = None) -> Any:
    return api.post(who, f"/attendance/punch-{kind}", {"branch_id": str(branch or world.branch_a1)})


def test_punch_in_and_out_cycle(api: Api, world: World, p4: P4) -> None:
    opened = punch(api, world.staff_a1, world, "in")
    assert opened.status_code == 201, opened.text
    data = opened.json()
    assert data["status"] == "PRESENT" and data["punched_out_at"] is None
    assert data["timezone"] == "Asia/Kolkata" and data["source"] == "self"
    # presence is NOT verified and no location is stored
    assert data["presence_verified"] is False and data["location_status"] == "not_collected"
    assert api.get(world.staff_a1, "/attendance/open").json()["id"] == data["id"]

    closed = punch(api, world.staff_a1, world, "out")
    assert closed.status_code == 200 and closed.json()["punched_out_at"] > data["punched_in_at"]
    assert api.get(world.staff_a1, "/attendance/open").json() is None
    # a new session can start after closing the previous one
    assert punch(api, world.staff_a1, world, "in").status_code == 201


def test_duplicate_punch_in_and_orphan_punch_out_are_rejected(
    api: Api, world: World, p4: P4
) -> None:
    assert error_code(punch(api, world.staff_a1, world, "out")) == "not_punched_in"
    punch(api, world.staff_a1, world, "in")
    again = punch(api, world.staff_a1, world, "in")
    assert again.status_code == 409 and error_code(again) == "already_punched_in"
    punch(api, world.staff_a1, world, "out")
    assert error_code(punch(api, world.staff_a1, world, "out")) == "not_punched_in"


def test_only_staff_assigned_to_a_branch_can_punch_there(api: Api, world: World, p4: P4) -> None:
    assert (
        punch(api, world.staff_a1, world, "in", world.branch_a2).status_code == 403
    )  # no grant at A2
    for who in (world.customer_a, p4.reception, world.accountant_a_all):
        assert punch(api, who, world, "in").status_code == 403, who.email
    assert punch(api, world.no_access, world, "in").status_code == 403


def test_a_login_without_a_staff_record_cannot_punch(
    api: Api, world: World, admin: Connection
) -> None:
    from tests.helpers import _grant, _person

    ghost = _person(admin, "ghost_staff")
    _grant(admin, ghost, world.org_a, "staff", world.branch_a1)
    admin.commit()
    response = punch(api, ghost, world, "in")
    assert response.status_code == 404


def test_location_is_not_accepted_yet(api: Api, world: World, p4: P4) -> None:
    for extra in (
        {"latitude": 1.0, "longitude": 2.0},
        {"location": {"lat": 1, "lng": 2}},
        {"accuracy_m": 5},
    ):
        response = api.post(
            world.staff_a1, "/attendance/punch-in", {"branch_id": str(world.branch_a1), **extra}
        )
        assert response.status_code == 422, (
            extra
        )  # extra fields are forbidden: nothing pretends to verify presence


def test_missing_branch_timezone_flags_the_record_for_review(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = NULL WHERE id = :b"), {"b": world.branch_a1}
    )
    admin.commit()
    assert punch(api, world.staff_a1, world, "in").json()["status"] == "PENDING_REVIEW"


def test_attendance_visibility(api: Api, world: World, p4: P4) -> None:
    punch(api, world.staff_a1, world, "in")
    assert api.get(world.staff_a1, "/attendance").json()["total"] == 1
    assert api.get(p4.other_staff, "/attendance").json()["total"] == 0  # a colleague never sees it
    assert api.get(world.manager_a1, "/attendance").json()["total"] == 1
    assert api.get(world.owner_a, "/attendance").json()["total"] == 1
    assert api.get(world.owner_b, "/attendance").status_code == 403
    assert (
        api.get(p4.reception, "/attendance").status_code == 403
    )  # front desk has no attendance rights
    # Stage 3 rule (2.1): the organization-wide Accountant views attendance in every branch
    assert api.get(world.accountant_a_all, "/attendance").status_code == 200
    sneaky = api.get(p4.other_staff, "/attendance", staff_id=str(p4.self_staff)).json()
    assert sneaky["total"] == 0  # a staff filter cannot widen a staff member's view


def test_manager_corrections_need_a_reason_and_leave_an_audit_trail(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    record = punch(api, world.staff_a1, world, "in").json()
    punch(api, world.staff_a1, world, "out")
    path = f"/attendance/{record['id']}"
    assert (
        api.patch(world.manager_a1, path, {"status": "LATE"}).status_code == 422
    )  # reason is mandatory
    assert api.patch(world.manager_a1, path, {"reason": "x", "status": "LATE"}).status_code == 422
    assert (
        api.patch(
            world.staff_a1, path, {"reason": "I was on time", "status": "PRESENT"}
        ).status_code
        == 403
    )
    assert (
        api.patch(p4.reception, path, {"reason": "front desk", "status": "LATE"}).status_code == 403
    )
    assert (
        api.patch(world.manager_a1, path, {"reason": "Bus delay confirmed"}).status_code == 422
    )  # nothing to change

    fixed = api.patch(
        world.manager_a1,
        path,
        {
            "reason": "Arrived late, confirmed by manager",
            "status": "LATE",
            "notes": "Marked late by manager",
        },
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["status"] == "LATE" and fixed.json()["source"] == "manual"
    corrections = api.get(world.manager_a1, f"{path}/corrections").json()
    assert len(corrections) == 1
    assert (
        corrections[0]["before_state"]["status"] == "PRESENT"
        and corrections[0]["after_state"]["status"] == "LATE"
    )
    assert corrections[0]["reason"] == "Arrived late, confirmed by manager"
    assert corrections[0]["corrected_by"] == str(world.manager_a1.profile_id)
    actions = [
        r[0]
        for r in admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE resource_id = :i"),
            {"i": record["id"]},
        )
    ]
    assert {"attendance.punched_in", "attendance.punched_out", "attendance.corrected"} <= set(
        actions
    )


def test_a_correction_cannot_make_a_record_inconsistent(api: Api, world: World, p4: P4) -> None:
    record = punch(api, world.staff_a1, world, "in").json()
    punch(api, world.staff_a1, world, "out")
    earlier = "2000-01-01T00:00:00+00:00"
    bad = api.patch(
        world.manager_a1,
        f"/attendance/{record['id']}",
        {"reason": "Fixing the time", "punched_out_at": earlier},
    )
    assert bad.status_code == 409
    assert (
        api.get(world.manager_a1, f"/attendance/{record['id']}/corrections").json() == []
    )  # nothing half-applied
    reopened = api.patch(
        world.manager_a1,
        f"/attendance/{record['id']}",
        {"reason": "Forgot to punch out", "clear_punch_out": True},
    )
    assert reopened.status_code == 200 and reopened.json()["punched_out_at"] is None


def test_manual_records_for_absence_and_leave(api: Api, world: World, p4: P4) -> None:
    payload = {
        "staff_id": str(p4.self_staff),
        "branch_id": str(world.branch_a1),
        "attendance_date": "2031-03-03",
        "status": "ABSENT",
        "reason": "Did not report, no call",
    }
    created = api.post(world.manager_a1, "/attendance", payload)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "ABSENT" and created.json()["punched_in_at"] is None
    assert api.post(world.manager_a1, "/attendance", payload | {"reason": ""}).status_code == 422
    assert (
        api.post(world.manager_a1, "/attendance", payload | {"status": "PRESENT"}).status_code
        == 409
    )  # present needs a punch
    assert api.post(world.staff_a1, "/attendance", payload).status_code == 403
    assert (
        api.post(
            world.manager_a1, "/attendance", payload | {"staff_id": str(p4.stylist_a2)}
        ).status_code
        == 422
    )


# =========================================================================== leave
def make_type(api: Api, world: World, name: str = "Test Leave", **extra: Any) -> dict[str, Any]:
    response = api.post(world.owner_a, "/leave-types", {"name": name, **extra})
    assert response.status_code == 201, response.text
    return dict(response.json())


def apply(
    api: Api,
    who: Any,
    leave_type: str,
    start: str = "2031-03-03",
    end: str = "2031-03-04",
    **extra: Any,
) -> Any:
    return api.post(
        who,
        "/leave-requests",
        {"leave_type_id": leave_type, "start_date": start, "end_date": end, **extra},
    )


def test_leave_types_are_owner_defined_and_nothing_is_seeded(
    api: Api, world: World, p4: P4
) -> None:
    assert api.get(world.staff_a1, "/leave-types").json() == []
    created = make_type(api, world)
    assert api.post(world.owner_a, "/leave-types", {"name": "test leave"}).status_code == 409
    for who in (world.staff_a1, world.manager_a1, p4.reception):
        assert api.post(who, "/leave-types", {"name": "Other"}).status_code == 403, who.email
    assert (
        api.patch(world.owner_a, f"/leave-types/{created['id']}", {"status": "inactive"}).json()[
            "status"
        ]
        == "inactive"
    )
    assert (
        api.get(world.staff_a1, "/leave-types").json() == []
    )  # inactive types are hidden from requesters
    assert len(api.get(world.owner_a, "/leave-types").json()) == 1


def test_leave_request_and_approval_workflow(api: Api, world: World, p4: P4) -> None:
    leave_type = make_type(api, world)
    submitted = apply(api, world.staff_a1, leave_type["id"], reason="Family event")
    assert submitted.status_code == 201, submitted.text
    request = submitted.json()
    assert request["status"] == "PENDING" and request["staff_id"] == str(p4.self_staff)
    for who in (world.manager_a1, world.owner_a):
        assert "leave_requested" in [
            n["kind"] for n in api.get(who, "/notifications").json()["items"]
        ], who.email

    path = f"/leave-requests/{request['id']}"
    for who in (
        world.staff_a1,
        p4.other_staff,
        p4.reception,
        world.customer_a,
        world.accountant_a_all,
    ):
        assert api.post(who, f"{path}/decision", {"decision": "APPROVED"}).status_code in (
            403,
            404,
        ), who.email
    # C4 fixes (D-055): two steps. The Manager approves first; only HR or the Admin approve finally.
    first = api.post(
        world.manager_a1, f"{path}/decision", {"decision": "APPROVED", "comment": "Enjoy"}
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "MANAGER_APPROVED" and first.json()["decided_by"] is None
    assert first.json()["first_decided_by"] == str(world.manager_a1.profile_id)
    assert "leave_final_waiting" in [
        n["kind"] for n in api.get(world.owner_a, "/notifications").json()["items"]
    ]
    # the Manager cannot give the final approval, and the person is still bookable
    assert (
        api.post(world.manager_a1, f"{path}/decision", {"decision": "APPROVED"}).status_code == 403
    )
    approved = api.post(
        world.owner_a, f"{path}/decision", {"decision": "APPROVED", "comment": "Final"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED" and approved.json()["manager_comment"] == "Final"
    assert approved.json()["decided_by"] == str(world.owner_a.profile_id)
    assert (
        api.post(world.owner_a, f"{path}/decision", {"decision": "REJECTED"}).status_code == 409
    )  # already decided
    assert "leave_approved" in [
        n["kind"] for n in api.get(world.staff_a1, "/notifications").json()["items"]
    ]


def test_final_approval_needs_the_manager_first_and_a_clash_with_bookings_raises_an_alert(
    api: Api, world: World, p4: P4, admin: Any
) -> None:
    """C4 fixes: the owner cannot skip the Manager step in one call; a clash with a booking is shown and alerted."""
    leave_type = make_type(api, world, "Clash Leave")
    request = apply(api, world.staff_a1, leave_type["id"], "2031-06-02", "2031-06-03").json()
    path = f"/leave-requests/{request['id']}/decision"
    admin.execute(
        text(
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
            "starts_at, ends_at, confirmed_at) VALUES (:o, :b, :c, :s, 'CONFIRMED', 'internal', "
            "'2031-06-02 09:00+00', '2031-06-02 10:00+00', now())"
        ),
        {"o": world.org_a, "b": world.branch_a1, "c": p4.customer, "s": p4.self_staff},
    )
    admin.commit()
    listed = api.get(world.manager_a1, "/leave-requests").json()["items"]
    mine = next(r for r in listed if r["id"] == request["id"])
    assert mine["booking_clashes"] == 1  # shown to the approver before they decide
    # an HR or Admin final approval straight from PENDING is refused by the state machine
    refused = api.post(world.owner_a, path, {"decision": "APPROVED"})
    assert (
        refused.status_code == 200 and refused.json()["status"] == "MANAGER_APPROVED"
    )  # first step only
    final = api.post(world.owner_a, path, {"decision": "APPROVED"})
    assert final.status_code == 200 and final.json()["status"] == "APPROVED"
    assert final.json()["booking_clashes"] == 1
    kinds = [n["kind"] for n in api.get(world.manager_a1, "/notifications").json()["items"]]
    assert "leave_booking_clash" in kinds  # the scheduling alert reached the Manager


def test_rejection_notifies_and_is_final(api: Api, world: World, p4: P4) -> None:
    leave_type = make_type(api, world)
    request = apply(api, world.staff_a1, leave_type["id"]).json()
    rejected = api.post(
        world.owner_a,
        f"/leave-requests/{request['id']}/decision",
        {"decision": "REJECTED", "comment": "Busy week"},
    )
    assert rejected.json()["status"] == "REJECTED"
    assert "leave_rejected" in [
        n["kind"] for n in api.get(world.staff_a1, "/notifications").json()["items"]
    ]
    assert (
        api.post(world.staff_a1, f"/leave-requests/{request['id']}/cancel", {}).status_code == 409
    )


def test_leave_validation(api: Api, world: World, p4: P4) -> None:
    plain = make_type(api, world)
    needs_proof = make_type(api, world, "Medical Test", requires_attachment=True)
    assert apply(api, world.staff_a1, plain["id"], "2031-03-05", "2031-03-04").status_code == 422
    assert apply(api, world.staff_a1, needs_proof["id"]).status_code == 422
    with_proof = apply(
        api, world.staff_a1, needs_proof["id"], attachment_reference="documents/ref-123"
    )
    assert (
        with_proof.status_code == 201
        and with_proof.json()["attachment_reference"] == "documents/ref-123"
    )
    assert (
        apply(api, world.staff_a1, plain["id"], "2031-03-04", "2031-03-06").status_code == 409
    )  # overlaps the pending one
    assert apply(api, world.staff_a1, str(uuid.uuid4())).status_code == 422
    assert apply(api, world.customer_a, plain["id"]).status_code == 403
    assert apply(api, p4.reception, plain["id"]).status_code == 403
    assert (
        apply(api, world.manager_a1, plain["id"]).status_code == 403
    )  # approvers do not request through this role


def test_leave_visibility_and_own_cancellation(api: Api, world: World, p4: P4) -> None:
    leave_type = make_type(api, world)
    request = apply(api, world.staff_a1, leave_type["id"]).json()
    assert api.get(world.staff_a1, "/leave-requests").json()["total"] == 1
    assert api.get(p4.other_staff, "/leave-requests").json()["total"] == 0
    assert api.get(world.manager_a1, "/leave-requests").json()["total"] == 1
    assert api.get(world.owner_a, "/leave-requests", status="PENDING").json()["total"] == 1
    assert api.get(p4.reception, "/leave-requests").status_code == 403
    assert (
        api.post(p4.other_staff, f"/leave-requests/{request['id']}/cancel", {}).status_code == 404
    )
    cancelled = api.post(world.staff_a1, f"/leave-requests/{request['id']}/cancel", {})
    assert cancelled.json()["status"] == "CANCELLED"
    assert (
        api.post(
            world.manager_a1, f"/leave-requests/{request['id']}/decision", {"decision": "APPROVED"}
        ).status_code
        == 409
    )
    # cancelling frees the dates for a new request
    assert apply(api, world.staff_a1, leave_type["id"]).status_code == 201


def test_a_manager_of_another_branch_cannot_decide(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    from tests.helpers import _grant, _person

    other_manager = _person(admin, "manager_a2")
    _grant(admin, other_manager, world.org_a, "branch_manager", world.branch_a2)
    admin.commit()
    request = apply(api, world.staff_a1, make_type(api, world)["id"]).json()
    assert api.get(other_manager, "/leave-requests").json()["total"] == 0
    assert api.post(
        other_manager, f"/leave-requests/{request['id']}/decision", {"decision": "APPROVED"}
    ).status_code in (403, 404)


def test_approved_leave_removes_availability_and_blocks_booking(
    api: Api, world: World, p4: P4
) -> None:
    api.put(world.manager_a1, f"/staff/{p4.self_staff}/schedule", monday_pattern(world))
    request = apply(
        api, world.staff_a1, make_type(api, world)["id"], "2031-03-03", "2031-03-03"
    ).json()

    def status() -> Any:
        return {
            c["staff_id"]: c
            for c in api.get(
                p4.reception,
                f"/branches/{world.branch_a1}/availability",
                starts_at=at(DAY, 11),
                services=[str(p4.svc_known)],
            ).json()["candidates"]
        }[str(p4.self_staff)]

    assert status()["status"] == "available"
    assert status()["status"] == "available"  # a pending request does not change availability yet
    path = f"/leave-requests/{request['id']}/decision"
    api.post(world.manager_a1, path, {"decision": "APPROVED"})
    assert (
        status()["status"] == "available"
    )  # the Manager's first approval does not block bookings yet
    api.post(world.owner_a, path, {"decision": "APPROVED"})
    after = status()
    assert after["status"] == "unavailable" and after["reasons"] == ["on_approved_leave"]
    booking = {
        "branch_id": str(world.branch_a1),
        "customer_id": str(p4.customer),
        "staff_id": str(p4.self_staff),
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(DAY, 11),
    }
    blocked = api.post(p4.reception, "/appointments", booking)
    assert blocked.status_code == 409 and error_code(blocked) == "stylist_unavailable"
    # the leave details themselves stay private from the front desk
    assert api.get(p4.reception, "/leave-requests").status_code == 403


# =========================================================================== notifications
def test_notifications_are_private_and_can_be_marked_read(api: Api, world: World, p4: P4) -> None:
    request = apply(api, world.staff_a1, make_type(api, world)["id"]).json()
    page = api.get(world.manager_a1, "/notifications").json()
    assert page["unread"] >= 1 and page["items"][0]["resource_id"] == request["id"]
    note = page["items"][0]
    assert (
        api.post(world.owner_a, f"/notifications/{note['id']}/read", {}).status_code == 404
    )  # someone else's
    assert (
        api.post(world.manager_a1, f"/notifications/{note['id']}/read", {}).json()["read_at"]
        is not None
    )
    assert api.get(world.manager_a1, "/notifications").json()["unread"] == page["unread"] - 1
    assert (
        api.get(world.manager_a1, "/notifications", unread=True).json()["total"]
        == page["unread"] - 1
    )
    # a person is never notified about their own action, and other branches/tenants see nothing
    assert api.get(world.staff_a1, "/notifications").json()["total"] == 0
    assert api.get(world.owner_b, "/notifications").status_code == 403


def test_rescheduling_and_cancelling_notify_the_customer_and_stylist(
    api: Api, world: World, p4: P4
) -> None:
    booking = api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer_login),
            "staff_id": str(p4.self_staff),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": at(DAY, 11),
            "confirm": True,
        },
    ).json()
    api.post(p4.reception, f"/appointments/{booking['id']}/reschedule", {"starts_at": at(DAY, 15)})
    api.post(
        p4.reception, f"/appointments/{booking['id']}/cancel", {"reason": "Salon closed that day"}
    )
    for who in (world.customer_a, world.staff_a1):
        kinds = [n["kind"] for n in api.get(who, "/notifications").json()["items"]]
        assert "appointment_rescheduled" in kinds and "appointment_cancelled" in kinds, who.email


def test_upcoming_reminders_are_created_once_and_never_sent_externally(
    world: World, p4: P4, admin: Connection, database: Any
) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy.orm import Session

    from app.services import notification_service

    now = datetime.now(UTC)
    for hours in (3, 90):
        admin.execute(
            text(
                "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, starts_at, confirmed_at) "
                "VALUES (:o, :b, :c, :s, 'CONFIRMED', 'internal', :t, now())"
            ),
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "c": p4.customer_login,
                "s": p4.self_staff,
                "t": now + timedelta(hours=hours),
            },
        )
    admin.commit()
    with Session(admin) as session:
        first = notification_service.send_upcoming_reminders(
            session, world.org_a, within_hours=24, now=now
        )
        again = notification_service.send_upcoming_reminders(
            session, world.org_a, within_hours=24, now=now
        )
        session.commit()
    assert (
        first == 2 and again == 0
    )  # customer + stylist, once; the 90-hour appointment is outside the window
    kinds = admin.execute(
        text(
            "SELECT DISTINCT channel, kind FROM salonos.notifications WHERE kind = 'appointment_upcoming'"
        )
    ).all()
    assert [tuple(k) for k in kinds] == [("in_app", "appointment_upcoming")]

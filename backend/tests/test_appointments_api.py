"""Appointment API: booking workflow, lifecycle, overlap rules, walk-ins, privacy and permissions."""

import uuid
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code
from tests.helpers import KeyPair, Person, World
from tests.phase4_helpers import P4, at, local, monday

DAY = monday()


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


def body(world: World, p4: P4, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "branch_id": str(world.branch_a1),
        "customer_id": str(p4.customer),
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(DAY, 11),
    }
    data.update(overrides)
    return data


def book(api: Api, who: Person, world: World, p4: P4, **overrides: Any) -> dict[str, Any]:
    response = api.post(who, "/appointments", body(world, p4, **overrides))
    assert response.status_code == 201, response.text
    return dict(response.json())


def set_hours(
    api: Api, world: World, staff: uuid.UUID, start: str = "10:00:00", end: str = "18:00:00"
) -> None:
    response = api.put(
        world.manager_a1,
        f"/staff/{staff}/schedule",
        {
            "branch_id": str(world.branch_a1),
            "effective_from": "2031-01-01",
            "days": [
                {
                    "weekday": 1,
                    "start_time": start,
                    "end_time": end,
                    "breaks": [{"start_time": "13:00:00", "end_time": "14:00:00"}],
                },
            ],
        },
    )
    assert response.status_code == 200, response.text


# --------------------------------------------------------------------------- creation and durations
def test_receptionist_creates_a_pending_appointment_with_history(
    api: Api, world: World, p4: P4
) -> None:
    created = book(api, p4.reception, world, p4, internal_note="Prefers quiet seat")
    assert created["status"] == "PENDING"
    assert created["source"] == "internal"
    assert created["service_state"] == "awaiting_confirmation"
    assert created["timezone"] == "Asia/Kolkata"
    assert created["ends_at"] is not None and created["needs_manual_scheduling"] is False
    history = api.get(p4.reception, f"/appointments/{created['id']}/history").json()
    assert [h["event_type"] for h in history] == ["created"]
    notes = api.get(p4.reception, f"/appointments/{created['id']}/notes").json()
    assert [n["body"] for n in notes] == ["Prefers quiet seat"]


def test_unknown_service_duration_is_never_defaulted(api: Api, world: World, p4: P4) -> None:
    created = book(api, p4.reception, world, p4, services=[{"service_id": str(p4.svc_unknown)}])
    assert created["ends_at"] is None
    assert created["needs_manual_scheduling"] is True
    assert created["services"][0]["duration_minutes"] is None

    # A mixed booking is also unknown as a whole; the receptionist may state an end time without inventing one.
    manual = book(
        api,
        p4.reception,
        world,
        p4,
        services=[{"service_id": str(p4.svc_known)}, {"service_id": str(p4.svc_unknown)}],
        starts_at=at(DAY, 15),
        ends_at=at(DAY, 16, 30),
    )
    assert manual["ends_at"] is not None and manual["needs_manual_scheduling"] is False


def test_end_time_must_follow_start(api: Api, world: World, p4: P4) -> None:
    response = api.post(p4.reception, "/appointments", body(world, p4, ends_at=at(DAY, 10)))
    assert response.status_code == 422


def test_naive_timestamps_are_rejected(api: Api, world: World, p4: P4) -> None:
    response = api.post(
        p4.reception, "/appointments", body(world, p4, starts_at="2031-03-03T11:00:00")
    )
    assert response.status_code == 422


def test_unknown_references_are_rejected(api: Api, world: World, p4: P4) -> None:
    assert (
        api.post(
            p4.reception, "/appointments", body(world, p4, customer_id=str(uuid.uuid4()))
        ).status_code
        == 422
    )
    assert (
        api.post(
            p4.reception,
            "/appointments",
            body(world, p4, services=[{"service_id": str(uuid.uuid4())}]),
        ).status_code
        == 422
    )


# --------------------------------------------------------------------------- confirmation workflow
def test_only_authorized_people_confirm_and_reject(api: Api, world: World, p4: P4) -> None:
    created = book(api, p4.reception, world, p4)
    path = f"/appointments/{created['id']}"
    for who in (world.staff_a1, world.customer_a, world.accountant_a_all):
        assert api.post(who, f"{path}/confirm", {}).status_code in (403, 404), who.email
    confirmed = api.post(p4.reception, f"{path}/confirm", {"staff_id": str(p4.stylist1)})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "CONFIRMED"
    assert api.post(p4.reception, f"{path}/confirm", {}).status_code == 409  # not pending any more

    other = book(api, p4.reception, world, p4, starts_at=at(DAY, 15))
    assert (
        api.post(p4.reception, f"/appointments/{other['id']}/reject", {}).status_code == 422
    )  # reason required
    rejected = api.post(
        p4.reception, f"/appointments/{other['id']}/reject", {"reason": "Fully booked"}
    )
    assert rejected.json()["status"] == "REJECTED"  # Stage 4: its own final state, not CANCELLED
    assert rejected.json()["cancelled_reason"] == "Fully booked"
    events = [
        h["event_type"]
        for h in api.get(p4.reception, f"/appointments/{other['id']}/history").json()
    ]
    assert events == ["created", "rejected"]


def test_receptionist_in_another_branch_cannot_touch_this_branch(
    api: Api, world: World, p4: P4
) -> None:
    created = book(api, p4.reception, world, p4)
    path = f"/appointments/{created['id']}"
    assert api.get(p4.reception_a2, path).status_code == 404  # RLS hides it entirely
    assert api.post(p4.reception_a2, f"{path}/confirm", {}).status_code == 404
    assert api.post(p4.reception_a2, "/appointments", body(world, p4)).status_code == 403
    assert api.get(p4.reception_a2, "/appointments").json()["total"] == 0


def test_create_confirmed_requires_confirm_permission(api: Api, world: World, p4: P4) -> None:
    custom = body(world, p4, confirm=True)
    assert api.post(p4.reception, "/appointments", custom).json()["status"] == "CONFIRMED"
    assert (
        api.post(world.manager_a1, "/appointments", custom | {"starts_at": at(DAY, 16)}).status_code
        == 201
    )


# --------------------------------------------------------------------------- customer booking requests
@pytest.mark.usefixtures("ready_a1")
def test_customer_request_is_pending_unassigned_and_notifies_confirmers(
    api: Api, world: World, p4: P4
) -> None:
    response = api.post(
        world.customer_a,
        "/booking-requests",
        {
            "branch_id": str(world.branch_a1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": at(DAY, 12),
            "requested_staff_id": str(p4.stylist1),
            "customer_note": "First visit",
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["status"] == "PENDING" and data["source"] == "customer"
    assert data["staff"] is None  # a request never assigns anybody
    assert data["requested_staff"]["id"] == str(p4.stylist1)

    # receptionist and manager are told; the customer is not told about their own request
    for who in (p4.reception, world.manager_a1, world.owner_a):
        kinds = [n["kind"] for n in api.get(who, "/notifications").json()["items"]]
        assert "booking_requested" in kinds, who.email
    assert api.get(world.customer_a, "/notifications").json()["total"] == 0
    assert (
        api.get(p4.reception_a2, "/notifications").json()["total"] == 0
    )  # other branch is not told


def test_customer_cannot_self_assign_confirm_or_book_the_past(
    api: Api, world: World, p4: P4
) -> None:
    request = {
        "branch_id": str(world.branch_a1),
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(DAY, 12),
    }
    # `staff_id`/`status` are not accepted fields at all
    assert (
        api.post(
            world.customer_a, "/booking-requests", request | {"staff_id": str(p4.stylist1)}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.customer_a, "/booking-requests", request | {"status": "CONFIRMED"}
        ).status_code
        == 422
    )
    assert api.post(world.customer_a, "/appointments", body(world, p4)).status_code == 403
    assert (
        api.post(
            world.customer_a,
            "/booking-requests",
            request | {"starts_at": "2020-01-01T10:00:00+05:30"},
        ).status_code
        == 422
    )
    assert api.post(world.staff_a1, "/booking-requests", request).status_code == 403


@pytest.mark.usefixtures("ready_a1")
def test_customers_only_ever_see_their_own_bookings(api: Api, world: World, p4: P4) -> None:
    mine = api.post(
        world.customer_a,
        "/booking-requests",
        {
            "branch_id": str(world.branch_a1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": at(DAY, 12),
        },
    ).json()
    book(api, p4.reception, world, p4, customer_id=str(p4.customer_login), starts_at=at(DAY, 14))
    book(api, p4.reception, world, p4, starts_at=at(DAY, 16))  # someone else's

    listing = api.get(world.customer_a, "/appointments").json()
    assert listing["total"] == 2
    assert all(item["customer"]["id"] == str(p4.customer_login) for item in listing["items"])
    # customer sees their own contact data but never staff-only data
    assert api.get(world.customer_a, f"/appointments/{mine['id']}").status_code == 200
    assert api.get(world.customer_a, f"/appointments/{mine['id']}/notes").status_code == 403
    assert api.get(world.customer_a, f"/appointments/{mine['id']}/history").status_code == 403
    assert api.get(p4.other_customer_login, f"/appointments/{mine['id']}").status_code == 404
    assert api.get(p4.other_customer_login, "/appointments").json()["total"] == 0


def test_internal_notes_never_reach_customers_or_other_staff(
    api: Api, world: World, p4: P4
) -> None:
    created = book(
        api,
        p4.reception,
        world,
        p4,
        customer_id=str(p4.customer_login),
        internal_note="Secret staff remark",
    )
    for who in (world.customer_a, world.staff_a1, p4.other_staff):
        serialized = api.get(who, f"/appointments/{created['id']}")
        assert "Secret staff remark" not in serialized.text, who.email
    assert api.post(
        world.customer_a, f"/appointments/{created['id']}/notes", {"body": "x"}
    ).status_code in (403, 404)


@pytest.mark.usefixtures("ready_a1")
def test_customer_can_withdraw_a_pending_request_but_only_ask_to_change_a_confirmed_one(
    api: Api, world: World, p4: P4
) -> None:
    def request(hour: int) -> dict[str, Any]:
        return dict(
            api.post(
                world.customer_a,
                "/booking-requests",
                {
                    "branch_id": str(world.branch_a1),
                    "services": [{"service_id": str(p4.svc_known)}],
                    "starts_at": at(DAY, hour),
                },
            ).json()
        )

    pending = request(12)
    assert (
        api.post(
            world.customer_a,
            f"/appointments/{pending['id']}/reschedule",
            {"starts_at": at(DAY, 13)},
        ).status_code
        == 403
    )
    cancelled = api.post(
        world.customer_a, f"/appointments/{pending['id']}/cancel", {"reason": "Changed my mind"}
    )
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"

    second = request(14)
    api.post(p4.reception, f"/appointments/{second['id']}/confirm", {"staff_id": str(p4.stylist1)})
    assert api.post(world.customer_a, f"/appointments/{second['id']}/cancel", {}).status_code == 403
    asked = api.post(
        world.customer_a,
        f"/appointments/{second['id']}/change-request",
        {
            "kind": "reschedule",
            "message": "Could we move it later?",
            "preferred_starts_at": at(DAY, 16),
        },
    )
    assert asked.status_code == 200
    assert asked.json()["status"] == "CONFIRMED"  # nothing changed until staff act
    events = [
        h["event_type"]
        for h in api.get(p4.reception, f"/appointments/{second['id']}/history").json()
    ]
    assert "change_requested" in events
    kinds = [n["kind"] for n in api.get(p4.reception, "/notifications").json()["items"]]
    assert "change_requested" in kinds


# --------------------------------------------------------------------------- lifecycle
def test_full_lifecycle_and_final_states(api: Api, world: World, p4: P4) -> None:
    created = book(api, p4.reception, world, p4, confirm=True, staff_id=str(p4.self_staff))
    path = f"/appointments/{created['id']}"
    assert (
        api.post(p4.reception, f"{path}/status", {"status": "COMPLETED"}).status_code == 409
    )  # must start first
    started = api.post(p4.reception, f"{path}/status", {"status": "IN_PROGRESS"})
    assert started.json()["status"] == "IN_PROGRESS" and started.json()["started_at"]
    done = api.post(p4.reception, f"{path}/status", {"status": "COMPLETED"})
    assert done.json()["status"] == "COMPLETED" and done.json()["completed_at"]
    # completed appointments can never return to pending, be cancelled, rescheduled or edited
    assert api.post(p4.reception, f"{path}/cancel", {"reason": "oops"}).status_code == 409
    assert (
        api.post(p4.reception, f"{path}/reschedule", {"starts_at": at(DAY, 15)}).status_code == 409
    )
    assert api.patch(p4.reception, path, {"customer_note": "x"}).status_code == 409
    events = [h["event_type"] for h in api.get(p4.reception, f"{path}/history").json()]
    assert events == ["created", "status_changed", "status_changed"]


def test_no_show_and_cancellation_preserve_history(api: Api, world: World, p4: P4) -> None:
    first = book(api, p4.reception, world, p4, confirm=True)
    no_show = api.post(
        p4.reception,
        f"/appointments/{first['id']}/status",
        {"status": "NO_SHOW", "reason": "Did not arrive"},
    )
    assert no_show.json()["status"] == "NO_SHOW"
    second = book(api, p4.reception, world, p4, starts_at=at(DAY, 15), confirm=True)
    cancelled = api.post(
        p4.reception, f"/appointments/{second['id']}/cancel", {"reason": "Customer called"}
    )
    assert cancelled.json()["status"] == "CANCELLED"
    history = api.get(p4.reception, f"/appointments/{second['id']}/history").json()
    assert history[-1]["from_status"] == "CONFIRMED" and history[-1]["to_status"] == "CANCELLED"
    assert history[-1]["reason"] == "Customer called"
    # rows are never deleted: both still listed
    assert api.get(p4.reception, "/appointments").json()["total"] == 2


def test_status_changes_are_audited(api: Api, world: World, p4: P4, admin: Connection) -> None:
    created = book(api, p4.reception, world, p4)
    api.post(p4.reception, f"/appointments/{created['id']}/confirm", {"staff_id": str(p4.stylist1)})
    actions = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT action FROM salonos.audit_logs WHERE resource_id = :i ORDER BY occurred_at"
            ),
            {"i": created["id"]},
        )
    ]
    assert actions[0] == "appointment.created" and "appointment.confirmed" in actions


def test_staff_progress_only_their_own_appointments(api: Api, world: World, p4: P4) -> None:
    mine = book(api, p4.reception, world, p4, confirm=True, staff_id=str(p4.self_staff))
    theirs = book(
        api, p4.reception, world, p4, confirm=True, staff_id=str(p4.stylist1), starts_at=at(DAY, 15)
    )
    assert (
        api.post(
            world.staff_a1, f"/appointments/{mine['id']}/status", {"status": "IN_PROGRESS"}
        ).status_code
        == 200
    )
    assert (
        api.post(
            world.staff_a1, f"/appointments/{theirs['id']}/status", {"status": "IN_PROGRESS"}
        ).status_code
        == 404
    )
    assert (
        api.post(
            p4.other_staff, f"/appointments/{mine['id']}/status", {"status": "COMPLETED"}
        ).status_code
        == 404
    )
    # staff cannot cancel, no-show, reschedule, assign or edit even their own
    for path, payload in (
        ("cancel", {}),
        ("status", {"status": "NO_SHOW"}),
        ("reschedule", {"starts_at": at(DAY, 17)}),
        ("assign", {"staff_id": None}),
    ):
        assert (
            api.post(world.staff_a1, f"/appointments/{mine['id']}/{path}", payload).status_code
            == 403
        ), path
    # a staff member sees only their own appointments
    listing = api.get(world.staff_a1, "/appointments").json()
    assert [i["id"] for i in listing["items"]] == [mine["id"]]
    assert listing["items"][0]["customer"]["phone"] is None  # contact details are front-desk only


# --------------------------------------------------------------------------- overlap prevention and stylist rules
def test_a_stylist_cannot_be_double_booked(api: Api, world: World, p4: P4) -> None:
    book(api, p4.reception, world, p4, staff_id=str(p4.stylist1))
    clash = api.post(
        p4.reception,
        "/appointments",
        body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 11, 30)),
    )
    assert clash.status_code == 409 and error_code(clash) == "appointment_conflict"
    assert (
        api.post(
            p4.reception,
            "/appointments",
            body(world, p4, staff_id=str(p4.stylist2), starts_at=at(DAY, 11, 30)),
        ).status_code
        == 201
    )
    assert (
        api.post(
            p4.reception,
            "/appointments",
            body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 12)),
        ).status_code
        == 201
    )  # back to back


def test_cancelled_appointments_free_the_slot(api: Api, world: World, p4: P4) -> None:
    first = book(api, p4.reception, world, p4, staff_id=str(p4.stylist1))
    cancelled = api.post(
        p4.reception, f"/appointments/{first['id']}/cancel", {"reason": "no longer needed"}
    )
    assert cancelled.status_code == 200, cancelled.text
    assert (
        api.post(
            p4.reception, "/appointments", body(world, p4, staff_id=str(p4.stylist1))
        ).status_code
        == 201
    )


def test_unknown_duration_booking_collides_only_at_its_start(
    api: Api, world: World, p4: P4
) -> None:
    unknown = {"services": [{"service_id": str(p4.svc_unknown)}]}
    api.post(p4.reception, "/appointments", body(world, p4, staff_id=str(p4.stylist1), **unknown))
    same_start = api.post(
        p4.reception, "/appointments", body(world, p4, staff_id=str(p4.stylist1), **unknown)
    )
    assert error_code(same_start) == "appointment_conflict"
    later = api.post(
        p4.reception,
        "/appointments",
        body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 14), **unknown),
    )
    assert later.status_code == 201


def test_stylist_must_work_at_the_branch(api: Api, world: World, p4: P4) -> None:
    wrong = api.post(p4.reception, "/appointments", body(world, p4, staff_id=str(p4.stylist_a2)))
    assert wrong.status_code == 422
    assert (
        api.post(
            p4.reception, "/appointments", body(world, p4, requested_staff_id=str(p4.stylist_a2))
        ).status_code
        == 422
    )
    # and not another organization's branch or person
    assert api.post(
        p4.reception, "/appointments", body(world, p4, branch_id=str(world.branch_b1))
    ).status_code in (403, 404)


def test_schedule_conflicts_are_explained_and_can_be_overridden_by_assigners(
    api: Api, world: World, p4: P4
) -> None:
    set_hours(api, world, p4.stylist1)
    early = body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 8))
    refused = api.post(p4.reception, "/appointments", early)
    assert refused.status_code == 409 and error_code(refused) == "stylist_unavailable"
    assert refused.json()["error"]["reasons"] == ["outside_working_hours"]
    assert refused.json()["error"]["overridable"] is True
    during_break = body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 13, 15))
    assert (
        "on_break"
        in api.post(p4.reception, "/appointments", during_break).json()["error"]["reasons"]
    )
    assert (
        api.post(p4.reception, "/appointments", early | {"override_schedule": True}).status_code
        == 201
    )
    assert (
        api.post(
            p4.reception,
            "/appointments",
            body(world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 15)),
        ).status_code
        == 201
    )


def test_missing_schedule_does_not_block_a_booking(api: Api, world: World, p4: P4) -> None:
    created = api.post(p4.reception, "/appointments", body(world, p4, staff_id=str(p4.stylist2)))
    assert (
        created.status_code == 201
    )  # no schedule configured: availability is unverified, not refused


def test_approved_leave_blocks_booking_and_cannot_be_overridden(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    admin.execute(
        text("INSERT INTO salonos.leave_types (organization_id, name) VALUES (:o, 'Test Leave')"),
        {"o": world.org_a},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, status, "
            "requested_by, decided_by, decided_at) SELECT :o, :s, t.id, '2031-03-03', '2031-03-03', 'APPROVED', "
            ":rb, :db, now() FROM salonos.leave_types t WHERE t.organization_id = :o"
        ),
        {
            "o": world.org_a,
            "s": p4.stylist1,
            "rb": world.staff_a1.profile_id,
            "db": world.owner_a.profile_id,
        },
    )
    admin.commit()
    blocked = api.post(
        p4.reception,
        "/appointments",
        body(world, p4, staff_id=str(p4.stylist1)) | {"override_schedule": True},
    )
    assert blocked.status_code == 409 and "on_approved_leave" in blocked.json()["error"]["reasons"]
    assert blocked.json()["error"]["overridable"] is False


# --------------------------------------------------------------------------- reschedule, assign, edit
def test_reschedule_records_history_and_rechecks_conflicts(api: Api, world: World, p4: P4) -> None:
    mine = book(api, p4.reception, world, p4, confirm=True, staff_id=str(p4.stylist1))
    book(api, p4.reception, world, p4, staff_id=str(p4.stylist1), starts_at=at(DAY, 15))
    clash = api.post(
        p4.reception, f"/appointments/{mine['id']}/reschedule", {"starts_at": at(DAY, 15, 30)}
    )
    assert clash.status_code == 409
    moved = api.post(
        p4.reception,
        f"/appointments/{mine['id']}/reschedule",
        {"starts_at": at(DAY, 17), "reason": "Customer asked"},
    )
    assert moved.status_code == 200, moved.text
    # the API returns an instant (UTC); compare instants, never the textual offset
    assert moved.json()["status"] == "CONFIRMED"
    assert datetime.fromisoformat(moved.json()["starts_at"]) == local(DAY, 17)
    assert moved.json()["starts_at"].endswith(
        "Z"
    )  # serialized in UTC whatever the database server's zone
    last = api.get(p4.reception, f"/appointments/{mine['id']}/history").json()[-1]
    assert last["event_type"] == "rescheduled" and last["from_starts_at"] and last["to_starts_at"]
    # moving onto its own previous slot is not a self-conflict
    assert (
        api.post(
            p4.reception, f"/appointments/{mine['id']}/reschedule", {"starts_at": at(DAY, 17, 15)}
        ).status_code
        == 200
    )


def test_assign_and_unassign(api: Api, world: World, p4: P4) -> None:
    created = book(api, p4.reception, world, p4, requested_staff_id=str(p4.stylist1))
    assigned = api.post(
        p4.reception, f"/appointments/{created['id']}/assign", {"staff_id": str(p4.stylist2)}
    )
    assert assigned.json()["staff"]["id"] == str(p4.stylist2)
    assert (
        api.post(
            p4.reception, f"/appointments/{created['id']}/assign", {"staff_id": str(p4.stylist_a2)}
        ).status_code
        == 422
    )
    assert (
        api.post(p4.reception, f"/appointments/{created['id']}/assign", {"staff_id": None}).json()[
            "staff"
        ]
        is None
    )


@pytest.mark.usefixtures("ready_a1")
def test_confirm_honours_the_customers_preferred_stylist_but_allows_an_alternative(
    api: Api, world: World, p4: P4
) -> None:
    def pending() -> dict[str, Any]:
        return dict(
            api.post(
                world.customer_a,
                "/booking-requests",
                {
                    "branch_id": str(world.branch_a1),
                    "services": [{"service_id": str(p4.svc_known)}],
                    "starts_at": at(DAY, 12),
                    "requested_staff_id": str(p4.stylist1),
                },
            ).json()
        )

    first = pending()
    assert api.post(p4.reception, f"/appointments/{first['id']}/confirm", {}).json()["staff"][
        "id"
    ] == str(p4.stylist1)
    # preferred stylist is now busy: confirming the second request explains the conflict, then an alternative works
    second = pending()
    refused = api.post(p4.reception, f"/appointments/{second['id']}/confirm", {})
    assert refused.status_code == 409 and error_code(refused) == "appointment_conflict"
    alternative = api.post(
        p4.reception, f"/appointments/{second['id']}/confirm", {"staff_id": str(p4.stylist2)}
    )
    assert alternative.json()["staff"]["id"] == str(p4.stylist2)
    assert alternative.json()["requested_staff"]["id"] == str(
        p4.stylist1
    )  # the preference is kept on record
    kinds = [n["kind"] for n in api.get(world.customer_a, "/notifications").json()["items"]]
    assert kinds.count("booking_confirmed") == 2


def test_edit_services_and_customer_note(api: Api, world: World, p4: P4) -> None:
    created = book(api, p4.reception, world, p4)
    edited = api.patch(
        p4.reception,
        f"/appointments/{created['id']}",
        {"services": [{"service_id": str(p4.svc_unknown)}], "customer_note": "Allergic to X"},
    )
    assert edited.status_code == 200, edited.text
    assert [s["name"] for s in edited.json()["services"]] == ["Unconfirmed Duration Service"]
    assert edited.json()["ends_at"] is None and edited.json()["needs_manual_scheduling"] is True
    assert edited.json()["customer_note"] == "Allergic to X"
    assert api.patch(
        world.staff_a1, f"/appointments/{created['id']}", {"customer_note": "x"}
    ).status_code in (403, 404)


# --------------------------------------------------------------------------- walk-ins
def test_walk_in_without_an_account(api: Api, world: World, p4: P4) -> None:
    response = api.post(
        p4.reception,
        "/walk-ins",
        {
            "branch_id": str(world.branch_a1),
            "new_customer": {"full_name": "Test Walk In", "phone": "+91 90000 00000"},
            "services": [{"service_id": str(p4.svc_unknown)}],
            "requested_staff_id": str(p4.stylist1),
        },
    )
    assert response.status_code == 201, response.text
    walk_in = response.json()
    assert walk_in["source"] == "walk_in" and walk_in["arrival_at"] is not None
    assert walk_in["status"] == "CONFIRMED" and walk_in["service_state"] == "waiting"
    assert walk_in["ends_at"] is None and walk_in["needs_manual_scheduling"] is True
    path = f"/appointments/{walk_in['id']}"
    assigned = api.post(p4.reception, f"{path}/assign", {"staff_id": str(p4.stylist2)})
    assert assigned.status_code == 200
    assert (
        api.post(p4.reception, f"{path}/status", {"status": "IN_PROGRESS"}).json()["service_state"]
        == "in_service"
    )
    assert (
        api.post(p4.reception, f"{path}/status", {"status": "COMPLETED"}).json()["service_state"]
        == "done"
    )
    # the new customer is reusable
    found = api.get(p4.reception, "/customers", q="Walk In").json()
    assert any(c["full_name"] == "Test Walk In" for c in found["items"])


def test_walk_in_needs_exactly_one_customer_source(api: Api, world: World, p4: P4) -> None:
    both = {
        "branch_id": str(world.branch_a1),
        "customer_id": str(p4.customer),
        "new_customer": {"full_name": "X"},
        "services": [{"service_id": str(p4.svc_known)}],
    }
    neither = {"branch_id": str(world.branch_a1), "services": [{"service_id": str(p4.svc_known)}]}
    assert api.post(p4.reception, "/walk-ins", both).status_code == 422
    assert api.post(p4.reception, "/walk-ins", neither).status_code == 422
    existing = {
        "branch_id": str(world.branch_a1),
        "customer_id": str(p4.customer),
        "services": [{"service_id": str(p4.svc_known)}],
    }
    assert api.post(p4.reception, "/walk-ins", existing).status_code == 201
    assert api.post(world.staff_a1, "/walk-ins", existing).status_code == 403


# --------------------------------------------------------------------------- availability endpoint
def test_availability_reports_what_it_cannot_verify(api: Api, world: World, p4: P4) -> None:
    set_hours(api, world, p4.stylist1)
    book(api, p4.reception, world, p4, staff_id=str(p4.stylist2), starts_at=at(DAY, 11))
    result = api.get(
        p4.reception,
        f"/branches/{world.branch_a1}/availability",
        starts_at=at(DAY, 11),
        services=[str(p4.svc_known)],
    )
    assert result.status_code == 200, result.text
    data = result.json()
    assert (
        data["duration_known"] is True
        and data["duration_minutes"] == 60
        and data["timezone"] == "Asia/Kolkata"
    )
    by_id = {c["staff_id"]: c for c in data["candidates"]}
    assert by_id[str(p4.stylist1)]["status"] == "available"
    assert (
        by_id[str(p4.stylist2)]["status"] == "unavailable"
    )  # already booked (no schedule configured, conflict is a fact)
    assert "appointment_conflict" in by_id[str(p4.stylist2)]["reasons"]
    assert by_id[str(p4.self_staff)]["status"] == "unverified"
    assert by_id[str(p4.self_staff)]["reasons"] == ["no_schedule_configured"]
    assert str(p4.stylist_a2) not in by_id  # not assigned to this branch

    unknown = api.get(
        p4.reception,
        f"/branches/{world.branch_a1}/availability",
        starts_at=at(DAY, 11),
        services=[str(p4.svc_unknown)],
    ).json()
    assert (
        unknown["duration_known"] is False
        and unknown["duration_minutes"] is None
        and unknown["ends_at"] is None
    )
    assert all(c["requires_manual_scheduling"] for c in unknown["candidates"])
    assert (
        api.get(
            world.staff_a1, f"/branches/{world.branch_a1}/availability", starts_at=at(DAY, 11)
        ).status_code
        == 403
    )
    assert (
        api.get(
            p4.reception_a2, f"/branches/{world.branch_a1}/availability", starts_at=at(DAY, 11)
        ).status_code
        == 403
    )


def test_stylist_directory_is_minimal(api: Api, world: World, p4: P4) -> None:
    for who in (p4.reception, world.customer_a):
        listing = api.get(who, f"/branches/{world.branch_a1}/stylists")
        assert listing.status_code == 200, who.email
        assert {s["name"] for s in listing.json()} >= {"Test Stylist One", "Test Stylist Two"}
        assert "Test Stylist A2" not in listing.text
        assert set(listing.json()[0]) == {"id", "name", "designation"}  # no contact details


# --------------------------------------------------------------------------- calendar queries
def test_calendar_filters_search_and_range_limits(api: Api, world: World, p4: P4) -> None:
    book(api, p4.reception, world, p4, staff_id=str(p4.stylist1))
    book(
        api,
        p4.reception,
        world,
        p4,
        staff_id=str(p4.stylist2),
        starts_at=at(DAY, 15),
        customer_id=str(p4.customer_login),
    )
    book(api, p4.reception, world, p4, starts_at=at(DAY.replace(day=10), 11))
    day_filter = {"from": at(DAY, 0), "to": at(DAY, 23, 59)}
    assert api.get(p4.reception, "/appointments", **day_filter).json()["total"] == 2
    assert (
        api.get(p4.reception, "/appointments", staff_id=str(p4.stylist1), **day_filter).json()[
            "total"
        ]
        == 1
    )
    assert api.get(p4.reception, "/appointments", q="Login", **day_filter).json()["total"] == 1
    assert (
        api.get(p4.reception, "/appointments", status="CONFIRMED", **day_filter).json()["total"]
        == 0
    )
    assert (
        api.get(p4.reception, "/appointments", status="PENDING", **day_filter).json()["total"] == 2
    )
    assert (
        api.get(p4.reception, "/appointments", **{"from": "2031-03-03T00:00:00"}).status_code == 422
    )  # naive
    assert (
        api.get(
            p4.reception, "/appointments", **{"from": at(DAY, 0), "to": at(DAY.replace(month=9), 0)}
        ).status_code
        == 422
    )


def test_unauthenticated_and_unrelated_callers_are_refused(
    api: Api, client: TestClient, world: World, p4: P4
) -> None:
    assert client.get(api.url("/appointments")).status_code == 401
    assert api.get(world.no_access, "/appointments").status_code == 403
    # Stage 3 rule (2.1): the organization-wide Accountant views bookings in every branch
    assert api.get(world.accountant_a_all, "/appointments").status_code == 200
    assert (
        Api(client, api.keys, world.org_b).get(world.owner_b, "/appointments").json()["total"] == 0
    )
    assert api.get(world.owner_b, "/appointments").status_code == 403  # another tenant's owner

"""Customer portal API: identity and linking, browsing, availability, booking, appointment management."""

import json
import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code, make_service
from tests.helpers import KeyPair, World
from tests.phase4_helpers import P4
from tests.phase5_helpers import (
    DAY,
    P5,
    at,
    booking_body,
    enable_portal,
    enroll,
    monday_hours,
    set_email,
)


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5) -> Api:
    return Api(client, keys, world.org_a)


def join(api: Api, client: TestClient, keys: KeyPair, world: World, p5: P5, who: Any = None) -> Any:
    enable_portal(api, world)
    who = who or p5.newcomer
    response = enroll(client, keys, who, p5.slug)
    assert response.status_code == 200, response.text
    return who


# =========================================================================== joining and identity
def test_self_registration_is_off_until_an_owner_enables_it(
    api: Api, client: TestClient, keys: KeyPair, world: World, p5: P5
) -> None:
    assert enroll(client, keys, p5.newcomer, p5.slug).status_code == 404
    assert (
        api.put(
            world.manager_a1, "/portal-admin/settings", {"self_registration_enabled": True}
        ).status_code
        == 403
    )
    assert (
        api.put(
            world.customer_a, "/portal-admin/settings", {"self_registration_enabled": True}
        ).status_code
        == 403
    )
    assert (
        api.put(
            world.owner_b, "/portal-admin/settings", {"self_registration_enabled": True}
        ).status_code
        == 403
    )
    assert enroll(client, keys, p5.newcomer, p5.slug).status_code == 404  # still off
    enable_portal(api, world)
    assert enroll(client, keys, p5.newcomer, p5.slug).status_code == 200
    assert enroll(client, keys, p5.newcomer, p5.slug).status_code == 200  # idempotent
    assert (
        enroll(client, keys, p5.second, "no-such-salon").status_code == 404
    )  # generic: no tenant probing
    assert enroll(client, keys, p5.second, p5.slug).json()["organization_id"] == str(world.org_a)


def test_enrolment_grants_only_the_customer_role(
    api: Api, client: TestClient, keys: KeyPair, world: World, p5: P5, admin: Connection
) -> None:
    join(api, client, keys, world, p5)
    rows = admin.execute(
        text(
            "SELECT r.key, m.branch_id FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id JOIN salonos.user_profiles u ON u.id = m.user_id WHERE u.id = :p"
        ),
        {"p": p5.newcomer.profile_id},
    ).all()
    assert [(r[0], r[1]) for r in rows] == [("customer", None)]
    me = client.get(
        "/api/v1/me",
        headers={
            "Authorization": api.get(p5.newcomer, "/portal/me").request.headers["Authorization"]
        },
    ).json()
    perms = set(me["memberships"][0]["permissions"])
    assert "appointment.request" in perms and not perms & {
        "appointment.read",
        "appointment.confirm",
        "staff.read",
        "user.read",
    }  # nothing internal


def test_a_new_account_gets_its_own_customer_record(
    api: Api, client: TestClient, keys: KeyPair, world: World, p5: P5
) -> None:
    who = join(api, client, keys, world, p5)
    assert api.get(who, "/portal/me").json()["state"] == "unlinked"
    profile = api.get(who, "/portal/profile")
    assert profile.status_code == 200 and profile.json()["account_email"] == who.email
    assert api.get(who, "/portal/me").json()["state"] == "linked"


def test_a_matching_email_never_links_automatically(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    set_email(admin, p4.customer, p5.newcomer.email)
    who = join(api, client, keys, world, p5)
    assert (
        api.get(who, "/portal/me").json()["state"] == "link_pending"
    )  # opens the request (persisted)
    blocked = api.get(who, "/portal/profile")
    assert blocked.status_code == 409 and error_code(blocked) == "link_pending"
    assert (
        api.get(who, "/portal/appointments").json()["total"] == 0
    )  # nothing from the unverified record
    stopped = api.post(who, "/portal/bookings", booking_body(world, p4))
    assert stopped.status_code == 409 and error_code(stopped) == "link_pending"
    owner = admin.execute(
        text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
    ).scalar_one()
    assert owner is None  # still unlinked


def test_staff_review_the_link_and_the_customer_cannot_decide_it(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    set_email(admin, p4.customer, p5.newcomer.email)
    who = join(api, client, keys, world, p5)
    api.get(who, "/portal/me")
    assert (
        api.get(who, "/portal-admin/link-requests").status_code == 403
    )  # a customer cannot even list them
    for person in (world.staff_a1, world.accountant_a_all, p4.other_staff):
        assert api.get(person, "/portal-admin/link-requests").status_code == 403, person.email
    requests = api.get(p4.reception, "/portal-admin/link-requests", status="pending").json()
    assert len(requests) == 1 and requests[0]["requester_email"] == who.email
    assert [c["id"] for c in requests[0]["candidates"]] == [str(p4.customer)]
    rid = requests[0]["id"]
    assert (
        api.post(
            who,
            f"/portal-admin/link-requests/{rid}/decision",
            {"approve": True, "customer_id": str(p4.customer)},
        ).status_code
        == 403
    )
    assert (
        api.post(
            p4.reception, f"/portal-admin/link-requests/{rid}/decision", {"approve": True}
        ).status_code
        == 422
    )  # must pick a record
    assert (
        api.post(
            p4.reception,
            f"/portal-admin/link-requests/{rid}/decision",
            {"approve": True, "customer_id": str(p4.customer_login)},
        ).status_code
        == 409
    )  # not a candidate
    assert (
        api.post(
            p4.reception,
            f"/portal-admin/link-requests/{rid}/decision",
            {"approve": True, "customer_id": str(p4.customer)},
        ).status_code
        == 204
    )
    assert api.get(who, "/portal/me").json() == {
        "state": "linked",
        "customer_name": "Test Walk In Customer",
        "account_email": who.email,
    }
    assert (
        api.post(
            p4.reception, f"/portal-admin/link-requests/{rid}/decision", {"approve": False}
        ).status_code
        == 409
    )  # already decided
    audit = (
        admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE resource_id = :r"), {"r": rid}
        )
        .scalars()
        .all()
    )
    assert "customer.link_requested" in audit and "customer.link_approved" in audit


def test_a_rejected_link_gets_a_fresh_record_and_a_linked_record_cannot_be_claimed_again(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    set_email(admin, p4.customer, p5.newcomer.email)
    who = join(api, client, keys, world, p5)
    api.get(who, "/portal/me")
    rid = api.get(p4.reception, "/portal-admin/link-requests").json()[0]["id"]
    assert (
        api.post(
            p4.reception,
            f"/portal-admin/link-requests/{rid}/decision",
            {"approve": False, "note": "Not the same person"},
        ).status_code
        == 204
    )
    assert api.get(who, "/portal/profile").status_code == 200  # fresh record, not asked again
    linked_to = admin.execute(
        text("SELECT count(*) FROM salonos.customers WHERE user_profile_id = :p"),
        {"p": who.profile_id},
    ).scalar_one()
    assert linked_to == 1
    assert (
        admin.execute(
            text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
        ).scalar_one()
        is None
    )

    # a second account using the same e-mail cannot take a record that is already linked
    set_email(
        admin, p4.customer_login, p5.second.email
    )  # customer_login is linked to world.customer_a
    join(api, client, keys, world, p5, p5.second)
    assert (
        api.get(p5.second, "/portal/profile").status_code == 200
    )  # no candidates: linked records are never offered
    assert (
        admin.execute(
            text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"),
            {"c": p4.customer_login},
        ).scalar_one()
        == world.customer_a.profile_id
    )


def test_ambiguous_matches_need_a_person_to_choose(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    other = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, email) VALUES (:o, 'Duplicate Entry', :e) RETURNING id"
        ),
        {"o": world.org_a, "e": p5.newcomer.email},
    ).scalar_one()
    for branch in (
        world.branch_a1,
        world.branch_a2,
    ):  # D-07: both records belong to branches the reviewers serve
        admin.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"
            ),
            {"c": other, "b": branch, "o": world.org_a},
        )
    set_email(admin, p4.customer, p5.newcomer.email.upper())  # case differences still match
    who = join(api, client, keys, world, p5)
    api.get(who, "/portal/me")
    request = api.get(p4.reception, "/portal-admin/link-requests").json()[0]
    assert request["candidate_count"] == 2
    assert {c["id"] for c in request["candidates"]} == {str(p4.customer), str(other)}
    assert (
        api.post(
            p4.reception,
            f"/portal-admin/link-requests/{request['id']}/decision",
            {"approve": True, "customer_id": str(other)},
        ).status_code
        == 204
    )
    assert api.get(who, "/portal/profile").json()["full_name"] == "Duplicate Entry"


def test_link_review_is_scoped_to_the_organization(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    set_email(admin, p4.customer, p5.newcomer.email)
    who = join(api, client, keys, world, p5)
    api.get(who, "/portal/me")
    rid = api.get(p4.reception, "/portal-admin/link-requests").json()[0]["id"]
    assert (
        api.post(
            world.owner_b, f"/portal-admin/link-requests/{rid}/decision", {"approve": False}
        ).status_code
        == 403
    )
    other_org = Api(client, keys, world.org_b)
    assert (
        other_org.post(
            world.owner_b, f"/portal-admin/link-requests/{rid}/decision", {"approve": False}
        ).status_code
        == 404
    )


# =========================================================================== profile
def test_profile_updates_are_limited_audited_and_private(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    mine = world.customer_a
    before_other = admin.execute(
        text("SELECT full_name, phone FROM salonos.customers WHERE id = :c"),
        {"c": p4.other_customer_record},
    ).one()
    updated = api.patch(
        mine, "/portal/profile", {"full_name": "  Renamed Customer ", "phone": "+91 90000 11111"}
    )
    assert (
        updated.status_code == 200
        and updated.json()["full_name"] == "Renamed Customer"
        and updated.json()["phone"] == "+91 90000 11111"
    )
    assert api.patch(mine, "/portal/profile", {"full_name": "   "}).status_code == 422
    assert (
        api.patch(mine, "/portal/profile", {"full_name": "X", "phone": "letters"}).status_code
        == 422
    )
    for forged in (
        {"customer_id": str(p4.other_customer_record)},
        {"email": "x@example.test"},
        {"user_profile_id": str(world.owner_a.profile_id)},
    ):
        assert (
            api.patch(mine, "/portal/profile", {"full_name": "X", **forged}).status_code == 422
        ), forged
    after_other = admin.execute(
        text("SELECT full_name, phone FROM salonos.customers WHERE id = :c"),
        {"c": p4.other_customer_record},
    ).one()
    assert tuple(before_other) == tuple(after_other)
    audit = (
        admin.execute(
            text(
                "SELECT metadata FROM salonos.audit_logs WHERE action = 'customer.profile_updated' AND resource_id = :c"
            ),
            {"c": str(p4.customer_login)},
        )
        .scalars()
        .all()
    )
    assert audit and "Renamed" not in json.dumps(audit)  # which fields changed, never the values


def test_staff_and_other_roles_have_no_portal_profile(api: Api, world: World, p4: P4) -> None:
    for person in (
        world.staff_a1,
        p4.reception,
        world.manager_a1,
        world.accountant_a_all,
        world.no_access,
    ):
        assert api.get(person, "/portal/profile").status_code == 403, person.email


# =========================================================================== browsing
def test_catalogue_shows_only_published_customer_safe_data(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    make_service(api, world.owner_a, "Portal Test Colour", description="A description")
    make_service(api, world.owner_a, "Hidden Draft", status="draft")
    archived = make_service(api, world.owner_a, "Archived One")
    api.patch(world.owner_a, f"/services/{archived['id']}", {"status": "archived"})
    response = api.get(world.customer_a, "/portal/catalogue")
    assert response.status_code == 200
    names = {s["name"] for s in response.json()["services"]}
    assert (
        "Portal Test Colour" in names
        and "Hidden Draft" not in names
        and "Archived One" not in names
    )
    raw = response.text
    for forbidden in (
        "member_price",
        "1300",
        "source_reference",
        "organization_id",
        "is_best_seller",
        "status",
    ):
        assert forbidden not in raw, forbidden  # member prices and internal fields are never sent
    shown = next(s for s in response.json()["services"] if s["name"] == "Portal Test Colour")
    assert {v["label"]: v["price"] for v in shown["variants"]} == {
        "Short": "1500.00",
        "Long": "2500.00",
    }
    assert shown["duration_minutes"] is None  # unknown stays unknown, never 0


def test_unknown_prices_stay_unknown_and_retired_branch_overrides_are_ignored(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    service = make_service(api, world.owner_a, "Override Test")
    short = next(v for v in service["variants"] if v["label"] == "Short")
    long_ = next(v for v in service["variants"] if v["label"] == "Long")
    admin.execute(
        text("UPDATE salonos.service_variants SET regular_price = NULL WHERE id = :v"),
        {"v": long_["id"]},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, regular_price) VALUES (:o, :b, :v, 1111)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": short["id"]},
    )
    admin.commit()
    data = api.get(world.customer_a, "/portal/catalogue", branch_id=str(world.branch_a1)).json()
    item = next(s for s in data["services"] if s["name"] == "Override Test")
    prices = {v["label"]: v["price"] for v in item["variants"]}
    # Stage 2 rule (3.1): retired overrides are ignored, one price for every branch
    assert prices == {"Short": "1500.00", "Long": None}
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, is_available) VALUES (:o, :b, :v, false)"
        ),
        {"o": world.org_a, "b": world.branch_a2, "v": short["id"]},
    )
    admin.commit()
    at_a2 = api.get(world.customer_a, "/portal/catalogue", branch_id=str(world.branch_a2)).json()
    labels = {
        v["label"] for s in at_a2["services"] if s["name"] == "Override Test" for v in s["variants"]
    }
    assert labels == {"Short", "Long"}  # one menu for every branch


def test_branches_and_stylists_are_minimal(api: Api, world: World, p4: P4) -> None:
    branches = api.get(world.customer_a, "/portal/branches").json()
    assert {b["id"] for b in branches} == {str(world.branch_a1), str(world.branch_a2)}
    assert set(branches[0]) == {"id", "name", "city", "address", "timezone"}
    stylists = api.get(world.customer_a, f"/portal/branches/{world.branch_a1}/stylists")
    assert stylists.status_code == 200
    assert set(stylists.json()[0]) == {"id", "name"}  # no designation, skills, phone or e-mail
    assert "Test Stylist A2" not in stylists.text
    assert (
        api.get(world.customer_a, f"/portal/branches/{world.branch_b1}/stylists").status_code == 404
    )


# =========================================================================== availability
def avail(
    api: Api, who: Any, world: World, p4: P4, service: uuid.UUID | None = None, **extra: Any
) -> Any:
    return api.get(
        who,
        "/portal/availability",
        branch_id=str(world.branch_a1),
        date=DAY.date().isoformat(),
        services=[str(service or p4.svc_known)],
        **extra,
    )


def test_without_the_owners_slot_length_nothing_is_guessed(api: Api, world: World, p4: P4) -> None:
    monday_hours(api, world, p4.stylist1)
    body = avail(api, world.customer_a, world, p4).json()
    assert body["slots"] == [] and body["manual_review_required"] is True
    assert "slot_length_not_set" in body["reasons"]


def test_verified_slots_respect_schedule_breaks_and_existing_bookings(
    api: Api, world: World, p4: P4
) -> None:
    enable_portal(api, world, registration=False, slot=30)
    monday_hours(api, world, p4.stylist1)
    body = avail(api, world.customer_a, world, p4).json()
    starts = [s["starts_at"][11:16] for s in body["slots"]]  # UTC; branch is +05:30
    local = sorted(
        {
            f"{(int(t[:2]) * 60 + int(t[3:]) + 330) // 60 % 24:02d}:{(int(t[3:]) + 30) % 60:02d}"
            for t in starts
        }
    )
    assert local[0] == "10:00" and local[-1] == "17:00"  # the last 60-minute slot ends at 18:00
    assert not {"12:30", "13:00", "13:30"} & set(local)  # would overlap the 13:00-14:00 break
    assert all(s["stylist_ids"] == [str(p4.stylist1)] for s in body["slots"])
    assert body["manual_review_required"] is False and body["duration_minutes"] == 60

    # an existing booking removes the overlapping starts and reveals nothing about it
    api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer),
            "staff_id": str(p4.stylist1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": at(DAY, 11),
            "confirm": True,
        },
    )
    after = avail(api, world.customer_a, world, p4)
    assert (
        len(after.json()["slots"]) == len(body["slots"]) - 3
    )  # 10:30, 11:00, 11:30 starts overlap 11:00-12:00
    assert "Test Walk In" not in after.text and "customer" not in after.text.lower()


def test_staff_filter_leave_unknown_duration_and_missing_timezone(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    enable_portal(api, world, registration=False, slot=60)
    monday_hours(api, world, p4.stylist1)
    assert (
        avail(api, world.customer_a, world, p4, staff_id=str(p4.stylist2)).json()["slots"] == []
    )  # no schedule: unverifiable, not "free"
    assert (
        "no_schedules"
        in avail(api, world.customer_a, world, p4, staff_id=str(p4.stylist2)).json()["reasons"]
    )

    unknown = avail(api, world.customer_a, world, p4, service=p4.svc_unknown).json()
    assert (
        unknown["slots"] == []
        and "duration_unknown" in unknown["reasons"]
        and unknown["manual_review_required"]
    )

    admin.execute(
        text("INSERT INTO salonos.leave_types (organization_id, name) VALUES (:o, 'Leave')"),
        {"o": world.org_a},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, status, requested_by, decided_by, decided_at) "
            "SELECT :o, :s, id, :d, :d, 'APPROVED', :r, :b, now() FROM salonos.leave_types WHERE organization_id = :o"
        ),
        {
            "o": world.org_a,
            "s": p4.stylist1,
            "d": DAY.date(),
            "r": world.staff_a1.profile_id,
            "b": world.owner_a.profile_id,
        },
    )
    admin.commit()
    assert (
        avail(api, world.customer_a, world, p4).json()["slots"] == []
    )  # approved leave removes the day

    admin.execute(
        text("UPDATE salonos.branches SET timezone = NULL WHERE id = :b"), {"b": world.branch_a1}
    )
    admin.commit()
    assert "branch_timezone_missing" in avail(api, world.customer_a, world, p4).json()["reasons"]


def test_availability_is_for_customers_only_and_validates_input(
    api: Api, world: World, p4: P4
) -> None:
    for person in (world.staff_a1, world.accountant_a_all, world.no_access):
        assert avail(api, person, world, p4).status_code == 403, person.email
    assert (
        api.get(
            world.customer_a,
            "/portal/availability",
            branch_id=str(world.branch_a1),
            date="not-a-date",
            services=[str(p4.svc_known)],
        ).status_code
        == 422
    )
    assert (
        api.get(
            world.customer_a,
            "/portal/availability",
            branch_id=str(world.branch_a1),
            date=DAY.date().isoformat(),
        ).status_code
        == 422
    )
    assert (
        api.get(
            world.customer_a,
            "/portal/availability",
            branch_id=str(world.branch_b1),
            date=DAY.date().isoformat(),
            services=[str(p4.svc_known)],
        ).status_code
        == 404
    )


# =========================================================================== booking
def test_a_booking_request_is_pending_unassigned_and_preserves_the_preferred_stylist(
    api: Api, world: World, p4: P4
) -> None:
    response = api.post(
        world.customer_a,
        "/portal/bookings",
        booking_body(world, p4, requested_staff_id=str(p4.stylist1), customer_note="Hello"),
    )
    assert response.status_code == 201, response.text
    data = response.json()
    assert (
        data["status"] == "PENDING"
        and data["stylist_name"] is None
        and data["preferred_stylist_name"] == "Test Stylist One"
    )
    assert data["availability_verified"] is False  # no slot length: left for the salon to verify
    assert data["can_withdraw"] and data["can_request_change"]
    for forged in (
        {"status": "CONFIRMED"},
        {"staff_id": str(p4.stylist1)},
        {"customer_id": str(p4.other_customer_record)},
        {"source": "internal"},
    ):
        assert (
            api.post(
                world.customer_a,
                "/portal/bookings",
                booking_body(world, p4, **forged),  # type: ignore[arg-type]
            ).status_code
            == 422
        ), forged
    assert (
        api.post(
            world.customer_a,
            "/portal/bookings",
            booking_body(world, p4, hour=11) | {"starts_at": "2020-01-01T10:00:00+05:30"},
        ).status_code
        == 422
    )
    # the receptionist's normal Phase 4 approval workflow handles it
    confirmed = api.post(
        p4.reception, f"/appointments/{data['id']}/confirm", {"staff_id": str(p4.stylist1)}
    )
    assert confirmed.status_code == 200 and confirmed.json()["staff"]["id"] == str(p4.stylist1)
    assert (
        api.get(world.customer_a, f"/portal/appointments/{data['id']}").json()["status"]
        == "CONFIRMED"
    )


def test_the_slot_is_rechecked_when_the_request_is_submitted(
    api: Api, world: World, p4: P4
) -> None:
    enable_portal(api, world, registration=False, slot=30)
    monday_hours(api, world, p4.stylist1)
    first = api.post(
        world.customer_a,
        "/portal/bookings",
        booking_body(world, p4, requested_staff_id=str(p4.stylist1)),
    )
    assert first.status_code == 201 and first.json()["availability_verified"] is True
    api.post(
        p4.reception, f"/appointments/{first.json()['id']}/confirm", {"staff_id": str(p4.stylist1)}
    )  # the salon takes the slot
    taken = api.post(
        p4.other_customer_login,
        "/portal/bookings",
        booking_body(world, p4, requested_staff_id=str(p4.stylist1)),
    )
    assert taken.status_code == 409 and error_code(taken) == "slot_unavailable"
    off_grid = api.post(
        p4.other_customer_login,
        "/portal/bookings",
        booking_body(world, p4, hour=15, minute=10, requested_staff_id=str(p4.stylist1)),
    )
    assert off_grid.status_code == 409 and error_code(off_grid) == "slot_unavailable"
    outside = api.post(
        p4.other_customer_login,
        "/portal/bookings",
        booking_body(world, p4, hour=8, requested_staff_id=str(p4.stylist1)),
    )
    assert outside.status_code == 409
    free = api.post(
        p4.other_customer_login,
        "/portal/bookings",
        booking_body(world, p4, hour=15, requested_staff_id=str(p4.stylist1)),
    )
    assert free.status_code == 201 and free.json()["availability_verified"] is True


def test_unknown_duration_goes_to_manual_review_instead_of_guessing(
    api: Api, world: World, p4: P4
) -> None:
    enable_portal(api, world, registration=False, slot=30)
    monday_hours(api, world, p4.stylist1)
    body = booking_body(world, p4) | {"services": [{"service_id": str(p4.svc_unknown)}]}
    created = api.post(world.customer_a, "/portal/bookings", body)
    assert created.status_code == 201
    assert (
        created.json()["ends_at"] is None
        and created.json()["needs_manual_review"] is True
        and created.json()["availability_verified"] is False
    )


def test_the_old_phase4_endpoint_is_protected_by_the_same_rules(
    api: Api, world: World, p4: P4
) -> None:
    enable_portal(api, world, registration=False, slot=30)
    monday_hours(api, world, p4.stylist1)
    body = booking_body(world, p4, hour=15, minute=10, requested_staff_id=str(p4.stylist1))
    assert api.post(world.customer_a, "/booking-requests", body).status_code == 409


# =========================================================================== appointment management and privacy
def test_customers_see_only_their_own_appointments_and_safe_fields(
    api: Api, world: World, p4: P4
) -> None:
    mine = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4)).json()
    theirs = api.post(
        p4.other_customer_login, "/portal/bookings", booking_body(world, p4, hour=15)
    ).json()
    internal = api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer_login),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": at(DAY, 16),
            "internal_note": "Secret remark",
        },
    ).json()
    listing = api.get(world.customer_a, "/portal/appointments")
    ids = {a["id"] for a in listing.json()["items"]}
    assert ids == {mine["id"], internal["id"]} and theirs["id"] not in ids
    assert "Secret remark" not in listing.text
    assert set(listing.json()["items"][0]) == {
        "id",
        "branch_id",
        "branch_name",
        "status",
        "starts_at",
        "ends_at",
        "timezone",
        "services",
        "stylist_name",
        "preferred_stylist_name",
        "customer_note",
        "needs_manual_review",
        "can_withdraw",
        "can_request_change",
        "availability_verified",
    }
    for forged in (theirs["id"], str(uuid.uuid4())):
        assert api.get(world.customer_a, f"/portal/appointments/{forged}").status_code == 404
        assert (
            api.post(world.customer_a, f"/portal/appointments/{forged}/withdraw", {}).status_code
            == 404
        )
        assert (
            api.post(
                world.customer_a,
                f"/portal/appointments/{forged}/change-requests",
                {"kind": "cancel", "message": "please"},
            ).status_code
            == 404
        )
    assert api.get(p4.other_customer_login, f"/portal/appointments/{mine['id']}").status_code == 404
    assert api.get(world.owner_b, "/portal/appointments").status_code == 403


def test_upcoming_and_history_scopes(api: Api, world: World, p4: P4, admin: Connection) -> None:
    open_ = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4)).json()
    gone = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4, hour=15)).json()
    api.post(world.customer_a, f"/portal/appointments/{gone['id']}/withdraw", {})
    admin.execute(
        text(
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, status, source, starts_at, confirmed_at) VALUES (:o, :b, :c, 'COMPLETED', 'internal', '2020-01-01T10:00:00+00', now())"
        ),
        {"o": world.org_a, "b": world.branch_a1, "c": p4.customer_login},
    )
    admin.commit()
    upcoming = api.get(world.customer_a, "/portal/appointments", scope="upcoming").json()
    history = api.get(world.customer_a, "/portal/appointments", scope="history").json()
    assert [a["id"] for a in upcoming["items"]] == [open_["id"]]
    assert {a["status"] for a in history["items"]} == {"CANCELLED", "COMPLETED"}
    assert api.get(world.customer_a, "/portal/appointments", scope="everything").status_code == 422


def test_withdraw_and_change_requests_follow_the_phase4_rules(
    api: Api, world: World, p4: P4
) -> None:
    pending = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4)).json()
    withdrawn = api.post(world.customer_a, f"/portal/appointments/{pending['id']}/withdraw", {})
    assert withdrawn.status_code == 200 and withdrawn.json()["status"] == "CANCELLED"
    assert api.post(
        world.customer_a, f"/portal/appointments/{pending['id']}/withdraw", {}
    ).status_code in (403, 409)

    confirmed = api.post(
        world.customer_a, "/portal/bookings", booking_body(world, p4, hour=15)
    ).json()
    api.post(
        p4.reception, f"/appointments/{confirmed['id']}/confirm", {"staff_id": str(p4.stylist1)}
    )
    assert api.post(
        world.customer_a, f"/portal/appointments/{confirmed['id']}/withdraw", {}
    ).status_code in (403, 409)  # confirmed: ask the salon
    asked = api.post(
        world.customer_a,
        f"/portal/appointments/{confirmed['id']}/change-requests",
        {
            "kind": "reschedule",
            "message": "Could we start later?",
            "preferred_starts_at": at(DAY, 17),
        },
    )
    assert (
        asked.status_code == 200 and asked.json()["status"] == "CONFIRMED"
    )  # nothing changes until staff act
    assert (
        api.post(
            world.customer_a,
            f"/portal/appointments/{confirmed['id']}/change-requests",
            {"kind": "delete", "message": "x"},
        ).status_code
        == 422
    )
    history = api.get(p4.reception, f"/appointments/{confirmed['id']}/history").json()
    assert "change_requested" in [h["event_type"] for h in history]
    assert "change_requested" in [
        n["kind"] for n in api.get(p4.reception, "/notifications").json()["items"]
    ]
    assert (
        api.post(
            p4.reception, f"/appointments/{confirmed['id']}/reschedule", {"starts_at": at(DAY, 17)}
        ).status_code
        == 200
    )
    # no cancellation fee, deposit, deadline or penalty exists anywhere in the response
    # whole words only: a substring test is flaky because random UUID hex can contain "fee" (about 3% of runs)
    assert not re.search(r"(fee|deposit|penalty|deadline)", asked.text.lower())

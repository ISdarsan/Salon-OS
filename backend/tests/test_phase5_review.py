"""Independent pre-commit review checks for Phase 5: hardening, self-approval, duplicate claims, concurrency, status rules."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import KeyPair, World, _grant, _person
from tests.phase4_helpers import P4
from tests.phase5_helpers import DAY, P5, at, booking_body, enable_portal, enroll, set_email
from tests.test_phase4_rls import _denied


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5) -> Api:
    return Api(client, keys, world.org_a)


def test_every_security_definer_function_is_locked_down(admin: Connection) -> None:
    rows = admin.execute(
        text(
            "SELECT p.proname, p.prosecdef, coalesce(p.proconfig::text, ''), "
            "has_function_privilege('public', p.oid, 'EXECUTE') "
            "FROM pg_proc p WHERE p.pronamespace = 'salonos_private'::regnamespace"
        )
    ).all()
    assert len(rows) >= 30
    for name, definer, config, public_exec in rows:
        assert not public_exec, f"{name} must not be executable by PUBLIC"
        if definer:
            assert "search_path=" in config.replace(" ", ""), (
                f"{name} must pin an empty search_path"
            )
    portal = {r[0] for r in rows if r[0].startswith("portal_")}
    assert {
        "portal_enroll",
        "portal_open_link_request",
        "portal_decide_link",
        "portal_update_profile",
    } <= portal
    for fn in ("portal_decide_link", "portal_enroll", "portal_open_link_request"):
        assert admin.execute(
            text("SELECT has_function_privilege('salonos_app', :f, 'EXECUTE')"),
            {
                "f": f"salonos_private.{fn}({'uuid, boolean, uuid, text' if fn == 'portal_decide_link' else 'text' if fn == 'portal_enroll' else 'uuid'})"
            },
        ).scalar_one()
    # the login-to-customer column cannot be written by ordinary updates
    assert not admin.execute(
        text(
            "SELECT has_column_privilege('salonos_app', 'salonos.customers', 'user_profile_id', 'UPDATE')"
        )
    ).scalar_one()


def test_a_reviewer_cannot_approve_their_own_link_request(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    """A person who is both a customer account and a front-desk reviewer still cannot decide their own request."""
    set_email(admin, p4.customer, p5.newcomer.email)
    enable_portal(api, world)
    assert enroll(client, keys, p5.newcomer, p5.slug).status_code == 200
    _grant(admin, p5.newcomer, world.org_a, "receptionist", world.branch_a1)  # now also a reviewer
    admin.commit()
    assert api.get(p5.newcomer, "/portal/me").json()["state"] == "link_pending"
    request = api.get(p5.newcomer, "/portal-admin/link-requests").json()[0]
    own = api.post(
        p5.newcomer,
        f"/portal-admin/link-requests/{request['id']}/decision",
        {"approve": True, "customer_id": str(p4.customer)},
    )
    assert own.status_code == 409  # refused by the function ("cannot decide your own request")
    assert (
        admin.execute(
            text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
        ).scalar_one()
        is None
    )
    # a different reviewer can
    assert (
        api.post(
            p4.reception,
            f"/portal-admin/link-requests/{request['id']}/decision",
            {"approve": True, "customer_id": str(p4.customer)},
        ).status_code
        == 204
    )


def test_two_accounts_cannot_both_claim_the_same_record(
    api: Api,
    client: TestClient,
    keys: KeyPair,
    world: World,
    p4: P4,
    p5: P5,
    admin: Connection,
) -> None:
    set_email(admin, p4.customer, p5.newcomer.email)
    second = replace(
        p5.second, email=p5.newcomer.email
    )  # a second login presenting the same e-mail
    enable_portal(api, world)
    for person in (p5.newcomer, second):
        assert enroll(client, keys, person, p5.slug).status_code == 200
        assert api.get(person, "/portal/me").json()["state"] == "link_pending"
    requests = {
        r["requester_name"]: r["id"]
        for r in api.get(p4.reception, "/portal-admin/link-requests").json()
    }
    assert len(requests) == 2
    first, other = requests["Newcomer"], requests["Second Account"]
    body = {"approve": True, "customer_id": str(p4.customer)}
    assert (
        api.post(p4.reception, f"/portal-admin/link-requests/{first}/decision", body).status_code
        == 204
    )
    assert (
        api.post(p4.reception, f"/portal-admin/link-requests/{other}/decision", body).status_code
        == 409
    )
    owner = admin.execute(
        text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
    ).scalar_one()
    assert owner == p5.newcomer.profile_id
    audit = set(
        admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE resource_id = :r"), {"r": first}
        )
        .scalars()
        .all()
    )
    assert {"customer.link_requested", "customer.link_approved"} <= audit


@pytest.mark.usefixtures("ready_a1")
def test_concurrent_confirmations_of_one_slot_allow_exactly_one(
    api: Api, client: TestClient, world: World, p4: P4
) -> None:
    """Customers may ask for the same time (requests are PENDING and hold nothing); confirming is serialized per stylist."""
    ids = []
    people = [world.customer_a, p4.other_customer_login]
    for person in people * 2:
        created = api.post(
            person, "/portal/bookings", booking_body(world, p4, requested_staff_id=str(p4.stylist1))
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["id"])
    barrier = threading.Barrier(len(ids))

    def confirm(appointment_id: str) -> int:
        barrier.wait()
        return int(
            api.post(
                p4.reception,
                f"/appointments/{appointment_id}/confirm",
                {"staff_id": str(p4.stylist1)},
            ).status_code
        )

    with ThreadPoolExecutor(max_workers=len(ids)) as pool:
        codes = sorted(pool.map(confirm, ids))
    assert codes.count(200) == 1 and codes.count(409) == len(ids) - 1, codes
    confirmed = api.get(p4.reception, "/appointments", status="CONFIRMED").json()
    assert confirmed["total"] == 1


@pytest.mark.usefixtures("ready_a1")
def test_the_portal_cannot_bypass_the_appointment_status_rules(
    api: Api, world: World, p4: P4, database: Database, admin: Connection
) -> None:
    mine = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4)).json()
    # a pending request cannot be confirmed, started, completed or marked no-show by the customer, through any route
    for path, payload in (
        ("confirm", {}),
        ("status", {"status": "COMPLETED"}),
        ("assign", {"staff_id": str(p4.stylist1)}),
        ("reschedule", {"starts_at": at(DAY, 15)}),
    ):
        assert (
            api.post(world.customer_a, f"/appointments/{mine['id']}/{path}", payload).status_code
            == 403
        ), path
    assert (
        api.patch(
            world.customer_a, f"/appointments/{mine['id']}", {"customer_note": "x"}
        ).status_code
        == 403
    )
    # direct database writes as the customer cannot change the status of a confirmed or finished booking
    api.post(p4.reception, f"/appointments/{mine['id']}/confirm", {"staff_id": str(p4.stylist1)})
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.appointments SET status = 'CANCELLED' WHERE id = :i",
        i=mine["id"],
    )
    assert _denied(
        database,
        world.customer_a,
        "UPDATE salonos.appointments SET status = 'COMPLETED' WHERE id = :i",
        i=mine["id"],
    )
    # finished bookings cannot be withdrawn or changed
    api.post(p4.reception, f"/appointments/{mine['id']}/status", {"status": "IN_PROGRESS"})
    api.post(p4.reception, f"/appointments/{mine['id']}/status", {"status": "COMPLETED"})
    assert api.post(
        world.customer_a, f"/portal/appointments/{mine['id']}/withdraw", {}
    ).status_code in (403, 409)
    assert (
        api.post(
            world.customer_a,
            f"/portal/appointments/{mine['id']}/change-requests",
            {"kind": "cancel", "message": "please"},
        ).status_code
        == 409
    )
    with pytest.raises(
        DBAPIError
    ):  # final states are final even for the owner connection (trigger)
        admin.execute(
            text("UPDATE salonos.appointments SET status = 'PENDING' WHERE id = :i"),
            {"i": mine["id"]},
        )
    admin.rollback()


def test_customer_scheduling_visibility_is_minimal(api: Api, world: World, p4: P4) -> None:
    enable_portal(api, world, registration=False, slot=30)
    body = api.get(
        world.customer_a,
        "/portal/availability",
        branch_id=str(world.branch_a1),
        date=DAY.date().isoformat(),
        services=[str(p4.svc_known)],
    ).json()
    assert set(body) == {
        "branch_id",
        "date",
        "timezone",
        "duration_minutes",
        "slot_minutes",
        "slots",
        "stylists",
        "manual_review_required",
        "reasons",
    }
    assert all(set(s) == {"starts_at", "stylist_ids"} for s in body["slots"])
    assert all(set(s) == {"id", "name"} for s in body["stylists"])
    # no schedule, leave or customer endpoints are reachable for customers
    for path in (
        f"/branches/{world.branch_a1}/schedules",
        "/leave-requests",
        "/attendance",
        "/customers",
    ):
        assert api.get(world.customer_a, path).status_code in (403, 404), path


def test_portal_admin_endpoints_enforce_their_permissions(
    api: Api, world: World, p4: P4, p5: P5
) -> None:
    calls: list[tuple[str, str, Any]] = [
        ("get", "/portal-admin/link-requests", None),
        ("get", "/portal-admin/consent-versions", None),
        ("get", "/portal-admin/privacy-requests", None),
        ("put", "/portal-admin/settings", {"self_registration_enabled": True}),
        ("post", "/portal-admin/consent-versions", {"purpose": "x_y", "title": "T", "body": "B"}),
    ]
    allowed = {
        "/portal-admin/link-requests": {
            world.owner_a.email,
            world.manager_a1.email,
            p4.reception.email,
        },
        "/portal-admin/consent-versions": {world.owner_a.email},
        "/portal-admin/privacy-requests": {world.owner_a.email},
        "/portal-admin/settings": {world.owner_a.email},
    }
    people = [
        world.owner_a,
        world.manager_a1,
        p4.reception,
        world.staff_a1,
        world.accountant_a_all,
        world.customer_a,
        world.no_access,
        world.owner_b,
    ]
    for method, path, payload in calls:
        for person in people:
            response = (
                getattr(api, method)(person, path, payload)
                if payload is not None
                else getattr(api, method)(person, path)
            )
            ok = response.status_code < 300
            should = person.email in allowed.get(path, set()) and person is not world.owner_b
            assert ok == should, (method, path, person.email, response.status_code)


def test_unverified_email_match_is_only_a_hint(
    api: Api, client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5, admin: Connection
) -> None:
    """Even a perfect e-mail match leaves the record unlinked and unreadable until a person approves."""
    set_email(admin, p4.customer, p5.newcomer.email)
    enable_portal(api, world)
    enroll(client, keys, p5.newcomer, p5.slug)
    api.get(p5.newcomer, "/portal/me")
    assert api.get(p5.newcomer, "/portal/profile").status_code == 409
    assert api.get(p5.newcomer, "/portal/appointments").json()["total"] == 0
    assert api.get(p5.newcomer, "/portal/my-data").status_code in (200, 409)
    assert (
        admin.execute(
            text("SELECT user_profile_id FROM salonos.customers WHERE id = :c"), {"c": p4.customer}
        ).scalar_one()
        is None
    )
    _ = _person  # (helper import kept for symmetry with other review tests)

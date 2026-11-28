"""Stage 2 (master prompt 3.1): branch readiness, closures, enforced opening hours, one menu and one price.

Synthetic data only. Weekday convention for branch hours: 0 = Monday ... 6 = Sunday."""

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url

from tests.api_helpers import Api, error_code, make_service
from tests.helpers import KeyPair, World, _grant, _person
from tests.phase4_helpers import P4, at, make_branch_ready, monday
from tests.phase5_helpers import booking_body
from tests.test_phase4_migration import _config

DAY = monday()  # Monday 2031-03-03 00:00 local (Asia/Kolkata, set on Branch A1 by the p4 fixture)


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


def hours(
    open_days: tuple[int, ...] = (0, 1, 2, 3, 4, 5), opens: str = "10:00", closes: str = "20:00"
) -> dict[str, Any]:
    return {
        "days": [
            {
                "weekday": d,
                "is_open": d in open_days,
                "opens_at": opens if d in open_days else None,
                "closes_at": closes if d in open_days else None,
            }
            for d in range(7)
        ]
    }


def set_hours(api: Api, world: World, **kw: Any) -> None:
    done = api.put(world.owner_a, f"/branches/{world.branch_a1}/business-hours", hours(**kw))
    assert done.status_code == 200, done.text


def appointment(world: World, p4: P4, **extra: Any) -> dict[str, Any]:
    return {
        "branch_id": str(world.branch_a1),
        "customer_id": str(p4.customer),
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(DAY, 11),
        **extra,
    }


def checks(response: Any) -> dict[str, bool]:
    return {c["code"]: c["ok"] for c in response.json()["checks"]}


# ------------------------------------------------------------------------------------------ time zone default
def test_a_new_branch_gets_the_default_zone_and_an_unknown_zone_is_refused(
    api: Api, world: World
) -> None:
    made = api.post(world.owner_a, "/branches", {"name": "Zone Branch", "branch_code": "ZB-1"})
    assert made.status_code == 201, made.text
    assert made.json()["timezone"] == "Asia/Kolkata"
    explicit = api.post(
        world.owner_a,
        "/branches",
        {"name": "Zone Two", "branch_code": "ZB-2", "timezone": "Europe/Paris"},
    )
    assert explicit.status_code == 201 and explicit.json()["timezone"] == "Europe/Paris"
    bad = api.post(
        world.owner_a,
        "/branches",
        {"name": "Zone Bad", "branch_code": "ZB-3", "timezone": "Mars/Olympus"},
    )
    assert bad.status_code == 422, bad.text


# ------------------------------------------------------------------------------------------ readiness
def test_readiness_lists_what_is_missing_and_turns_ready_only_when_everything_exists(
    api: Api, world: World, admin: Connection
) -> None:
    made = api.post(world.owner_a, "/branches", {"name": "Ready Branch", "branch_code": "RB-1"})
    branch = made.json()["id"]
    url = f"/branches/{branch}/readiness"

    first = api.get(world.owner_a, url)
    assert first.status_code == 200, first.text
    assert first.json()["ready_for_public_booking"] is False
    assert checks(first) == {
        "timezone": True,
        "business_hours": False,
        "active_manager": False,
        "bookable_staff": False,
        "tax_configuration": False,
    }
    # tax configuration is reported but never blocks public booking (D-024)
    assert {c["code"]: c["required_for_public_booking"] for c in first.json()["checks"]}[
        "tax_configuration"
    ] is False

    assert api.put(world.owner_a, f"/branches/{branch}/business-hours", hours()).status_code == 200
    after_hours = api.get(world.owner_a, url)
    assert checks(after_hours)["business_hours"] is True
    assert after_hours.json()["ready_for_public_booking"] is False

    manager = _person(admin, "ready_manager")
    _grant(admin, manager, world.org_a, "branch_manager", uuid.UUID(branch))
    staff_id = admin.execute(
        text(
            "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Ready Stylist') RETURNING id"
        ),
        {"o": world.org_a},
    ).scalar_one()
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
        ),
        {"o": world.org_a, "s": staff_id, "b": branch},
    )
    admin.commit()
    unscheduled = api.get(world.owner_a, url)
    assert checks(unscheduled)["active_manager"] is True
    assert (
        checks(unscheduled)["bookable_staff"] is False
    )  # a stylist without any schedule is not bookable

    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) "
            "VALUES (:o, :s, :b, 1, '10:00', '18:00', '2031-01-01')"
        ),
        {"o": world.org_a, "s": staff_id, "b": branch},
    )
    admin.commit()
    ready = api.get(world.owner_a, url)
    assert ready.json()["ready_for_public_booking"] is True, ready.text


def test_a_branch_with_every_day_closed_is_not_ready(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    make_branch_ready(admin, world, p4)
    assert api.get(world.owner_a, f"/branches/{world.branch_a1}/readiness").json()[
        "ready_for_public_booking"
    ]
    set_hours(api, world, open_days=())
    closed = api.get(world.owner_a, f"/branches/{world.branch_a1}/readiness")
    assert checks(closed)["business_hours"] is False
    assert closed.json()["ready_for_public_booking"] is False


def test_who_may_read_readiness(api: Api, world: World) -> None:
    own = f"/branches/{world.branch_a1}/readiness"
    assert api.get(world.manager_a1, own).status_code == 200
    assert api.get(world.manager_a1, f"/branches/{world.branch_a2}/readiness").status_code == 403
    assert api.get(world.customer_a, own).status_code == 403
    assert api.get(world.staff_a1, own).status_code == 403  # the staff role has no staff.read
    assert api.get(world.owner_a, f"/branches/{world.branch_b1}/readiness").status_code == 404


# ------------------------------------------------------------------------------------------ closures
def test_closures_are_created_listed_cancelled_and_audited(
    api: Api, world: World, admin: Connection
) -> None:
    url = f"/branches/{world.branch_a1}/closures"
    body = {
        "starts_on": "2031-03-10",
        "ends_on": "2031-03-11",
        "kind": "holiday",
        "reason": "Synthetic festival",
    }
    made = api.post(world.owner_a, url, body)
    assert made.status_code in (200, 201), made.text
    closure = made.json()
    assert closure["status"] == "active" and closure["kind"] == "holiday"

    listed = api.get(world.manager_a1, url).json()
    assert [c["id"] for c in (listed if isinstance(listed, list) else listed["items"])] == [
        closure["id"]
    ]

    cancelled = api.post(world.owner_a, f"{url}/{closure['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    again = api.post(world.owner_a, f"{url}/{closure['id']}/cancel")
    assert again.status_code == 409
    remaining = api.get(world.owner_a, url).json()
    assert (remaining if isinstance(remaining, list) else remaining["items"]) == []

    actions = {
        r[0]
        for r in admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE branch_id = :b"),
            {"b": world.branch_a1},
        )
    }
    assert {"branch.closure_created", "branch.closure_cancelled"} <= actions


def test_closure_validation_and_permissions(api: Api, world: World) -> None:
    url = f"/branches/{world.branch_a1}/closures"
    good = {
        "starts_on": "2031-04-01",
        "ends_on": "2031-04-01",
        "kind": "closure",
        "reason": "Synthetic repair",
    }
    assert api.post(world.owner_a, url, {**good, "ends_on": "2031-03-31"}).status_code == 422
    assert api.post(world.owner_a, url, {**good, "reason": "x"}).status_code == 422
    assert api.post(world.owner_a, url, {**good, "kind": "party"}).status_code == 422
    for person in (world.manager_a1, world.staff_a1, world.customer_a, world.accountant_a_all):
        assert api.post(person, url, good).status_code == 403
    assert api.get(world.customer_a, url).status_code == 403
    assert api.post(world.owner_a, f"/branches/{world.branch_b1}/closures", good).status_code == 404


# ------------------------------------------------------------------------------------------ enforced hours
def test_booking_outside_hours_is_refused_and_inside_hours_is_accepted(
    api: Api, world: World, p4: P4
) -> None:
    set_hours(api, world)  # Monday-Saturday 10:00-20:00, Sunday closed
    early = api.post(p4.reception, "/appointments", appointment(world, p4, starts_at=at(DAY, 9)))
    assert early.status_code == 409 and error_code(early) == "outside_business_hours", early.text
    late = api.post(
        p4.reception, "/appointments", appointment(world, p4, starts_at=at(DAY, 19, 30))
    )
    assert (
        late.status_code == 409 and error_code(late) == "outside_business_hours"
    )  # 60 min runs past 20:00
    inside = api.post(p4.reception, "/appointments", appointment(world, p4, starts_at=at(DAY, 11)))
    assert inside.status_code == 201, inside.text
    sunday = DAY + timedelta(days=6)
    closed = api.post(
        p4.reception, "/appointments", appointment(world, p4, starts_at=at(sunday, 11))
    )
    assert closed.status_code == 409 and "branch_closed_day" in closed.json()["error"]["reasons"]


def test_a_closure_blocks_that_date_and_cancelling_it_reopens_it(
    api: Api, world: World, p4: P4
) -> None:
    set_hours(api, world)
    tuesday = DAY + timedelta(days=1)
    made = api.post(
        world.owner_a,
        f"/branches/{world.branch_a1}/closures",
        {
            "starts_on": "2031-03-04",
            "ends_on": "2031-03-04",
            "kind": "holiday",
            "reason": "Synthetic holiday",
        },
    )
    assert made.status_code in (200, 201), made.text
    blocked = api.post(
        p4.reception, "/appointments", appointment(world, p4, starts_at=at(tuesday, 11))
    )
    assert blocked.status_code == 409 and "branch_closure" in blocked.json()["error"]["reasons"]
    api.post(world.owner_a, f"/branches/{world.branch_a1}/closures/{made.json()['id']}/cancel")
    reopened = api.post(
        p4.reception, "/appointments", appointment(world, p4, starts_at=at(tuesday, 11))
    )
    assert reopened.status_code == 201, reopened.text


def test_an_override_needs_a_reason_and_is_audited(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    """Who may override follows the same permission as the stylist-schedule override (appointment.assign);
    Stage 3 reshapes which role holds it (decision D-025)."""
    set_hours(api, world)
    early = appointment(world, p4, starts_at=at(DAY, 9))
    no_reason = api.post(world.manager_a1, "/appointments", {**early, "override_schedule": True})
    assert no_reason.status_code == 409 and error_code(no_reason) == "outside_business_hours"
    short = api.post(
        world.manager_a1,
        "/appointments",
        {**early, "override_schedule": True, "override_reason": "ab"},
    )
    assert short.status_code in (409, 422)
    # the reason alone is not enough without the flag
    flagless = api.post(
        world.manager_a1, "/appointments", {**early, "override_reason": "Synthetic early start"}
    )
    assert flagless.status_code == 409
    allowed = api.post(
        world.manager_a1,
        "/appointments",
        {**early, "override_schedule": True, "override_reason": "Synthetic early start"},
    )
    assert allowed.status_code == 201, allowed.text
    row = admin.execute(
        text(
            "SELECT actor_user_id, metadata FROM salonos.audit_logs "
            "WHERE action = 'appointment.hours_override' AND branch_id = :b"
        ),
        {"b": world.branch_a1},
    ).one()
    assert row[0] == world.manager_a1.profile_id
    assert row[1]["reason"] == "Synthetic early start"
    assert "outside_business_hours" in row[1]["reasons"]
    # nobody without the permission can override, whatever they send
    denied = api.post(
        world.staff_a1,
        "/appointments",
        {**early, "override_schedule": True, "override_reason": "Synthetic early start"},
    )
    assert denied.status_code == 403


def test_without_hours_staff_can_still_book_internally(api: Api, world: World, p4: P4) -> None:
    """Hours not set yet is "unverified", never "open" and never a hard stop for the internal calendar."""
    made = api.post(p4.reception, "/appointments", appointment(world, p4, starts_at=at(DAY, 23)))
    assert made.status_code == 201, made.text


def test_rescheduling_outside_hours_is_refused(api: Api, world: World, p4: P4) -> None:
    set_hours(api, world)
    made = api.post(
        p4.reception, "/appointments", appointment(world, p4, starts_at=at(DAY, 11))
    ).json()
    moved = api.post(
        p4.reception, f"/appointments/{made['id']}/reschedule", {"starts_at": at(DAY, 7)}
    )
    assert moved.status_code == 409 and error_code(moved) == "outside_business_hours", moved.text


# ------------------------------------------------------------------------------------------ public booking gate
def test_a_customer_cannot_book_online_until_the_branch_is_ready(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    blocked = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4))
    assert blocked.status_code == 409 and error_code(blocked) == "branch_not_ready", blocked.text
    make_branch_ready(admin, world, p4)
    still_blocked_by_hours = api.post(
        world.customer_a, "/portal/bookings", booking_body(world, p4, hour=7)
    )
    assert still_blocked_by_hours.status_code == 409
    assert error_code(still_blocked_by_hours) == "outside_business_hours"
    ok = api.post(world.customer_a, "/portal/bookings", booking_body(world, p4, hour=11))
    assert ok.status_code == 201, ok.text


# ------------------------------------------------------------------------------------------ one menu, one price
def test_overrides_are_retired_in_the_menu_the_pos_and_the_portal(
    api: Api, world: World, admin: Connection
) -> None:
    service = make_service(api, world.owner_a, "One Price", variants=[{"regular_price": "800"}])
    variant = service["variants"][0]["id"]
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, regular_price) "
            "VALUES (:o, :b, :v, 500)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": variant},
    )
    admin.commit()
    refused = api.put(
        world.owner_a,
        f"/branches/{world.branch_a2}/variants/{variant}/override",
        {"regular_price": "700"},
    )
    assert refused.status_code == 409 and error_code(refused) == "branch_overrides_retired"
    for branch in (world.branch_a1, world.branch_a2):
        menu = api.get(world.owner_a, f"/branches/{branch}/catalogue").json()
        entry = next(s for s in menu if s["service_id"] == service["id"])
        assert entry["variants"][0]["regular_price"] == "800.00"
        assert entry["variants"][0]["price_overridden"] is False
    portal = api.get(world.customer_a, "/portal/catalogue", branch_id=str(world.branch_a1)).json()
    item = next(s for s in portal["services"] if s["name"] == "One Price")
    assert item["variants"][0]["price"] == "800.00"


# ------------------------------------------------------------------------------------------ migration 0022
@pytest.fixture
def scratch_url(admin_server_url: str) -> Iterator[str]:
    name = f"salonos_mig22_{uuid.uuid4().hex[:8]}"
    server = make_url(admin_server_url)
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        with engine.connect() as connection:
            connection.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"),
                {"n": name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        engine.dispose()


def _scalar(url: str, sql: str) -> object:
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(text(sql)).scalar_one()
    engine.dispose()
    return value


FUNCTIONS = (
    "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
    "WHERE n.nspname = 'salonos_private' AND p.proname IN "
    "('branch_readiness_facts', 'branch_hours_for_booking', 'branch_closures_for_booking')"
)


def test_0022_upgrades_from_0021_with_data_and_downgrades_cleanly(scratch_url: str) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0021_app_role_set_option")
    engine = create_engine(scratch_url)
    with engine.begin() as connection:
        org = connection.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig22 Org', 'mig22-org') RETURNING id"
            )
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'Mig22 Branch', 'M22')"
            ),
            {"o": org},
        )
    engine.dispose()
    assert _scalar(scratch_url, "SELECT to_regclass('salonos.branch_closures') IS NULL") is True

    command.upgrade(config, "0022_branch_readiness")
    assert _scalar(scratch_url, "SELECT to_regclass('salonos.branch_closures') IS NOT NULL") is True
    assert _scalar(scratch_url, FUNCTIONS) == 3
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.branches") == 1
    # forced RLS, and no grant to the Supabase API roles
    assert (
        _scalar(
            scratch_url,
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'salonos.branch_closures'::regclass",
        )
        is True
    )
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'salonos' "
            "AND table_name = 'branch_closures' AND grantee IN ('anon', 'authenticated', 'service_role', 'PUBLIC')",
        )
        == 0
    )

    command.downgrade(config, "0021_app_role_set_option")
    assert _scalar(scratch_url, "SELECT to_regclass('salonos.branch_closures') IS NULL") is True
    assert _scalar(scratch_url, FUNCTIONS) == 0
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.branches") == 1
    )  # data survives the round trip
    command.upgrade(config, "head")

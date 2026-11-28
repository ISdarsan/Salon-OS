"""Workflow A: an owner provisions a branch (create, timezone, business hours); nobody else may, and tenants stay apart."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from tests.api_helpers import Api
from tests.helpers import KeyPair, World


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


def day(
    weekday: int, opens: str | None = "09:00", closes: str | None = "18:00", **extra: Any
) -> dict[str, Any]:
    return {
        "weekday": weekday,
        "is_open": opens is not None,
        "opens_at": opens,
        "closes_at": closes,
        **extra,
    }


def set_zone(api: Api, world: World, branch: uuid.UUID | None = None) -> None:
    done = api.patch(
        world.owner_a,
        f"/branches/{branch or world.branch_a1}/settings",
        {"timezone": "Asia/Kolkata"},
    )
    assert done.status_code == 200, done.text


def url(world: World, branch: uuid.UUID | None = None) -> str:
    return f"/branches/{branch or world.branch_a1}/business-hours"


def test_workflow_a_an_owner_provisions_a_branch_with_zone_hours_and_tax_settings(
    api: Api, world: World, admin: Connection
) -> None:
    created = api.post(
        world.owner_a,
        "/branches",
        {
            "name": f"Onboarding Branch {uuid.uuid4().hex[:8]}",
            "branch_code": f"ONB-{uuid.uuid4().hex[:8].upper()}",
            "city": "Testville",
        },
    )
    assert created.status_code == 201, created.text
    branch = uuid.UUID(created.json()["id"])
    # Stage 2 rule (3.1): a new branch starts with the approved default zone; Admin can change it afterwards.
    assert created.json()["timezone"] == "Asia/Kolkata"

    set_zone(api, world, branch)
    done = api.put(
        world.owner_a,
        url(world, branch),
        {"days": [day(0), day(1), day(2), day(3, "10:00", "20:30"), day(6, None, None)]},
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["configured"] is True and body["timezone"] == "Asia/Kolkata"
    assert [(d["weekday"], d["is_open"]) for d in body["days"]] == [
        (0, True),
        (1, True),
        (2, True),
        (3, True),
        (6, False),
    ]
    assert body["days"][3]["opens_at"] == "10:00:00" and body["days"][3]["closes_at"] == "20:30:00"
    # an unconfigured weekday is not "closed": it simply has no row
    assert {d["weekday"] for d in body["days"]}.isdisjoint({4, 5})

    # the branch is visible in the owner's list, and the changes are audited with the actor
    listed = api.get(world.owner_a, "/branches").json()["items"]
    assert str(branch) in {b["id"] for b in listed}
    actions = {
        r[0]
        for r in admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE branch_id = :b"), {"b": branch}
        )
    }
    assert {"branch.created", "branch.timezone_set", "branch.business_hours_set"} <= actions


def test_owner_can_edit_branch_details_but_other_roles_cannot(api: Api, world: World) -> None:
    response = api.patch(
        world.owner_a,
        f"/branches/{world.branch_a1}",
        {
            "name": "Branch One Updated",
            "city": "Test City",
            "timezone": "Asia/Kolkata",
            "status": "inactive",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Branch One Updated"
    assert response.json()["city"] == "Test City"
    assert response.json()["timezone"] == "Asia/Kolkata"
    assert response.json()["status"] == "inactive"

    for who in (world.manager_a1, world.staff_a1, world.accountant_a_all):
        denied = api.patch(who, f"/branches/{world.branch_a1}", {"name": "Denied"})
        assert denied.status_code in (403, 404), (who, denied.text)


def test_today_view_requires_branch_permission_and_never_calls_missing_record_absent(
    api: Api, world: World
) -> None:
    response = api.get(world.owner_a, "/today", branch_id=str(world.branch_a1))
    assert response.status_code == 200, response.text
    body = response.json()
    assert {"scheduled", "present", "approved_leave", "not_marked_yet"} <= set(body["counts"])
    assert all(
        person["state"] in ("present", "approved_leave", "not_marked_yet")
        for person in body["people"]
    )
    denied = api.get(world.manager_a1, "/today", branch_id=str(world.branch_a2))
    assert denied.status_code in (403, 404), denied.text


def test_hours_can_be_changed_and_a_day_can_be_closed_without_touching_other_days(
    api: Api, world: World
) -> None:
    set_zone(api, world)
    assert api.put(world.owner_a, url(world), {"days": [day(0), day(1)]}).status_code == 200
    changed = api.put(
        world.owner_a, url(world), {"days": [day(1, None, None), day(0, "08:30", "12:00")]}
    )
    assert changed.status_code == 200, changed.text
    days = {d["weekday"]: d for d in changed.json()["days"]}
    assert days[0]["opens_at"] == "08:30:00" and days[0]["closes_at"] == "12:00:00"
    assert days[1]["is_open"] is False and days[1]["opens_at"] is None
    assert len(days) == 2


@pytest.mark.parametrize(
    "days",
    [
        [],  # nothing to set
        [day(7)],  # no such weekday
        [day(-1)],
        [day(0, "18:00", "09:00")],  # closes before it opens
        [day(0, "09:00", "09:00")],  # empty interval
        [day(0, "22:00", "02:00")],  # overnight spans are not supported
        [day(0), day(0, "10:00", "11:00")],  # the same weekday twice
        [day(0, "09:00", None)],  # open without a closing time
        [
            {"weekday": 0, "is_open": False, "opens_at": "09:00", "closes_at": None}
        ],  # closed with a time
        [
            day(0, "09:00+05:30", "18:00+05:30")
        ],  # a UTC offset has no meaning for local opening times
        [day(0, "25:00", "26:00")],
        [{"weekday": 0, "is_open": "maybe"}],
        [day(0, extra_field=1)],
    ],
)
def test_invalid_hours_are_rejected_and_nothing_is_stored(
    api: Api, world: World, admin: Connection, days: list[Any]
) -> None:
    set_zone(api, world)
    response = api.put(world.owner_a, url(world), {"days": days})
    assert response.status_code == 422, response.text
    count = admin.execute(
        text("SELECT count(*) FROM salonos.branch_business_hours WHERE organization_id = :o"),
        {"o": world.org_a},
    ).scalar_one()
    assert count == 0


def test_a_second_request_with_the_same_content_changes_nothing(
    api: Api, world: World, admin: Connection
) -> None:
    set_zone(api, world)
    body = {"days": [day(0), day(1)]}
    first = api.put(world.owner_a, url(world), body)
    second = api.put(world.owner_a, url(world), body)
    assert first.status_code == second.status_code == 200 and first.json() == second.json()
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.branch_business_hours WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
        == 2
    )


def test_only_organization_wide_branch_managers_set_hours_but_branch_staff_can_read_them(
    api: Api, world: World
) -> None:
    set_zone(api, world)
    assert api.put(world.owner_a, url(world), {"days": [day(0)]}).status_code == 200
    for who in (
        world.manager_a1,
        world.staff_a1,
        world.accountant_a_all,
        world.customer_a,
        world.no_access,
    ):
        denied = api.put(who, url(world), {"days": [day(1)]})
        assert denied.status_code in (403, 404), (who, denied.text)
    assert len(api.get(world.owner_a, url(world)).json()["days"]) == 1  # nothing slipped through
    assert (
        api.get(world.manager_a1, url(world)).status_code == 200
    )  # reading follows branch.read at that branch


def test_hours_of_a_branch_you_cannot_see_are_not_readable(api: Api, world: World) -> None:
    set_zone(api, world, world.branch_a2)
    assert (
        api.put(world.owner_a, url(world, world.branch_a2), {"days": [day(0)]}).status_code == 200
    )
    hidden = api.get(
        world.manager_a1, url(world, world.branch_a2)
    )  # manager_a1 is a manager at A1 only
    assert hidden.status_code in (403, 404)


def test_another_organization_cannot_read_or_set_the_hours(
    client: TestClient, keys: KeyPair, api: Api, world: World, admin: Connection
) -> None:
    set_zone(api, world)
    assert api.put(world.owner_a, url(world), {"days": [day(0)]}).status_code == 200
    other = Api(client, keys, world.org_b)
    # as org B's owner, addressing org B with org A's branch id, and addressing org A directly
    assert other.get(world.owner_b, url(world)).status_code in (403, 404)
    assert other.put(world.owner_b, url(world), {"days": [day(1)]}).status_code in (403, 404)
    assert api.get(world.owner_b, url(world)).status_code in (403, 404)
    assert api.put(world.owner_b, url(world), {"days": [day(1)]}).status_code in (403, 404)
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.branch_business_hours WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
        == 1
    )


def test_the_database_enforces_the_hours_rules_even_for_direct_writes(
    api: Api, world: World, admin: Connection
) -> None:
    set_zone(api, world)
    assert api.put(world.owner_a, url(world), {"days": [day(0)]}).status_code == 200
    bad = (
        "INSERT INTO salonos.branch_business_hours (organization_id, branch_id, weekday, is_open, opens_at, closes_at) "
        "VALUES (:o, :b, {w}, {open}, {a}, {c})"
    )
    org, branch = {"o": world.org_a, "b": world.branch_a1}, None
    del branch
    cases = [
        ("1", "true", "'18:00'", "'09:00'"),  # closes before opens
        ("1", "true", "NULL", "NULL"),  # open without times
        ("1", "false", "'09:00'", "NULL"),  # closed with a time
        ("9", "false", "NULL", "NULL"),  # no such weekday
        ("0", "false", "NULL", "NULL"),  # duplicate (branch, weekday)
    ]
    for weekday, is_open, opens, closes in cases:
        with pytest.raises(DBAPIError):
            admin.execute(text(bad.format(w=weekday, open=is_open, a=opens, c=closes)), org)
        admin.rollback()
    # a branch of another organization cannot be referenced (composite tenant foreign key)
    with pytest.raises(DBAPIError):
        admin.execute(
            text(bad.format(w=2, open="false", a="NULL", c="NULL")),
            {"o": world.org_b, "b": world.branch_a1},
        )
    admin.rollback()

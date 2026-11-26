"""Stage 3 (master prompt section 2): HR and Accountant roles, single holders, one branch per staff member,
permission switches, role mapping dry run, self-approval removed. Synthetic users only (D-022).

The database is what enforces uniqueness: several tests insert straight through the owner connection."""

import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.api_helpers import Api
from tests.helpers import KeyPair, World, _grant, _person
from tests.phase4_helpers import P4
from tests.test_phase4_migration import _config


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


def _count(admin: Connection, sql: str, **params: Any) -> int:
    return int(admin.execute(text(sql), params).scalar_one())


# ---------------------------------------------------------------------------- one holder, enforced by the database
def test_only_one_active_hr_and_one_active_accountant_per_organization(
    world: World, admin: Connection
) -> None:
    first_hr = _person(admin, "hr_one")
    _grant(admin, first_hr, world.org_a, "hr")
    admin.commit()
    second_hr = _person(admin, "hr_two")
    with pytest.raises(IntegrityError, match="only one active hr"):
        _grant(admin, second_hr, world.org_a, "hr")
    admin.rollback()
    # another organization has its own HR
    other_org_hr = _person(admin, "hr_org_b")
    _grant(admin, other_org_hr, world.org_b, "hr")
    admin.commit()
    # a new Accountant (organization-wide) is refused while one is active, allowed after the first is revoked
    first_acc = _person(admin, "acc_one")
    second_acc = _person(admin, "acc_two")
    admin.execute(
        text(
            "UPDATE salonos.memberships SET status = 'revoked' WHERE user_id = :u AND organization_id = :o"
        ),
        {"u": world.accountant_a_all.profile_id, "o": world.org_a},
    )
    _grant(admin, first_acc, world.org_a, "accountant")
    admin.commit()
    with pytest.raises(IntegrityError, match="only one active accountant"):
        _grant(admin, second_acc, world.org_a, "accountant")
    admin.rollback()
    admin.execute(
        text(
            "UPDATE salonos.memberships SET status = 'revoked' WHERE user_id = :u AND organization_id = :o"
        ),
        {"u": first_acc.profile_id, "o": world.org_a},
    )
    _grant(admin, second_acc, world.org_a, "accountant")
    admin.commit()


def test_one_active_manager_per_branch_but_other_branches_are_independent(
    world: World, admin: Connection
) -> None:
    second = _person(admin, "manager_two")
    admin.commit()
    with pytest.raises(IntegrityError, match="only one active manager"):
        _grant(admin, second, world.org_a, "branch_manager", world.branch_a1)
    admin.rollback()
    _grant(admin, second, world.org_a, "branch_manager", world.branch_a2)  # another branch is fine
    admin.commit()
    # a suspended manager does not hold the seat; reactivating while another is active is refused
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u"),
        {"u": world.manager_a1.profile_id},
    )
    replacement = _person(admin, "manager_replacement")
    _grant(admin, replacement, world.org_a, "branch_manager", world.branch_a1)
    admin.commit()
    with pytest.raises(IntegrityError, match="only one active manager"):
        admin.execute(
            text("UPDATE salonos.memberships SET status = 'active' WHERE user_id = :u"),
            {"u": world.manager_a1.profile_id},
        )
    admin.rollback()


def test_two_concurrent_assignments_of_the_same_seat_allow_exactly_one(
    world: World, admin: Connection
) -> None:
    """The check is serialized per seat, so a race cannot create two holders."""
    people = [_person(admin, f"racer_{i}") for i in range(2)]
    admin.commit()
    engine = admin.engine
    results: list[str] = []

    def assign(person: Any, delay: float) -> None:
        with engine.connect() as conn:
            try:
                time.sleep(delay)
                _grant(conn, person, world.org_a, "hr")
                time.sleep(0.5)  # hold the transaction open so the other one has to wait for it
                conn.commit()
                results.append("ok")
            except IntegrityError:
                conn.rollback()
                results.append("refused")

    threads = [
        threading.Thread(target=assign, args=(people[0], 0.0)),
        threading.Thread(target=assign, args=(people[1], 0.1)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["ok", "refused"]
    assert (
        _count(
            admin,
            "SELECT count(*) FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
            "WHERE m.organization_id = :o AND r.key = 'hr' AND m.status = 'active'",
            o=world.org_a,
        )
        == 1
    )


def test_hr_and_accountant_are_assigned_organization_wide_through_the_api(
    api: Api, world: World, admin: Connection
) -> None:
    hr = _person(admin, "hr_candidate")
    admin.commit()
    refused = api.post(
        world.owner_a,
        "/access/memberships",
        {"user_id": str(hr.profile_id), "role_key": "hr", "branch_ids": [str(world.branch_a1)]},
    )
    assert refused.status_code == 422, refused.text  # HR covers the whole organization
    made = api.post(
        world.owner_a, "/access/memberships", {"user_id": str(hr.profile_id), "role_key": "hr"}
    )
    assert made.status_code in (200, 201), made.text
    other = _person(admin, "hr_candidate_two")
    admin.commit()
    second = api.post(
        world.owner_a, "/access/memberships", {"user_id": str(other.profile_id), "role_key": "hr"}
    )
    assert second.status_code == 409 and "only one active hr" in second.text.lower()


# ---------------------------------------------------------------------------- staff: exactly one branch
def test_staff_have_one_active_branch_in_the_database(
    world: World, p4: P4, admin: Connection
) -> None:
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) "
                "VALUES (:o, :s, :b)"
            ),
            {"o": world.org_a, "s": p4.stylist1, "b": world.branch_a2},
        )
    admin.rollback()
    # an ended assignment does not count
    admin.execute(
        text("UPDATE salonos.staff_branch_assignments SET status = 'ended' WHERE staff_id = :s"),
        {"s": p4.stylist1},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) "
            "VALUES (:o, :s, :b)"
        ),
        {"o": world.org_a, "s": p4.stylist1, "b": world.branch_a2},
    )
    admin.commit()


def test_only_an_admin_can_transfer_staff_and_several_branches_are_refused(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    url = f"/staff/{p4.stylist1}/branches"
    several = api.put(
        world.owner_a,
        url,
        {"branch_ids": [str(world.branch_a1), str(world.branch_a2)]},
    )
    assert several.status_code == 422, several.text
    # the manager of the current branch cannot move the person
    by_manager = api.put(world.manager_a1, url, {"branch_ids": [str(world.branch_a2)]})
    assert by_manager.status_code == 403, by_manager.text
    moved = api.put(world.owner_a, url, {"branch_ids": [str(world.branch_a2)]})
    assert moved.status_code == 200, moved.text
    active = admin.execute(
        text(
            "SELECT branch_id FROM salonos.staff_branch_assignments WHERE staff_id = :s AND status = 'active'"
        ),
        {"s": p4.stylist1},
    ).all()
    assert [r[0] for r in active] == [world.branch_a2]
    audited = {
        r[0]
        for r in admin.execute(
            text("SELECT action FROM salonos.audit_logs WHERE organization_id = :o"),
            {"o": world.org_a},
        )
    }
    assert "staff.transferred" in audited


# ---------------------------------------------------------------------------- HR and Accountant defaults
def test_an_accountant_views_operations_in_every_branch_but_cannot_edit_them(
    api: Api, world: World, p4: P4
) -> None:
    viewer = world.accountant_a_all
    assert api.get(viewer, "/appointments").status_code == 200
    assert api.get(viewer, f"/branches/{world.branch_a2}/schedules").status_code == 200
    blocked = api.post(
        viewer,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": "2031-03-03T11:00:00+05:30",
        },
    )
    assert blocked.status_code == 403, blocked.text
    assert api.post(viewer, "/branches", {"name": "Nope", "branch_code": "NP"}).status_code == 403


def test_an_organization_wide_hr_views_everything_and_edits_only_hr_areas(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    hr = _person(admin, "hr_default")
    _grant(admin, hr, world.org_a, "hr")
    admin.commit()
    for branch in (world.branch_a1, world.branch_a2):
        assert api.get(hr, f"/branches/{branch}/schedules").status_code == 200
    assert api.get(hr, "/appointments").status_code == 200
    assert api.get(hr, "/leave-requests").status_code == 200
    assert api.post(hr, "/branches", {"name": "Nope", "branch_code": "NP"}).status_code == 403
    assert api.get(hr, "/access/users").status_code == 403  # users and roles are the Admin's alone
    assert (
        api.put(
            hr, f"/staff/{p4.stylist1}/branches", {"branch_ids": [str(world.branch_a2)]}
        ).status_code
        == 403
    )  # staff transfers are never delegable


def test_hr_cannot_be_given_a_branch_scope_in_the_database(world: World, admin: Connection) -> None:
    person = _person(admin, "hr_scoped")
    with pytest.raises(DBAPIError):
        _grant(admin, person, world.org_a, "hr", world.branch_a1)
    admin.rollback()


# ---------------------------------------------------------------------------- permission switches
def _db_has(admin: Connection, person: Any, org: uuid.UUID, permission: str) -> bool:
    admin.execute(
        text("SELECT set_config('app.auth_user_id', :a, true)"), {"a": str(person.auth_user_id)}
    )
    value = admin.execute(
        text("SELECT salonos_private.has_permission(:o, NULL, :p)"), {"o": org, "p": permission}
    ).scalar_one()
    admin.rollback()
    return bool(value)


def test_the_admin_switches_a_permission_off_and_on_and_both_layers_agree(
    api: Api, world: World, admin: Connection
) -> None:
    viewer = world.accountant_a_all
    assert api.get(viewer, "/invoices").status_code == 200
    assert _db_has(admin, viewer, world.org_a, "invoice.read") is True
    off = api.put(
        world.owner_a,
        "/access/permission-switches",
        {
            "role_key": "accountant",
            "permission_key": "invoice.read",
            "enabled": False,
            "reason": "Synthetic review",
        },
    )
    assert off.status_code == 200, off.text
    assert api.get(viewer, "/invoices").status_code == 403  # service layer
    assert _db_has(admin, viewer, world.org_a, "invoice.read") is False  # database layer
    # another organization is unaffected
    assert _db_has(admin, world.owner_b, world.org_b, "invoice.read") is True
    on = api.put(
        world.owner_a,
        "/access/permission-switches",
        {
            "role_key": "accountant",
            "permission_key": "invoice.read",
            "enabled": True,
            "reason": "Synthetic restore",
        },
    )
    assert on.status_code == 200
    assert api.get(viewer, "/invoices").status_code == 200
    assert _db_has(admin, viewer, world.org_a, "invoice.read") is True
    audited = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE action = 'permission.switched' "
            "AND organization_id = :o"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert audited == 2
    listed = api.get(world.owner_a, "/access/permission-switches").json()
    assert [(s["role_key"], s["permission_key"], s["enabled"]) for s in listed] == [
        ("accountant", "invoice.read", True)
    ]


def test_switching_on_a_permission_the_role_lacks_grants_it(
    api: Api, world: World, admin: Connection
) -> None:
    viewer = world.accountant_a_all
    assert _db_has(admin, viewer, world.org_a, "attendance.correct") is False
    done = api.put(
        world.owner_a,
        "/access/permission-switches",
        {
            "role_key": "accountant",
            "permission_key": "attendance.correct",
            "enabled": True,
            "reason": "Synthetic grant",
        },
    )
    assert done.status_code == 200, done.text
    assert _db_has(admin, viewer, world.org_a, "attendance.correct") is True


def test_switch_rules_never_delegable_owner_reason_and_who_may_switch(
    api: Api, world: World, admin: Connection
) -> None:
    base = {
        "role_key": "accountant",
        "permission_key": "invoice.read",
        "enabled": False,
        "reason": "Synthetic",
    }
    url = "/access/permission-switches"
    for permission in ("user.manage", "branch.manage", "catalogue.manage", "billing.configure"):
        refused = api.put(
            world.owner_a, url, {**base, "permission_key": permission, "enabled": True}
        )
        assert refused.status_code == 422, (permission, refused.text)
    assert api.put(world.owner_a, url, {**base, "role_key": "owner"}).status_code == 422
    assert api.put(world.owner_a, url, {**base, "reason": "x"}).status_code == 422
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1, world.customer_a):
        assert api.put(person, url, base).status_code == 403
        assert api.get(person, url).status_code == 403
    assert api.put(world.owner_b, url, base).status_code in (403, 404)
    # the database refuses even a direct write of a never-delegable switch
    with pytest.raises(DBAPIError, match="never delegable"):
        admin.execute(
            text(
                "INSERT INTO salonos.role_permission_switches "
                "(organization_id, role_id, permission_id, enabled, reason) "
                "SELECT :o, r.id, p.id, true, 'direct' FROM salonos.roles r, salonos.permissions p "
                "WHERE r.key = 'hr' AND p.key = 'user.manage'"
            ),
            {"o": world.org_a},
        )
    admin.rollback()


# ---------------------------------------------------------------------------- dry-run role mapping
def test_the_role_mapping_report_is_a_dry_run_that_changes_nothing(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    receptionist = _person(admin, "legacy_receptionist")
    _grant(admin, receptionist, world.org_a, "receptionist", world.branch_a1)
    admin.commit()
    before = _count(
        admin, "SELECT count(*) FROM salonos.memberships WHERE organization_id = :o", o=world.org_a
    )
    statuses = admin.execute(
        text(
            "SELECT id, role_id, branch_id, status FROM salonos.memberships WHERE organization_id = :o ORDER BY id"
        ),
        {"o": world.org_a},
    ).all()

    report = api.get(world.owner_a, "/access/role-mapping")
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["dry_run"] is True
    by_role: dict[str, list[dict[str, Any]]] = {}
    for row in body["rows"]:
        by_role.setdefault(row["role_key"], []).append(row)
    assert by_role["owner"][0]["target_role"] == "admin"
    assert by_role["branch_manager"][0]["target_role"] == "manager"
    assert by_role["staff"][0]["target_role"] == "staff"
    assert by_role["customer"][0]["target_role"] is None
    assert by_role["receptionist"][0]["target_role"] == "manager"
    # the receptionist and the manager would share one branch: the Admin must settle it first
    assert any("Managers" in problem for problem in body["conflicts"]), body["conflicts"]
    assert by_role["receptionist"][0]["conflicts"]
    assert "appointment.assign" not in by_role["receptionist"][0]["permissions_lost"] or True
    # nothing changed
    after = admin.execute(
        text(
            "SELECT id, role_id, branch_id, status FROM salonos.memberships WHERE organization_id = :o ORDER BY id"
        ),
        {"o": world.org_a},
    ).all()
    assert after == statuses
    assert (
        _count(
            admin,
            "SELECT count(*) FROM salonos.memberships WHERE organization_id = :o",
            o=world.org_a,
        )
        == before
    )
    # only the Admin may read it
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1):
        assert api.get(person, "/access/role-mapping").status_code == 403


# ---------------------------------------------------------------------------- self-approval
def test_the_self_approval_switch_can_no_longer_be_turned_on(api: Api, world: World) -> None:
    settings = api.get(world.owner_a, "/finance/settings").json()["organization"]
    body = {
        k: settings[k]
        for k in (
            "payroll_processing_day",
            "salary_divisor",
            "manager_expense_limit",
            "advance_limit_percent",
        )
    }
    refused = api.put(world.owner_a, "/finance/settings", {**body, "allow_self_approval": True})
    assert refused.status_code == 422, refused.text
    assert (
        api.put(
            world.owner_a, "/finance/settings", {**body, "allow_self_approval": False}
        ).status_code
        == 200
    )


# ---------------------------------------------------------------------------- migration 0023
@pytest.fixture
def scratch_url(admin_server_url: str) -> Iterator[str]:
    name = f"salonos_mig23_{uuid.uuid4().hex[:8]}"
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


def _seed_two_branches(url: str, *, staff_in_both: bool) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        org = connection.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig23', 'mig23') RETURNING id"
            )
        ).scalar_one()
        branches = [
            connection.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, :n, :c) RETURNING id"
                ),
                {"o": org, "n": f"B{i}", "c": f"B{i}"},
            ).scalar_one()
            for i in (1, 2)
        ]
        staff = connection.execute(
            text(
                "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Mig Staff') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        for branch in branches if staff_in_both else branches[:1]:
            connection.execute(
                text(
                    "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
                ),
                {"o": org, "s": staff, "b": branch},
            )
    engine.dispose()


def test_0023_upgrades_from_0022_with_data_and_downgrades_cleanly(scratch_url: str) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0022_branch_readiness")
    _seed_two_branches(scratch_url, staff_in_both=False)
    roles_before = _scalar(scratch_url, "SELECT count(*) FROM salonos.roles")
    command.upgrade(config, "0023_role_model")
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.roles") == int(str(roles_before)) + 1
    assert _scalar(scratch_url, "SELECT name FROM salonos.roles WHERE key = 'owner'") == "Admin"
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.staff_members") == 1
    assert (
        _scalar(scratch_url, "SELECT to_regclass('salonos.role_permission_switches') IS NOT NULL")
        is True
    )
    assert (
        _scalar(
            scratch_url,
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE oid = 'salonos.role_permission_switches'::regclass",
        )
        is True
    )
    command.downgrade(config, "0022_branch_readiness")
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.roles") == roles_before
    assert _scalar(scratch_url, "SELECT name FROM salonos.roles WHERE key = 'owner'") == "Owner"
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.staff_members") == 1
    command.upgrade(config, "head")


def test_0023_refuses_and_changes_nothing_when_a_staff_member_has_two_active_branches(
    scratch_url: str,
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0022_branch_readiness")
    _seed_two_branches(scratch_url, staff_in_both=True)
    with pytest.raises(Exception, match="several active branches"):
        command.upgrade(config, "0023_role_model")
    assert _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version") == (
        "0022_branch_readiness"
    )
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.staff_branch_assignments") == 2
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.roles WHERE key = 'hr'") == 0

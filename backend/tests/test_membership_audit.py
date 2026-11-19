"""Database-level membership audit (Role rework stage S-1, finding F-04).

Every membership change writes immutable `access.*` audit rows from inside the database, with the real actor, the
target, the organization and before/after values. The actor is computed by the database (never supplied by the
caller), a failed change leaves no row, and application callers cannot write `access.*` rows themselves.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import (
    STAFF_ADMIN,
    audit_rows,
    ensure_test_roles,
    grant_sql,
    membership_id,
    new_person,
    person_with,
    run_as,
)
from tests.helpers import World, _grant, _person

ROLE_BY_KEY = "(SELECT id FROM salonos.roles WHERE key = :r)"


@pytest.fixture(autouse=True)
def _roles(admin: Connection) -> None:
    ensure_test_roles(admin)


def actions(admin: Connection, mid: uuid.UUID) -> list[str]:
    """Audit actions recorded for a membership (the operator's seeding grant is in the history too)."""
    return [row[0] for row in audit_rows(admin, mid)]


def changes(admin: Connection, mid: uuid.UUID) -> list[str]:
    """Only the changes made after the membership was created."""
    return sorted(a for a in actions(admin, mid) if a != "access.granted")


def one(admin: Connection, mid: uuid.UUID, action: str) -> Any:
    found = [row for row in audit_rows(admin, mid) if row[0] == action]
    assert len(found) == 1, (action, [r[0] for r in audit_rows(admin, mid)])
    return found[0]


# =========================================================================== every kind of change is recorded
def test_granting_access_records_who_what_and_where(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "s1_audit_grant")
    run_as(
        database,
        world.owner_a,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r="staff",
    )
    mid = membership_id(admin, target, world.org_a)
    action, actor, org, branch, resource_type, resource_id, meta = one(admin, mid, "access.granted")
    assert actor == world.owner_a.profile_id  # the real actor, computed by the database
    assert (org, branch, resource_type, resource_id) == (
        world.org_a,
        world.branch_a1,
        "membership",
        str(mid),
    )
    assert meta["target_user_id"] == str(target.profile_id)
    assert (meta["role_before"], meta["role_after"]) == (None, "staff")
    assert (meta["status_before"], meta["status_after"]) == (None, "active")
    assert meta["via"] == "application"
    assert action == "access.granted"


def test_role_branch_and_status_changes_keep_before_and_after_values(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    run_as(
        database,
        world.owner_a,
        f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m",
        r="staff",
        m=mid,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET branch_id = :b WHERE id = :m",
        b=world.branch_a2,
        m=mid,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=mid,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'active' WHERE id = :m",
        m=mid,
    )
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'revoked' WHERE id = :m",
        m=mid,
    )
    assert changes(admin, mid) == sorted(
        [
            "access.role_changed",
            "access.scope_changed",
            "access.suspended",
            "access.reactivated",
            "access.revoked",
        ]
    )
    role = one(admin, mid, "access.role_changed")[6]
    assert (role["role_before"], role["role_after"]) == ("branch_manager", "staff")
    scope = one(admin, mid, "access.scope_changed")[6]
    assert (scope["branch_before"], scope["branch_after"]) == (
        str(world.branch_a1),
        str(world.branch_a2),
    )
    suspended = one(admin, mid, "access.suspended")[6]
    assert (suspended["status_before"], suspended["status_after"]) == ("active", "suspended")
    revoked = one(admin, mid, "access.revoked")[6]
    assert (revoked["status_before"], revoked["status_after"]) == ("active", "revoked")
    for row in audit_rows(admin, mid):
        if row[0] != "access.granted":
            assert row[1] == world.owner_a.profile_id and row[2] == world.org_a


def test_a_change_of_several_things_at_once_is_recorded_separately(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    run_as(
        database, world.owner_a,
        f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY}, branch_id = :b, status = 'suspended' WHERE id = :m",
        r="staff", b=world.branch_a2, m=mid,
    )  # fmt: skip
    assert changes(admin, mid) == [
        "access.role_changed",
        "access.scope_changed",
        "access.suspended",
    ]


def test_a_delegated_actor_is_recorded_as_the_actor(
    database: Database, admin: Connection, world: World
) -> None:
    helper = person_with(admin, world, "s1_audit_helper", STAFF_ADMIN)
    target = new_person(admin, "s1_audit_helper_target")
    run_as(
        database,
        helper,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r="staff",
    )
    assert (
        one(admin, membership_id(admin, target, world.org_a), "access.granted")[1]
        == helper.profile_id
    )


def test_operator_changes_are_recorded_without_an_actor(admin: Connection, world: World) -> None:
    person = _person(admin, "s1_audit_operator")
    _grant(admin, person, world.org_a, "staff", world.branch_a1)
    admin.commit()
    row = one(admin, membership_id(admin, person, world.org_a), "access.granted")
    assert row[1] is None and row[6]["via"] == "operator"


def test_changes_that_change_nothing_leave_no_row(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    before = len(audit_rows(admin, mid))
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = status WHERE id = :m",
        m=mid,
    )
    assert len(audit_rows(admin, mid)) == before


# =========================================================================== failed changes leave no misleading record
def test_refused_changes_leave_no_audit_row(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.owner_a, world.org_a)
    before = len(audit_rows(admin, mid))
    with pytest.raises(DBAPIError):  # self-edit refused by the guard
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
            m=mid,
        )
    target = new_person(admin, "s1_audit_refused")
    with pytest.raises(DBAPIError):  # scope rule refuses: a manager cannot be organization-wide
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=None,
            u=target.profile_id,
            r="branch_manager",
        )
    with pytest.raises(DBAPIError):  # a staff member cannot write memberships at all
        run_as(
            database,
            world.staff_a1,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=target.profile_id,
            r="staff",
        )
    assert len(audit_rows(admin, mid)) == before
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.audit_logs WHERE action LIKE 'access.%' AND metadata->>'target_user_id' = :u"
            ),
            {"u": str(target.profile_id)},
        ).scalar_one()
        == 0
    )


def test_a_rolled_back_transaction_leaves_no_audit_row(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "s1_audit_rollback")

    class AbortError(Exception):
        pass

    with pytest.raises(AbortError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text(grant_sql()),
            {"o": world.org_a, "b": world.branch_a1, "u": target.profile_id, "r": "staff"},
        )
        raise AbortError
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.audit_logs WHERE metadata->>'target_user_id' = :u"),
            {"u": str(target.profile_id)},
        ).scalar_one()
        == 0
    )


# =========================================================================== immutability and forgery
def test_access_audit_rows_cannot_be_changed_or_deleted(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=mid,
    )
    for statement in (
        "UPDATE salonos.audit_logs SET action = 'x.y' WHERE resource_id = :m",
        "DELETE FROM salonos.audit_logs WHERE resource_id = :m",
    ):
        with pytest.raises(DBAPIError):
            run_as(database, world.owner_a, statement, m=str(mid))
        with pytest.raises(DBAPIError):  # not even the table owner (the operator connection)
            admin.execute(text(statement), {"m": str(mid)})
        admin.rollback()
    with pytest.raises(DBAPIError):
        admin.execute(text("TRUNCATE salonos.audit_logs"))
    admin.rollback()
    assert "access.suspended" in actions(admin, mid)


def test_application_callers_cannot_forge_access_audit_rows(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    forged = (
        "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type, resource_id) "
        "VALUES (:a, :o, 'access.granted', 'membership', :m)"
    )
    # claiming to be somebody else is refused by the existing policy
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.owner_a,
            forged,
            a=world.manager_a1.profile_id,
            o=world.org_a,
            m=str(mid),
        )
    # even as themselves, an application caller cannot write access.* rows: only the database does
    with pytest.raises(DBAPIError, match="written by the database only"):
        run_as(
            database, world.owner_a, forged, a=world.owner_a.profile_id, o=world.org_a, m=str(mid)
        )
    assert audit_rows(admin, mid) == [] or all(
        r[0] != "access.granted" or r[1] is None for r in audit_rows(admin, mid)
    )


def test_other_application_audit_writes_still_work(
    database: Database, admin: Connection, world: World
) -> None:
    run_as(
        database, world.owner_a,
        "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type) "
        "VALUES (:a, :o, 'portal.settings_changed', 'portal_settings')",
        a=world.owner_a.profile_id, o=world.org_a,
    )  # fmt: skip


# =========================================================================== who can read the history
def test_access_history_is_visible_only_to_audit_readers_of_that_scope(
    database: Database, admin: Connection, world: World
) -> None:
    target = person_with(admin, world, "s1_audit_visible", "staff", world.branch_a1)
    mid = membership_id(admin, target, world.org_a)

    def visible(who: Any) -> int:
        with database.transaction(who.auth_user_id) as session:
            return int(
                session.execute(
                    text(
                        "SELECT count(*) FROM salonos.audit_logs WHERE resource_id = :m AND action LIKE 'access.%'"
                    ),
                    {"m": str(mid)},
                ).scalar_one()
            )

    assert visible(world.owner_a) == 1  # the owner sees the whole organization
    assert (
        visible(world.manager_a1) == 0
    )  # D-12: access-control history is Owner-only (a Manager sees operational audit only)
    assert visible(world.staff_a1) == 0 and visible(world.customer_a) == 0
    assert visible(world.owner_b) == 0  # another organization sees nothing

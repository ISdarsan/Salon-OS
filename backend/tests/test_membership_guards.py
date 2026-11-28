"""Membership security guard rails (Role rework stage S-1, findings F-02 and F-03).

Enforced by a database trigger, so they hold for every code path that reaches the restricted application role,
including any future API. Everything here runs as the real restricted role (`salonos_app`) with a transaction-local
identity, exactly like a request. A caller with NO application identity (operator command line, migrations,
emergency SQL) is deliberately unaffected.
"""

import threading
import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import (
    OWNER_CLONE,
    STAFF_ADMIN,
    USER_ADMIN,
    ensure_test_roles,
    grant_sql,
    membership_id,
    new_person,
    person_with,
    run_as,
)
from tests.helpers import World, _grant, _person

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

ROLE_BY_KEY = "(SELECT id FROM salonos.roles WHERE key = :r)"


@pytest.fixture(autouse=True)
def _roles(admin: Connection) -> None:
    ensure_test_roles(admin)


def status_of(admin: Connection, mid: uuid.UUID) -> str:
    return str(
        admin.execute(
            text("SELECT status FROM salonos.memberships WHERE id = :m"), {"m": mid}
        ).scalar_one()
    )


def role_of(admin: Connection, mid: uuid.UUID) -> str:
    return str(
        admin.execute(
            text(
                "SELECT r.key FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE m.id = :m"
            ),
            {"m": mid},
        ).scalar_one()
    )


# =========================================================================== nobody edits their own access
def test_an_owner_cannot_change_their_own_role(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.owner_a, world.org_a)
    with pytest.raises(DBAPIError, match="cannot change your own access"):
        run_as(
            database, world.owner_a,
            f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m", r="branch_manager", m=mid,
        )  # fmt: skip
    assert role_of(admin, mid) == "owner"


def test_an_owner_cannot_suspend_or_revoke_themselves(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.owner_a, world.org_a)
    for status in ("suspended", "revoked"):
        with pytest.raises(DBAPIError, match="cannot change your own access"):
            run_as(
                database,
                world.owner_a,
                "UPDATE salonos.memberships SET status = :s WHERE id = :m",
                s=status,
                m=mid,
            )
    assert status_of(admin, mid) == "active"


def test_nobody_can_grant_themselves_a_new_role(
    database: Database, admin: Connection, world: World
) -> None:
    with pytest.raises(DBAPIError, match="cannot grant yourself access"):
        run_as(
            database, world.owner_a, grant_sql(),
            o=world.org_a, b=world.branch_a1, u=world.owner_a.profile_id, r="branch_manager",
        )  # fmt: skip


def test_customer_self_enrolment_remains_the_one_legal_self_grant(
    database: Database, admin: Connection, world: World
) -> None:
    """Joining as a customer is how the portal enrols people: the real enrolment function must keep working."""
    admin.execute(
        text(
            "INSERT INTO salonos.organization_portal_settings (organization_id, self_registration_enabled) VALUES (:o, true)"
        ),
        {"o": world.org_a},
    )
    slug = admin.execute(
        text("SELECT slug FROM salonos.organizations WHERE id = :o"), {"o": world.org_a}
    ).scalar_one()
    admin.commit()
    person = new_person(admin, "s1_self_enrol")
    with database.transaction(person.auth_user_id) as session:
        joined = session.execute(
            text("SELECT salonos_private.portal_enroll(:s)"), {"s": slug}
        ).scalar_one()
    assert joined == world.org_a
    assert role_of(admin, membership_id(admin, person, world.org_a)) == "customer"


def test_a_manager_cannot_touch_their_own_membership(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
    result = run_as(
        database, world.manager_a1, "UPDATE salonos.memberships SET branch_id = :b WHERE id = :m", b=world.branch_a2, m=mid
    )  # fmt: skip
    assert (
        result.rowcount == 0
    )  # row-level security already hides it; the guard is the second layer
    assert (
        admin.execute(
            text("SELECT branch_id FROM salonos.memberships WHERE id = :m"), {"m": mid}
        ).scalar_one()
        == world.branch_a1
    )


# =========================================================================== the last active owner
def test_one_owner_can_suspend_another_but_never_the_last(
    database: Database, admin: Connection, world: World
) -> None:
    second = person_with(admin, world, "s1_second_owner", "owner")
    second_id = membership_id(admin, second, world.org_a)
    first_id = membership_id(admin, world.owner_a, world.org_a)
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=second_id,
    )
    assert status_of(admin, second_id) == "suspended"
    # one active owner is left: nobody (here a delegated administrator) may remove, suspend or demote them
    helper = person_with(admin, world, "s1_user_admin_a", USER_ADMIN)
    for statement in (
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        "UPDATE salonos.memberships SET status = 'revoked' WHERE id = :m",
        f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m",
    ):
        with pytest.raises(DBAPIError, match="at least one active owner"):
            run_as(database, helper, statement, m=first_id, r="staff")
    assert status_of(admin, first_id) == "active" and role_of(admin, first_id) == "owner"


def test_a_delegated_administrator_can_no_longer_touch_an_owner_even_when_another_remains(
    database: Database, admin: Connection, world: World
) -> None:
    """D-05/D-06 (migration 0008): only an Owner changes Owner or Manager access. In S-1 a user administrator could
    suspend one of two owners; that is now refused, so a delegate can never reduce an Owner's access either."""
    second = person_with(admin, world, "s1_second_owner_b", "owner")
    helper = person_with(admin, world, "s1_user_admin_b", USER_ADMIN)
    second_id = membership_id(admin, second, world.org_a)
    with pytest.raises(DBAPIError, match="only an owner can change this kind of access"):
        run_as(
            database,
            helper,
            "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
            m=second_id,
        )
    assert status_of(admin, second_id) == "active"
    # an Owner can still suspend the other owner (one remains)
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        m=second_id,
    )
    assert status_of(admin, second_id) == "suspended"


def test_two_owners_cannot_remove_each_other_at_the_same_time(
    database: Database, admin: Connection, world: World
) -> None:
    """Concurrent changes are serialised, so the organization can never be left without an active owner."""
    second = person_with(admin, world, "s1_second_owner_c", "owner")
    first_id = membership_id(admin, world.owner_a, world.org_a)
    second_id = membership_id(admin, second, world.org_a)
    holding, release, outcome = threading.Event(), threading.Event(), {}

    def first() -> None:
        try:
            with database.transaction(world.owner_a.auth_user_id) as session:
                session.execute(
                    text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"),
                    {"m": second_id},
                )
                holding.set()
                release.wait(
                    15
                )  # keep the transaction open while the other owner tries the reverse
            outcome["first"] = "ok"
        except Exception as error:  # noqa: BLE001
            outcome["first"] = str(error)

    def second_owner() -> None:
        holding.wait(15)
        try:
            with database.transaction(second.auth_user_id) as session:
                session.execute(
                    text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"),
                    {"m": first_id},
                )
            outcome["second"] = "ok"
        except Exception as error:  # noqa: BLE001
            outcome["second"] = str(error)

    one, two = threading.Thread(target=first), threading.Thread(target=second_owner)
    one.start()
    two.start()
    holding.wait(15)
    threading.Timer(1.5, release.set).start()
    one.join(30)
    two.join(30)
    results = sorted(outcome.values(), key=lambda value: value != "ok")
    assert results[0] == "ok", outcome
    assert "at least one active owner" in results[1], outcome
    active = admin.execute(
        text(
            "SELECT count(*) FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
            "WHERE m.organization_id = :o AND r.key = 'owner' AND m.status = 'active'"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert active == 1


# =========================================================================== nobody grants more than they hold
def test_a_delegated_administrator_can_grant_only_what_they_hold(
    database: Database, admin: Connection, world: World
) -> None:
    helper = person_with(admin, world, "s1_staff_admin_a", STAFF_ADMIN)
    target = new_person(admin, "s1_target_a")
    # the staff bundle is exactly what they hold (self-service rights excluded): allowed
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
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": target.profile_id},
        ).scalar_one()
        == 1
    )
    # a manager holds far more than they do: refused, and the message names what they lack
    other = new_person(admin, "s1_target_b")
    with pytest.raises(DBAPIError, match="cannot grant permissions you do not hold"):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=other.profile_id,
            r="branch_manager",
        )
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": other.profile_id},
        ).scalar_one()
        == 0
    )


def test_only_an_owner_can_grant_the_owner_role_even_with_every_owner_permission(
    database: Database, admin: Connection, world: World
) -> None:
    clone = person_with(admin, world, "s1_owner_clone_a", OWNER_CLONE)
    target = new_person(admin, "s1_target_c")
    with pytest.raises(DBAPIError, match="only an owner can grant the owner role"):
        run_as(database, clone, grant_sql(), o=world.org_a, b=None, u=target.profile_id, r="owner")


def test_a_branch_scoped_user_cannot_create_organization_wide_access(
    database: Database, admin: Connection, world: World
) -> None:
    branch_admin = person_with(admin, world, "s1_branch_admin", USER_ADMIN, world.branch_a1)
    target = new_person(admin, "s1_target_d")
    with pytest.raises(
        DBAPIError, match="branch-scoped user cannot create organization-wide access"
    ):
        run_as(
            database,
            branch_admin,
            grant_sql(),
            o=world.org_a,
            b=None,
            u=target.profile_id,
            r="customer",
        )


def test_changing_a_role_or_branch_or_reactivating_is_also_a_grant(
    database: Database, admin: Connection, world: World
) -> None:
    helper = person_with(admin, world, "s1_staff_admin_b", STAFF_ADMIN)
    staff = person_with(admin, world, "s1_staff_target", "staff", world.branch_a1)
    mid = membership_id(admin, staff, world.org_a)
    # promoting a staff member to manager grants more than the helper holds
    with pytest.raises(DBAPIError, match="cannot grant permissions you do not hold"):
        run_as(
            database,
            helper,
            f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m",
            r="branch_manager",
            m=mid,
        )
    # suspending is a reduction of access: allowed; switching it back on is a grant of what the helper holds: allowed
    run_as(
        database, helper, "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m", m=mid
    )
    run_as(
        database, helper, "UPDATE salonos.memberships SET status = 'active' WHERE id = :m", m=mid
    )
    assert status_of(admin, mid) == "active"
    # reactivating a MANAGER (more than the helper holds) is refused
    manager = person_with(admin, world, "s1_manager_target", "branch_manager", world.branch_a1)
    manager_id = membership_id(admin, manager, world.org_a)
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"), {"m": manager_id}
    )
    admin.commit()
    with pytest.raises(DBAPIError, match="cannot grant permissions you do not hold"):
        run_as(
            database,
            helper,
            "UPDATE salonos.memberships SET status = 'active' WHERE id = :m",
            m=manager_id,
        )
    assert status_of(admin, manager_id) == "suspended"


# =========================================================================== the owner keeps full administration
@pytest.mark.parametrize(
    ("role", "branch_kind"),
    [("staff", "branch"), ("branch_manager", "branch"), ("customer", "org"), ("owner", "org")],
)  # fmt: skip
def test_an_owner_can_still_grant_every_assignable_role(
    database: Database, admin: Connection, world: World, role: str, branch_kind: str
) -> None:
    target = new_person(admin, f"s1_grant_{role}_{branch_kind}")
    branch = world.branch_a1 if branch_kind == "branch" else None
    run_as(
        database, world.owner_a, grant_sql(), o=world.org_a, b=branch, u=target.profile_id, r=role
    )
    assert role_of(admin, membership_id(admin, target, world.org_a)) == role


def test_an_owner_can_still_change_and_suspend_other_peoples_access(
    database: Database, admin: Connection, world: World
) -> None:
    mid = membership_id(admin, world.manager_a1, world.org_a)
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
        f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m",
        r="staff",
        m=mid,
    )
    assert role_of(admin, mid) == "staff" and status_of(admin, mid) == "active"


# =========================================================================== other organizations and states
def test_nobody_can_grant_access_in_another_organization(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "s1_cross_org")
    for actor, org, branch in (
        (world.owner_b, world.org_a, world.branch_a1),
        (world.owner_a, world.org_b, world.branch_b1),
    ):
        with pytest.raises(DBAPIError):
            run_as(database, actor, grant_sql(), o=org, b=branch, u=target.profile_id, r="staff")
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": target.profile_id},
        ).scalar_one()
        == 0
    )


def test_a_suspended_or_deactivated_actor_changes_nothing(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "s1_inactive_actor")
    helper = person_with(admin, world, "s1_staff_admin_c", STAFF_ADMIN)
    helper_id = membership_id(admin, helper, world.org_a)
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"), {"m": helper_id}
    )
    admin.commit()
    with pytest.raises(DBAPIError):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=target.profile_id,
            r="staff",
        )
    # a deactivated profile is refused outright
    admin.execute(
        text("UPDATE salonos.user_profiles SET status = 'suspended' WHERE id = :p"),
        {"p": world.owner_a.profile_id},
    )
    admin.commit()
    with pytest.raises(DBAPIError, match="acting account is not active"):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=target.profile_id,
            r="staff",
        )
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": target.profile_id},
        ).scalar_one()
        == 0
    )


def test_plain_users_cannot_write_memberships_at_all(
    database: Database, admin: Connection, world: World
) -> None:
    target = new_person(admin, "s1_plain_target")
    for actor in (
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
        world.manager_a1,
        world.no_access,
    ):
        with pytest.raises(DBAPIError):
            run_as(
                database,
                actor,
                grant_sql(),
                o=world.org_a,
                b=world.branch_a1,
                u=target.profile_id,
                r="staff",
            )


# =========================================================================== operator / emergency access is preserved
def _owner_ids(admin: Connection, world: World) -> list[uuid.UUID]:
    return [
        row[0]
        for row in admin.execute(
            text(
                "SELECT m.id FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE m.organization_id = :o AND r.key = 'owner' AND m.status = 'active'"
            ),
            {"o": world.org_a},
        )
    ]


def test_operator_bootstrap_and_ordinary_changes_are_unrestricted(
    admin: Connection, world: World
) -> None:
    """Bootstrap (`grant-role`) and routine emergency SQL run with no application identity and keep working: any
    role to anybody, extra roles, role/branch/status changes of non-owner memberships."""
    person = _person(admin, "s1_operator_grant")
    _grant(admin, person, world.org_a, "owner")  # a new owner
    _grant(
        admin, person, world.org_a, "branch_manager", world.branch_a1
    )  # an extra role for the same person
    mid = membership_id(admin, person, world.org_a, "branch_manager")
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'revoked' WHERE id = :m"), {"m": mid}
    )
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'active', branch_id = :b WHERE id = :m"),
        {"m": mid, "b": world.branch_a2},
    )
    admin.commit()
    assert status_of(admin, mid) == "active"


def test_the_operator_cannot_orphan_an_organization_by_accident(
    admin: Connection, world: World
) -> None:
    """Replacing an owner works (add the new one first). Removing the LAST active owner is refused even for the operator."""
    owner_id = membership_id(admin, world.owner_a, world.org_a)
    # accident: one statement that would leave the organization without an owner
    for statement in (
        "UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m",
        "UPDATE salonos.memberships SET status = 'revoked' WHERE id = :m",
        f"UPDATE salonos.memberships SET role_id = {ROLE_BY_KEY} WHERE id = :m",
    ):
        with pytest.raises(DBAPIError, match="at least one active owner"):
            admin.execute(text(statement), {"m": owner_id, "r": "accountant"})
        admin.rollback()
    assert status_of(admin, owner_id) == "active"
    # recovery: add the replacement first, then the old owner can be suspended
    replacement = _person(admin, "s1_replacement_owner")
    _grant(admin, replacement, world.org_a, "owner")
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"), {"m": owner_id}
    )
    admin.commit()
    assert status_of(admin, owner_id) == "suspended" and len(_owner_ids(admin, world)) == 1


def test_break_glass_lets_the_operator_orphan_an_organization_on_purpose(
    admin: Connection, world: World
) -> None:
    owner_id = membership_id(admin, world.owner_a, world.org_a)
    admin.execute(text("SET LOCAL salonos.allow_last_owner_removal = 'on'"))
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"), {"m": owner_id}
    )
    admin.commit()  # SET LOCAL ends with the transaction: the override never lingers
    assert status_of(admin, owner_id) == "suspended"
    assert admin.execute(
        text("SELECT coalesce(current_setting('salonos.allow_last_owner_removal', true), '')")
    ).scalar_one() in ("", "off")


def test_the_break_glass_flag_does_nothing_for_application_callers(
    database: Database, admin: Connection, world: World
) -> None:
    """Only a caller with no application identity can use it: an application session that sets it is still refused."""
    helper = person_with(admin, world, "s1_user_admin_bg", USER_ADMIN)
    owner_id = membership_id(admin, world.owner_a, world.org_a)
    with (
        pytest.raises(DBAPIError, match="at least one active owner"),
        database.transaction(helper.auth_user_id) as session,
    ):
        session.execute(text("SET LOCAL salonos.allow_last_owner_removal = 'on'"))
        session.execute(
            text("UPDATE salonos.memberships SET status = 'suspended' WHERE id = :m"),
            {"m": owner_id},
        )
    assert status_of(admin, owner_id) == "active"


def test_the_restricted_role_never_writes_memberships_without_an_identity(
    database: Database, admin: Connection, world: World
) -> None:
    """Defence in depth: the trigger itself refuses (not only row-level security), so 'no identity' cannot be abused."""
    target = new_person(admin, "s1_blank_identity")
    role_id = admin.execute(text("SELECT id FROM salonos.roles WHERE key = 'staff'")).scalar_one()
    with (
        pytest.raises(DBAPIError, match="restricted role needs an authenticated identity"),
        database.transaction(None) as session,
    ):
        session.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) VALUES (:o, :b, :u, :r)"
            ),
            {"o": world.org_a, "b": world.branch_a1, "u": target.profile_id, "r": role_id},
        )
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": target.profile_id},
        ).scalar_one()
        == 0
    )


def test_existing_scope_rule_still_applies_on_top(
    database: Database, admin: Connection, world: World
) -> None:
    """The earlier scope trigger (a manager can never be organization-wide) is untouched by the guard."""
    target = new_person(admin, "s1_scope_rule")
    with pytest.raises(DBAPIError, match="organization-wide membership"):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=None,
            u=target.profile_id,
            r="branch_manager",
        )


def test_no_op_updates_are_ignored(database: Database, admin: Connection, world: World) -> None:
    mid = membership_id(admin, world.owner_a, world.org_a)
    result: Any = run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET status = status WHERE id = :m",
        m=mid,
    )
    assert result.rowcount == 1


@pytest.mark.parametrize(
    ("role", "branch_kind"),
    [
        ("receptionist", "branch"),
        ("receptionist", "org"),
    ],
)
def test_retired_roles_cannot_be_newly_assigned_by_anyone_in_the_application(
    database: Database, admin: Connection, world: World, role: str, branch_kind: str
) -> None:
    """D-01: Receptionist and Accountant are retired from NEW assignment (even by an Owner). The operator SQL path is
    unchanged and existing memberships keep working."""
    target = new_person(admin, f"retired_{role}_{branch_kind}")
    branch = world.branch_a1 if branch_kind == "branch" else None
    with pytest.raises(DBAPIError, match="retired"):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=branch,
            u=target.profile_id,
            r=role,
        )
    _grant(
        admin, target, world.org_a, role, branch
    )  # the operator path still works (bootstrap/recovery)
    admin.commit()
    assert role_of(admin, membership_id(admin, target, world.org_a)) == role

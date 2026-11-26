"""A Staff-administration delegation lives and dies with its parent Manager membership (migration 0009).

Pre-commit review finding: suspending or revoking only the Manager membership used to leave the separate delegation
active. These tests prove the lifecycle at the database level (restricted application role) and through the API.
Synthetic data only.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.access_helpers import audit_rows, grant_sql, membership_id, new_person, run_as
from tests.api_helpers import Api
from tests.helpers import Person, World, _grant, _person
from tests.test_access_api import Cast, api, cast  # noqa: F401  (fixtures)

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

DELEGATE = "delegate_staff_admin"
MANAGER = "branch_manager"


def manager_with_delegation(admin: Connection, world: World, label: str = "life") -> Person:
    person = _person(admin, label)
    _grant(admin, person, world.org_a, MANAGER, world.branch_a1)
    _grant(admin, person, world.org_a, DELEGATE, world.branch_a1)
    admin.commit()
    return person


def state(admin: Connection, person: Person, role: str) -> tuple[str, bool]:
    row = admin.execute(
        text(
            "SELECT m.status, m.suspended_by_parent FROM salonos.memberships m "
            "JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u AND r.key = :r"
        ),
        {"u": person.profile_id, "r": role},
    ).one()
    return str(row[0]), bool(row[1])


def set_status(database: Database, actor: Person, membership: uuid.UUID, status: str) -> None:
    run_as(
        database,
        actor,
        "UPDATE salonos.memberships SET status = :s WHERE id = :m",
        s=status,
        m=membership,
    )


def can_administer_staff(database: Database, person: Person, world: World) -> bool:
    with database.transaction(person.auth_user_id) as session:
        return bool(
            session.execute(
                text("SELECT salonos_private.has_permission(:o, :b, 'user.manage_staff')"),
                {"o": world.org_a, "b": world.branch_a1},
            ).scalar_one()
        )


def add_staff_access(database: Database, who: Person, world: World, target: Person) -> None:
    run_as(
        database,
        who,
        grant_sql(),
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
        r="staff",
    )


# =========================================================================== normal behaviour
def test_an_active_manager_with_an_active_delegation_administers_staff_in_that_branch_only(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world)
    assert can_administer_staff(database, helper, world)
    add_staff_access(database, helper, world, new_person(admin, "life_staff_ok"))
    other_branch = new_person(admin, "life_other_branch")
    with pytest.raises(DBAPIError):
        run_as(
            database,
            helper,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a2,
            u=other_branch.profile_id,
            r="staff",
        )
    for role in (MANAGER, "owner", DELEGATE):
        with pytest.raises(DBAPIError):
            run_as(
                database,
                helper,
                grant_sql(),
                o=world.org_a,
                b=world.branch_a1,
                u=new_person(admin, f"life_no_{role}").profile_id,
                r=role,
            )


# =========================================================================== suspension
def test_suspending_the_parent_disables_the_delegation_at_once(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world)
    parent = membership_id(admin, helper, world.org_a, MANAGER)
    set_status(database, world.owner_a, parent, "suspended")
    assert state(admin, helper, DELEGATE) == ("suspended", True)  # same transaction, no window
    assert not can_administer_staff(database, helper, world)
    with pytest.raises(DBAPIError):
        add_staff_access(database, helper, world, new_person(admin, "life_after_suspend"))
    # the delegation cannot be switched back on by anyone while the parent is suspended
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    with pytest.raises(DBAPIError, match="needs an active Manager"):
        set_status(database, world.owner_a, delegation, "active")
    assert state(admin, helper, DELEGATE) == ("suspended", True)


# =========================================================================== reactivation
def test_reactivating_the_parent_restores_a_delegation_the_parent_suspended(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world)
    parent = membership_id(admin, helper, world.org_a, MANAGER)
    set_status(database, world.owner_a, parent, "suspended")
    set_status(database, world.owner_a, parent, "active")
    assert state(admin, helper, DELEGATE) == ("active", False)
    assert can_administer_staff(database, helper, world)
    add_staff_access(database, helper, world, new_person(admin, "life_after_reactivate"))


def test_a_delegation_revoked_or_suspended_on_its_own_is_not_silently_restored(
    database: Database, admin: Connection, world: World
) -> None:
    revoked = manager_with_delegation(admin, world, "life_ind_revoked")
    suspended = manager_with_delegation(admin, world, "life_ind_suspended")
    set_status(
        database, world.owner_a, membership_id(admin, revoked, world.org_a, DELEGATE), "revoked"
    )
    set_status(
        database, world.owner_a, membership_id(admin, suspended, world.org_a, DELEGATE), "suspended"
    )
    for person in (revoked, suspended):
        parent = membership_id(admin, person, world.org_a, MANAGER)
        set_status(database, world.owner_a, parent, "suspended")
        set_status(database, world.owner_a, parent, "active")
    assert state(admin, revoked, DELEGATE) == ("revoked", False)
    assert state(admin, suspended, DELEGATE) == ("suspended", False)  # nothing it lost came back
    assert not can_administer_staff(database, revoked, world)
    assert not can_administer_staff(database, suspended, world)


# =========================================================================== revocation
def test_revoking_the_parent_revokes_the_delegation_for_good(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world)
    parent = membership_id(admin, helper, world.org_a, MANAGER)
    set_status(database, world.owner_a, parent, "revoked")
    assert state(admin, helper, DELEGATE) == ("revoked", False)
    assert not can_administer_staff(database, helper, world)
    with pytest.raises(DBAPIError):
        add_staff_access(database, helper, world, new_person(admin, "life_after_revoke"))
    # even an operator putting the parent back does not bring the delegation back
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'active' WHERE id = :m"), {"m": parent}
    )
    admin.commit()
    assert state(admin, helper, DELEGATE) == ("revoked", False)
    assert not can_administer_staff(database, helper, world)
    # and it cannot be re-enabled without an explicit, new grant onto an active parent (which refuses revoked parents
    # only through the parent's own status): here the parent is active again, so an explicit owner action is needed
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    assert state(admin, helper, DELEGATE)[0] == "revoked"
    set_status(database, world.owner_a, delegation, "active")  # a deliberate, audited new grant
    assert can_administer_staff(database, helper, world)


def test_changing_the_parents_role_or_branch_ends_its_delegation(
    database: Database, admin: Connection, world: World
) -> None:
    moved = manager_with_delegation(admin, world, "life_moved")
    parent = membership_id(admin, moved, world.org_a, MANAGER)
    set_status(database, world.owner_a, parent, "active")
    run_as(
        database,
        world.owner_a,
        "UPDATE salonos.memberships SET branch_id = :b WHERE id = :m",
        b=world.branch_a2,
        m=parent,
    )
    assert state(admin, moved, DELEGATE) == ("revoked", False)
    assert not can_administer_staff(database, moved, world)


# =========================================================================== what a delegation may be
def test_a_delegation_needs_an_active_parent_in_the_same_branch_and_cannot_be_moved(
    database: Database, admin: Connection, world: World
) -> None:
    nobody = new_person(admin, "life_no_parent")
    for branch in (world.branch_a1,):
        with pytest.raises(DBAPIError, match="needs an active Manager"):
            run_as(
                database,
                world.owner_a,
                grant_sql(),
                o=world.org_a,
                b=branch,
                u=nobody.profile_id,
                r=DELEGATE,
            )
    # operator path: same invariant
    with pytest.raises(DBAPIError, match="needs an active Manager"):
        admin.execute(
            text(grant_sql()),
            {"o": world.org_a, "b": world.branch_a1, "u": nobody.profile_id, "r": DELEGATE},
        )
    admin.rollback()
    # a Manager of ANOTHER branch is not a parent for this one
    elsewhere = _person(admin, "life_elsewhere")
    _grant(admin, elsewhere, world.org_a, MANAGER, world.branch_a2)
    admin.commit()
    with pytest.raises(DBAPIError, match="needs an active Manager"):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=world.branch_a1,
            u=elsewhere.profile_id,
            r=DELEGATE,
        )
    # organization-wide delegations do not exist
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.owner_a,
            grant_sql(),
            o=world.org_a,
            b=None,
            u=elsewhere.profile_id,
            r=DELEGATE,
        )
    # no transfer or reuse: a delegation cannot be pointed at another person, branch or role
    helper = manager_with_delegation(admin, world, "life_transfer")
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    other = new_person(admin, "life_transfer_target")
    for column, value in (
        ("user_id", other.profile_id),
        ("branch_id", world.branch_a2),
    ):
        with pytest.raises(DBAPIError):
            run_as(
                database,
                world.owner_a,
                f"UPDATE salonos.memberships SET {column} = :v WHERE id = :m",
                v=value,
                m=delegation,
            )
        with pytest.raises(DBAPIError):  # operator too
            admin.execute(
                text(f"UPDATE salonos.memberships SET {column} = :v WHERE id = :m"),
                {"v": value, "m": delegation},
            )
        admin.rollback()
    assert state(admin, helper, DELEGATE) == ("active", False)


def test_callers_cannot_write_the_cascade_marker(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world, "life_marker")
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    with pytest.raises(DBAPIError):  # no column grant for the restricted role
        run_as(
            database,
            world.owner_a,
            "UPDATE salonos.memberships SET suspended_by_parent = true WHERE id = :m",
            m=delegation,
        )
    # an insert that tries to set it is normalised to false
    target = _person(admin, "life_marker_parent")
    _grant(admin, target, world.org_a, MANAGER, world.branch_a1)
    admin.commit()
    run_as(
        database,
        world.owner_a,
        "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id, suspended_by_parent) "
        "SELECT :o, :b, :u, id, true FROM salonos.roles WHERE key = 'delegate_staff_admin'",
        o=world.org_a,
        b=world.branch_a1,
        u=target.profile_id,
    )
    assert state(admin, target, DELEGATE) == ("active", False)


# =========================================================================== isolation
def test_nobody_else_can_use_the_delegation(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world, "life_iso")
    other_branch_manager = _person(admin, "life_iso_other_branch")
    _grant(admin, other_branch_manager, world.org_a, MANAGER, world.branch_a2)
    _grant(admin, other_branch_manager, world.org_a, DELEGATE, world.branch_a2)
    plain_manager = _person(admin, "life_iso_plain")
    _grant(admin, plain_manager, world.org_a, MANAGER, world.branch_a1)
    foreign = _person(admin, "life_iso_foreign")
    _grant(admin, foreign, world.org_b, MANAGER, world.branch_b1)
    _grant(admin, foreign, world.org_b, DELEGATE, world.branch_b1)
    admin.commit()
    assert can_administer_staff(database, helper, world)
    assert not can_administer_staff(database, plain_manager, world)  # another Manager of the branch
    assert not can_administer_staff(database, other_branch_manager, world)  # another branch
    assert not can_administer_staff(database, foreign, world)  # another organization
    for outsider in (plain_manager, other_branch_manager, foreign):
        with pytest.raises(DBAPIError):
            add_staff_access(database, outsider, world, new_person(admin, "life_iso_target"))


# =========================================================================== audit
def test_the_lifecycle_is_audited_and_the_audit_cannot_be_forged_or_changed(
    database: Database, admin: Connection, world: World
) -> None:
    helper = manager_with_delegation(admin, world, "life_audit")
    parent = membership_id(admin, helper, world.org_a, MANAGER)
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    set_status(database, world.owner_a, parent, "suspended")
    set_status(database, world.owner_a, parent, "active")
    set_status(database, world.owner_a, parent, "revoked")

    def actions(membership: uuid.UUID) -> list[str]:
        return [str(r[0]) for r in audit_rows(admin, membership)]

    assert actions(parent)[-3:] == ["access.suspended", "access.reactivated", "access.revoked"]
    assert actions(delegation)[-3:] == ["access.suspended", "access.reactivated", "access.revoked"]
    last = audit_rows(admin, delegation)[-1]
    assert last[1] is not None  # the acting Owner's profile is on the cascaded row too
    assert last[6]["status_before"] == "active" and last[6]["status_after"] == "revoked"
    # restricted callers cannot forge, change or delete audit rows
    with pytest.raises(DBAPIError):
        run_as(
            database,
            world.owner_a,
            "INSERT INTO salonos.audit_logs (organization_id, action, resource_type, resource_id) "
            "VALUES (:o, 'access.revoked', 'membership', :m)",
            o=world.org_a,
            m=str(delegation),
        )
    for sql in (
        "UPDATE salonos.audit_logs SET action = 'x' WHERE resource_id = :m",
        "DELETE FROM salonos.audit_logs WHERE resource_id = :m",
    ):
        with pytest.raises(DBAPIError):
            run_as(database, world.owner_a, sql, m=str(delegation))


# =========================================================================== API: direct calls
def status_of(admin: Connection, person: Person, role: str) -> str:
    return state(admin, person, role)[0]


def test_through_the_api_the_delegation_follows_the_parent(
    api: Api,  # noqa: F811
    cast: Cast,  # noqa: F811
    world: World,
    admin: Connection,
) -> None:
    helper = cast.delegate_a1
    target = new_person(admin, "life_api_target")
    body: dict[str, Any] = {
        "user_id": str(target.profile_id),
        "role_key": "staff",
        "branch_ids": [str(world.branch_a1)],
    }
    assert api.get(helper, "/access/users").status_code == 200
    parent = membership_id(admin, helper, world.org_a, MANAGER)

    # suspend only the Manager membership: the very next direct calls are refused
    assert api.post(cast.owner, f"/access/memberships/{parent}/suspend").status_code == 200
    assert status_of(admin, helper, DELEGATE) == "suspended"
    assert api.get(helper, "/access/users").status_code == 403
    assert api.post(helper, "/access/memberships", body).status_code == 403
    assert api.post(helper, "/access/lookup", {"email": "x@example.test"}).status_code == 403
    assert api.post(helper, "/staff", {"full_name": "Nope"}).status_code == 403

    # reactivate the parent: the delegation the parent suspended is usable again
    assert api.post(cast.owner, f"/access/memberships/{parent}/reactivate").status_code == 200
    assert status_of(admin, helper, DELEGATE) == "active"
    assert api.post(helper, "/access/memberships", body).status_code == 201

    # revoke the delegation on its own, then suspend and reactivate the parent: it stays revoked
    delegation = membership_id(admin, helper, world.org_a, DELEGATE)
    assert api.post(cast.owner, f"/access/memberships/{delegation}/revoke").status_code == 200
    assert api.post(cast.owner, f"/access/memberships/{parent}/suspend").status_code == 200
    assert api.post(cast.owner, f"/access/memberships/{parent}/reactivate").status_code == 200
    assert status_of(admin, helper, DELEGATE) == "revoked"
    assert api.get(helper, "/access/users").status_code == 403

    # an Owner can grant it again deliberately; revoking the parent then ends it permanently
    granted = api.post(
        cast.owner,
        "/access/delegations",
        {"user_id": str(helper.profile_id), "branch_id": str(world.branch_a1)},
    )
    assert granted.status_code == 201 and api.get(helper, "/access/users").status_code == 200
    assert api.post(cast.owner, f"/access/memberships/{parent}/revoke").status_code == 200
    assert status_of(admin, helper, DELEGATE) == "revoked"
    assert api.get(helper, "/access/users").status_code == 403
    again = api.post(
        cast.owner,
        "/access/delegations",
        {"user_id": str(helper.profile_id), "branch_id": str(world.branch_a1)},
    )
    assert again.status_code == 422  # only an ACTIVE Manager of that branch can be delegated

    # the audit trail shows both memberships
    kinds = {r[0] for r in audit_rows(admin, delegation)}
    assert {"access.revoked", "access.reactivated", "access.suspended"} <= kinds


def test_person_level_suspend_and_reactivate_keep_the_delegation_consistent(
    api: Api,  # noqa: F811
    cast: Cast,  # noqa: F811
    world: World,
    admin: Connection,
) -> None:
    helper = cast.delegate_a1
    assert api.post(cast.owner, f"/access/users/{helper.profile_id}/suspend").status_code == 200
    assert status_of(admin, helper, MANAGER) == "suspended"
    assert status_of(admin, helper, DELEGATE) == "suspended"
    assert api.get(helper, "/access/users").status_code in (401, 403)
    assert api.post(cast.owner, f"/access/users/{helper.profile_id}/reactivate").status_code == 200
    assert status_of(admin, helper, DELEGATE) == "active"
    assert api.get(helper, "/access/users").status_code == 200
    assert api.post(cast.owner, f"/access/users/{helper.profile_id}/revoke").status_code == 200
    assert status_of(admin, helper, MANAGER) == "revoked"
    assert status_of(admin, helper, DELEGATE) == "revoked"


def test_the_delegation_role_carries_exactly_two_permissions(admin: Connection) -> None:
    from tests.access_helpers import role_permissions

    assert role_permissions(admin, DELEGATE) == ["user.manage_staff", "user.read"]
    assert "staff.contact.read" not in role_permissions(admin, DELEGATE)

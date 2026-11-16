"""Role/permission model: SQL and Python must agree, and new roles must need no code change."""

import itertools
import uuid

from sqlalchemy import Connection, text

from app.core.context import AuthContext
from app.core.permissions import Grant, Perm, RoleKey
from app.db.session import Database
from app.repositories.memberships import MembershipRepository
from tests.helpers import Person, World, _grant, _person

ALL_PERMISSIONS = [
    Perm.ORGANIZATION_READ,
    Perm.ORGANIZATION_MANAGE,
    Perm.BRANCH_READ,
    Perm.BRANCH_MANAGE,
    Perm.USER_READ,
    Perm.USER_MANAGE,
    Perm.AUDIT_READ,
    Perm.CATALOGUE_READ,
    Perm.CATALOGUE_MANAGE,
    Perm.STAFF_READ,
    Perm.STAFF_MANAGE,
    Perm.PRODUCT_READ,
    Perm.PRODUCT_MANAGE,
    Perm.MAPPING_READ,
    Perm.MAPPING_MANAGE,
]


def load_context(database: Database, person: Person) -> AuthContext:
    with database.transaction(person.auth_user_id) as session:
        grants = MembershipRepository(session).list_grants(person.profile_id)
    return AuthContext(
        profile_id=person.profile_id,
        auth_user_id=person.auth_user_id,
        email=person.email,
        full_name=None,
        grants=tuple(grants),
    )


def sql_has_permission(
    database: Database, person: Person, org: uuid.UUID, branch: uuid.UUID | None, permission: str
) -> bool:
    with database.transaction(person.auth_user_id) as session:
        return bool(
            session.execute(
                text("SELECT salonos_private.has_permission(:o, :b, :p)"),
                {"o": org, "b": branch, "p": permission},
            ).scalar_one()
        )


def test_permission_and_role_constants_exist_in_database(admin: Connection) -> None:
    permission_keys = {row[0] for row in admin.execute(text("SELECT key FROM salonos.permissions"))}
    role_keys = {row[0] for row in admin.execute(text("SELECT key FROM salonos.roles"))}
    assert set(ALL_PERMISSIONS) <= permission_keys
    assert {
        RoleKey.OWNER,
        RoleKey.BRANCH_MANAGER,
        RoleKey.ACCOUNTANT,
        RoleKey.STAFF,
        RoleKey.CUSTOMER,
    } <= role_keys


def test_python_and_sql_permission_checks_agree_for_every_combination(
    database: Database, world: World
) -> None:
    people = [
        world.owner_a,
        world.manager_a1,
        world.accountant_a_all,
        world.accountant_a_a2,
        world.staff_a1,
        world.customer_a,
        world.owner_b,
        world.no_access,
    ]
    orgs = [world.org_a, world.org_b]
    branches: list[uuid.UUID | None] = [None, world.branch_a1, world.branch_a2, world.branch_b1]
    checked = 0
    for person, org, branch, permission in itertools.product(
        people, orgs, branches, ALL_PERMISSIONS
    ):
        # A branch only makes sense with its own organization.
        if branch in (world.branch_a1, world.branch_a2) and org != world.org_a:
            continue
        if branch == world.branch_b1 and org != world.org_b:
            continue
        ctx = load_context(database, person)
        assert ctx.has_permission(permission, org, branch) == sql_has_permission(
            database, person, org, branch, permission
        ), (person.email, org, branch, permission)
        checked += 1
    assert checked == 600  # 8 people x valid (org, branch) pairs x 15 permissions


def test_role_expectations(database: Database, world: World) -> None:
    owner = load_context(database, world.owner_a)
    assert all(owner.has_permission(p, world.org_a) for p in ALL_PERMISSIONS)
    assert not any(owner.has_permission(p, world.org_b) for p in ALL_PERMISSIONS)

    manager = load_context(database, world.manager_a1)
    assert manager.has_permission(Perm.BRANCH_READ, world.org_a, world.branch_a1)
    assert not manager.has_permission(Perm.BRANCH_READ, world.org_a, world.branch_a2)
    # A branch-scoped grant never satisfies an organization-level check.
    assert not manager.has_permission(Perm.BRANCH_READ, world.org_a, None)
    assert not manager.has_permission(Perm.BRANCH_MANAGE, world.org_a, world.branch_a1)

    staff = load_context(database, world.staff_a1)
    assert not staff.has_permission(Perm.AUDIT_READ, world.org_a, world.branch_a1)
    assert not staff.has_permission(Perm.USER_MANAGE, world.org_a)

    nobody = load_context(database, world.no_access)
    assert nobody.grants == ()
    assert not nobody.has_permission(Perm.ORGANIZATION_READ, world.org_a)


def test_new_role_is_pure_data_no_code_change(
    database: Database, admin: Connection, world: World
) -> None:
    """A future Receptionist role is just rows: define it, grant it, and the same checks apply."""
    admin.execute(
        text(
            "INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) "
            "VALUES ('receptionist', 'Receptionist', false, true)"
        )
    )
    admin.execute(
        text(
            "INSERT INTO salonos.role_permissions (role_id, permission_id) "
            "SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p "
            "WHERE r.key = 'receptionist' AND p.key IN ('organization.read', 'branch.read', 'user.read')"
        )
    )
    receptionist = _person(admin, "receptionist_a1")
    _grant(admin, receptionist, world.org_a, "receptionist", world.branch_a1)
    admin.commit()

    ctx = load_context(database, receptionist)
    assert [g.role_key for g in ctx.grants] == ["receptionist"]
    assert ctx.has_permission(Perm.BRANCH_READ, world.org_a, world.branch_a1)
    assert not ctx.has_permission(Perm.BRANCH_READ, world.org_a, world.branch_a2)
    assert not ctx.has_permission(Perm.AUDIT_READ, world.org_a, world.branch_a1)
    assert sql_has_permission(database, receptionist, world.org_a, world.branch_a1, Perm.USER_READ)


def test_grant_allows_semantics() -> None:
    org, other_org, branch, other_branch = (uuid.uuid4() for _ in range(4))
    org_wide = Grant(org, None, "x", frozenset({"p"}))
    scoped = Grant(org, branch, "x", frozenset({"p"}))
    assert org_wide.allows("p", org, None) and org_wide.allows("p", org, branch)
    assert scoped.allows("p", org, branch)
    assert not scoped.allows("p", org, other_branch)
    assert not scoped.allows("p", org, None)
    assert not org_wide.allows("p", other_org, None)
    assert not org_wide.allows("other", org, None)

"""Schema, relationship and constraint tests (run as the owner so only the schema itself is tested)."""

import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.db.base import APP_SCHEMA, Base, alembic_include_object
from app.models import Branch, Membership, Organization, Role, UserProfile
from tests.helpers import World


def test_models_match_the_migration(admin: Connection) -> None:
    """Autogenerate must find no difference between the ORM models and the migrated database."""
    context = MigrationContext.configure(
        admin,
        opts={
            "compare_type": True,
            "include_schemas": True,
            "include_object": alembic_include_object,
        },
    )
    diff = compare_metadata(context, Base.metadata)
    assert diff == [], diff


def test_relationships_and_defaults(admin: Connection, world: World) -> None:
    with Session(admin) as session:
        org = session.get(Organization, world.org_a)
        assert org is not None
        assert {b.branch_code for b in org.branches} == {"A1", "A2"}
        assert isinstance(org.id, uuid.UUID)
        assert org.status == "active"
        assert org.created_at is not None

        membership = (
            session.query(Membership)
            .filter(Membership.user_id == world.manager_a1.profile_id)
            .one()
        )
        assert membership.role.key == "branch_manager"
        assert membership.branch_id == world.branch_a1
        assert membership.user.email == world.manager_a1.email
        assert membership.organization.id == world.org_a
        role = session.query(Role).filter(Role.key == "owner").one()
        assert (
            len(role.permissions) == 117
        )  # 60 + user.manage_staff + staff.contact.read (D-05, D-13) + 19 Phase 8 + 16 Phase 9 + 6 Phase 10 + 3 Phase 12 (0016) + agent.configure (0017) + 2 Stage 5 (0026) + cash.verify (0027) + advance.review (0028) + leave.final and payroll.resolve_day (0035)


def test_updated_at_is_maintained_by_trigger(admin: Connection, world: World) -> None:
    before = admin.execute(
        text("SELECT updated_at FROM salonos.branches WHERE id = :b"), {"b": world.branch_a1}
    ).scalar_one()
    admin.execute(text("SELECT pg_sleep(0.01)"))
    admin.execute(
        text("UPDATE salonos.branches SET name = 'Renamed' WHERE id = :b"), {"b": world.branch_a1}
    )
    after = admin.execute(
        text("SELECT updated_at FROM salonos.branches WHERE id = :b"), {"b": world.branch_a1}
    ).scalar_one()
    assert after > before


@pytest.mark.parametrize(
    ("sql", "params"),
    [
        ("INSERT INTO salonos.organizations (name, slug) VALUES ('n', 'Bad Slug!')", {}),
        (
            "INSERT INTO salonos.organizations (name, slug, status) VALUES ('n', 'ok-slug', 'weird')",
            {},
        ),
        (
            "INSERT INTO salonos.user_profiles (auth_user_id, status) VALUES (gen_random_uuid(), 'weird')",
            {},
        ),
    ],
)
def test_check_constraints(admin: Connection, sql: str, params: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        admin.execute(text(sql), params)
    admin.rollback()


def test_unique_constraints(admin: Connection, world: World) -> None:
    with pytest.raises(IntegrityError):  # duplicate branch code inside one organization
        admin.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'dup', 'A1')"
            ),
            {"o": world.org_a},
        )
    admin.rollback()
    # ... but the same code is fine in another organization.
    admin.execute(
        text(
            "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'same code', 'A1')"
        ),
        {"o": world.org_b},
    )
    with pytest.raises(IntegrityError):  # one profile per Supabase identity
        admin.execute(
            text("INSERT INTO salonos.user_profiles (auth_user_id) VALUES (:a)"),
            {"a": world.owner_a.auth_user_id},
        )
    admin.rollback()
    with pytest.raises(IntegrityError):  # duplicate org-wide membership
        admin.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, user_id, role_id) "
                "SELECT :o, :u, id FROM salonos.roles WHERE key = 'owner'"
            ),
            {"o": world.org_a, "u": world.owner_a.profile_id},
        )
    admin.rollback()


def test_membership_branch_must_belong_to_its_organization(admin: Connection, world: World) -> None:
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
                "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = 'staff'"
            ),
            {"o": world.org_a, "b": world.branch_b1, "u": world.no_access.profile_id},
        )
    admin.rollback()


def test_audit_log_branch_must_belong_to_its_organization(admin: Connection, world: World) -> None:
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "INSERT INTO salonos.audit_logs (organization_id, branch_id, action, resource_type) "
                "VALUES (:o, :b, 'x', 'x')"
            ),
            {"o": world.org_a, "b": world.branch_b1},
        )
    admin.rollback()
    with pytest.raises(IntegrityError):  # a branch without an organization is meaningless
        admin.execute(
            text(
                "INSERT INTO salonos.audit_logs (branch_id, action, resource_type) VALUES (:b, 'x', 'x')"
            ),
            {"b": world.branch_a1},
        )
    admin.rollback()


@pytest.mark.parametrize(
    ("role", "branch_scoped"),
    [("owner", True), ("customer", True), ("staff", False), ("branch_manager", False)],
)
def test_role_scope_rules(admin: Connection, world: World, role: str, branch_scoped: bool) -> None:
    """Roles only accept the scope they declare (an owner can never be limited to one branch)."""
    with pytest.raises(DBAPIError):
        admin.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
                "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = :r"
            ),
            {
                "o": world.org_a,
                "b": world.branch_a2 if branch_scoped else None,
                "u": world.no_access.profile_id,
                "r": role,
            },
        )
    admin.rollback()


def test_deletion_policies_are_restrictive(admin: Connection, world: World) -> None:
    with pytest.raises(IntegrityError):  # organizations with branches cannot be deleted
        admin.execute(text("DELETE FROM salonos.organizations WHERE id = :o"), {"o": world.org_a})
    admin.rollback()
    with pytest.raises(IntegrityError):  # profiles with memberships cannot be deleted
        admin.execute(
            text("DELETE FROM salonos.user_profiles WHERE id = :u"), {"u": world.owner_a.profile_id}
        )
    admin.rollback()
    with pytest.raises(IntegrityError):  # roles in use cannot be deleted
        admin.execute(text("DELETE FROM salonos.roles WHERE key = 'owner'"))
    admin.rollback()


def test_supabase_managed_schemas_are_untouched(admin: Connection) -> None:
    created = admin.execute(
        text(
            "SELECT DISTINCT table_schema FROM information_schema.tables "
            "WHERE table_name IN ('organizations','branches','user_profiles','memberships','audit_logs')"
        )
    ).all()
    assert {row[0] for row in created} == {APP_SCHEMA}
    assert admin.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is None


def test_model_classes_import() -> None:
    assert {Branch.__tablename__, UserProfile.__tablename__} == {"branches", "user_profiles"}

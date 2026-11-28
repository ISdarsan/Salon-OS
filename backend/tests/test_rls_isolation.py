"""Row Level Security isolation tests.

Every assertion here runs through `Database.transaction(...)`, i.e. as the restricted, NOBYPASSRLS
role `salonos_app` with the transaction-local identity set - exactly what API requests use. The
arrangement code uses the owner connection, which is why it can create cross-tenant data at all.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.helpers import Person, World, affected_rows


def rows(database: Database, who: Person | uuid.UUID | None, sql: str, **params: Any) -> list[Any]:
    auth_id = who.auth_user_id if isinstance(who, Person) else who
    with database.transaction(auth_id) as session:
        return list(session.execute(text(sql), params).all())


def ids(result: list[Any]) -> set[uuid.UUID]:
    return {row[0] for row in result}


# --------------------------------------------------------------------------- the restricted role


def test_requests_run_as_a_restricted_role_without_rls_bypass(
    database: Database, admin: Connection
) -> None:
    with database.transaction(None) as session:
        current_user, bypass, superuser = session.execute(
            text(
                "SELECT current_user, r.rolbypassrls, r.rolsuper FROM pg_roles r WHERE r.rolname = current_user"
            )
        ).one()
    assert current_user == "salonos_app"
    assert bypass is False
    assert superuser is False

    # Contrast: the owner connection used to arrange data DOES bypass RLS. Isolation therefore only
    # holds because requests switch to the restricted role - that is what these tests exercise.
    owner_bypasses = admin.execute(
        text("SELECT rolbypassrls OR rolsuper FROM pg_roles WHERE rolname = current_user")
    ).scalar_one()
    assert owner_bypasses is True


def test_every_table_has_rls_enabled_forced_and_at_least_one_policy(admin: Connection) -> None:
    tables = admin.execute(
        text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
            "(SELECT count(*) FROM pg_policies p WHERE p.schemaname='salonos' AND p.tablename=c.relname) "
            "FROM pg_class c WHERE c.relnamespace = 'salonos'::regnamespace AND c.relkind = 'r'"
        )
    ).all()
    assert (
        len(tables) == 111
    )  # 66 + customer_branch_links (0008) + 10 finance tables (0010) + payroll_payments (0011) + 9 complaint and review tables (0012) + report_insight_settings (0013) + 3 agent tables (0016) + agent_organization_settings (0017) + agent_proposal_executions (0019) + branch_business_hours (0020)
    for name, enabled, forced, policy_count in tables:
        assert enabled, f"RLS not enabled on {name}"
        assert forced, f"RLS not forced on {name}"
        assert policy_count >= 1, f"no policies on {name}"


def test_app_role_has_no_delete_privilege_anywhere(admin: Connection) -> None:
    deletable = admin.execute(
        text(
            "SELECT table_name FROM information_schema.role_table_grants "
            "WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND privilege_type IN ('DELETE','TRUNCATE')"
        )
    ).all()
    assert deletable == []


# --------------------------------------------------------------------------- organization isolation


def test_org_a_cannot_read_org_b_records(database: Database, world: World) -> None:
    for person in (
        world.owner_a,
        world.manager_a1,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
    ):
        assert world.org_b not in ids(
            rows(database, person, "SELECT id FROM salonos.organizations")
        )
        assert world.branch_b1 not in ids(rows(database, person, "SELECT id FROM salonos.branches"))
        assert world.owner_b.profile_id not in ids(
            rows(database, person, "SELECT id FROM salonos.user_profiles")
        )
        assert world.org_b not in {
            row[0]
            for row in rows(database, person, "SELECT organization_id FROM salonos.memberships")
        }


def test_org_b_owner_cannot_read_org_a(database: Database, world: World) -> None:
    assert ids(rows(database, world.owner_b, "SELECT id FROM salonos.organizations")) == {
        world.org_b
    }
    assert ids(rows(database, world.owner_b, "SELECT id FROM salonos.branches")) == {
        world.branch_b1
    }
    org_a_branches = rows(
        database,
        world.owner_b,
        "SELECT id FROM salonos.branches WHERE organization_id = :o",
        o=world.org_a,
    )
    assert org_a_branches == []


def test_cross_tenant_writes_are_rejected(database: Database, world: World) -> None:
    # Owner of A cannot create a branch inside org B ...
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'X', 'X1')"
            ),
            {"o": world.org_b},
        )
    # ... nor update org B's data (policy hides the rows, so nothing is touched).
    with database.transaction(world.owner_a.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.organizations SET name = 'hijacked' WHERE id = :o"),
            {"o": world.org_b},
        )
        assert affected_rows(result) == 0
    with database.transaction(world.owner_b.auth_user_id) as session:
        name = session.execute(
            text("SELECT name FROM salonos.organizations WHERE id = :o"), {"o": world.org_b}
        ).scalar_one()
    assert name == "Test Org B"


def test_tenant_keys_cannot_be_changed_to_escape_a_tenant(database: Database, world: World) -> None:
    """Moving a row to another organization is blocked by column privileges, not just policies."""
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text("UPDATE salonos.branches SET organization_id = :b WHERE id = :id"),
            {"b": world.org_b, "id": world.branch_a1},
        )
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text("UPDATE salonos.user_profiles SET auth_user_id = :x WHERE id = :id"),
            {"x": uuid.uuid4(), "id": world.owner_a.profile_id},
        )


# --------------------------------------------------------------------------- branch isolation


def test_owner_with_org_wide_access_sees_all_authorized_branches(
    database: Database, world: World
) -> None:
    assert ids(rows(database, world.owner_a, "SELECT id FROM salonos.branches")) >= {
        world.branch_a1,
        world.branch_a2,
    }
    assert world.branch_b1 not in ids(
        rows(database, world.owner_a, "SELECT id FROM salonos.branches")
    )


def test_branch_manager_sees_only_assigned_branch(database: Database, world: World) -> None:
    seen = ids(rows(database, world.manager_a1, "SELECT id FROM salonos.branches"))
    assert seen == {world.branch_a1}


def test_staff_sees_only_assigned_branch(database: Database, world: World) -> None:
    assert ids(rows(database, world.staff_a1, "SELECT id FROM salonos.branches")) == {
        world.branch_a1
    }


def test_accountant_scope_is_configurable_per_membership(database: Database, world: World) -> None:
    all_branches = ids(rows(database, world.accountant_a_all, "SELECT id FROM salonos.branches"))
    assigned_only = ids(rows(database, world.accountant_a_a2, "SELECT id FROM salonos.branches"))
    assert {world.branch_a1, world.branch_a2} <= all_branches
    assert assigned_only == {world.branch_a2}


def test_branch_manager_cannot_modify_other_branches_or_create_branches(
    database: Database, world: World
) -> None:
    with database.transaction(world.manager_a1.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.branches SET name = 'x' WHERE id = :b"), {"b": world.branch_a2}
        )
        assert affected_rows(result) == 0
    # Even their own branch is owner-managed in Phase 2 (branch.manage is an owner permission).
    with database.transaction(world.manager_a1.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.branches SET name = 'x' WHERE id = :b"), {"b": world.branch_a1}
        )
        assert affected_rows(result) == 0
    with pytest.raises(DBAPIError), database.transaction(world.manager_a1.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'N', 'N1')"
            ),
            {"o": world.org_a},
        )


def test_user_cannot_grant_themselves_access_to_other_branches(
    database: Database, world: World
) -> None:
    """Unauthorized branch-context change: inserting/updating own membership is rejected."""
    with pytest.raises(DBAPIError), database.transaction(world.manager_a1.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
                "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = 'branch_manager'"
            ),
            {"o": world.org_a, "b": world.branch_a2, "u": world.manager_a1.profile_id},
        )
    with database.transaction(world.manager_a1.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.memberships SET branch_id = :b WHERE user_id = :u"),
            {"b": world.branch_a2, "u": world.manager_a1.profile_id},
        )
        assert affected_rows(result) == 0
    # Their effective branch set is unchanged.
    assert ids(rows(database, world.manager_a1, "SELECT id FROM salonos.branches")) == {
        world.branch_a1
    }


def test_privilege_escalation_to_owner_is_rejected(database: Database, world: World) -> None:
    with pytest.raises(DBAPIError), database.transaction(world.staff_a1.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.memberships (organization_id, user_id, role_id) "
                "SELECT :o, :u, id FROM salonos.roles WHERE key = 'owner'"
            ),
            {"o": world.org_a, "u": world.staff_a1.profile_id},
        )
    with database.transaction(world.staff_a1.auth_user_id) as session:
        result = session.execute(
            text(
                "UPDATE salonos.memberships SET role_id = (SELECT id FROM salonos.roles WHERE key='owner') "
                "WHERE user_id = :u"
            ),
            {"u": world.staff_a1.profile_id},
        )
        assert affected_rows(result) == 0


def test_membership_visibility(database: Database, world: World) -> None:
    # Staff only see their own membership.
    own = rows(database, world.staff_a1, "SELECT user_id FROM salonos.memberships")
    assert {row[0] for row in own} == {world.staff_a1.profile_id}
    # The owner administers the whole organization's memberships, but nobody else's.
    owner_view = rows(database, world.owner_a, "SELECT organization_id FROM salonos.memberships")
    assert {row[0] for row in owner_view} == {world.org_a}
    # A branch manager sees memberships limited to their branch (plus their own).
    manager_view = rows(database, world.manager_a1, "SELECT user_id FROM salonos.memberships")
    assert world.staff_a1.profile_id in {row[0] for row in manager_view}
    assert world.accountant_a_a2.profile_id not in {row[0] for row in manager_view}


# --------------------------------------------------------------------------- unauthenticated


@pytest.mark.parametrize(
    "table",
    [
        "organizations",
        "branches",
        "user_profiles",
        "memberships",
        "audit_logs",
        "roles",
        "permissions",
        "role_permissions",
    ],
)
def test_unauthenticated_context_sees_nothing(database: Database, world: World, table: str) -> None:
    assert rows(database, None, f"SELECT 1 FROM salonos.{table}") == []


def test_unauthenticated_context_cannot_write(database: Database, world: World) -> None:
    with pytest.raises(DBAPIError), database.transaction(None) as session:
        session.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'X', 'X')"
            ),
            {"o": world.org_a},
        )
    with pytest.raises(DBAPIError), database.transaction(None) as session:
        session.execute(
            text("INSERT INTO salonos.user_profiles (auth_user_id) VALUES (:a)"),
            {"a": uuid.uuid4()},
        )


def test_unknown_identity_without_profile_sees_nothing(database: Database, world: World) -> None:
    stranger = uuid.uuid4()
    assert rows(database, stranger, "SELECT 1 FROM salonos.organizations") == []
    assert rows(database, stranger, "SELECT 1 FROM salonos.branches") == []


def test_signed_in_user_without_memberships_sees_no_tenant_data(
    database: Database, world: World
) -> None:
    assert rows(database, world.no_access, "SELECT 1 FROM salonos.organizations") == []
    assert rows(database, world.no_access, "SELECT 1 FROM salonos.branches") == []
    own = rows(database, world.no_access, "SELECT id FROM salonos.user_profiles")
    assert ids(own) == {world.no_access.profile_id}


# --------------------------------------------------------------------------- profiles


def test_profile_visibility_and_edit_rules(database: Database, world: World) -> None:
    # Staff see only themselves.
    assert ids(rows(database, world.staff_a1, "SELECT id FROM salonos.user_profiles")) == {
        world.staff_a1.profile_id
    }
    # The owner can read profiles of people in their organization, not of other organizations.
    owner_view = ids(rows(database, world.owner_a, "SELECT id FROM salonos.user_profiles"))
    assert world.staff_a1.profile_id in owner_view
    assert world.owner_b.profile_id not in owner_view
    # Nobody edits someone else's profile.
    with database.transaction(world.owner_a.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.user_profiles SET full_name = 'x' WHERE id = :id"),
            {"id": world.staff_a1.profile_id},
        )
        assert affected_rows(result) == 0
    # A user can create only their own profile.
    with pytest.raises(DBAPIError), database.transaction(world.no_access.auth_user_id) as session:
        session.execute(
            text("INSERT INTO salonos.user_profiles (auth_user_id) VALUES (:a)"),
            {"a": uuid.uuid4()},
        )


def test_users_can_edit_only_whitelisted_own_profile_columns(
    database: Database, world: World
) -> None:
    with database.transaction(world.staff_a1.auth_user_id) as session:
        session.execute(
            text("UPDATE salonos.user_profiles SET phone = '+10000000000' WHERE id = :id"),
            {"id": world.staff_a1.profile_id},
        )
    with pytest.raises(DBAPIError), database.transaction(world.staff_a1.auth_user_id) as session:
        session.execute(
            text("UPDATE salonos.user_profiles SET status = 'archived' WHERE id = :id"),
            {"id": world.staff_a1.profile_id},
        )


# --------------------------------------------------------------------------- deletes & audit


@pytest.mark.parametrize(
    "table", ["organizations", "branches", "memberships", "user_profiles", "audit_logs"]
)
def test_app_role_cannot_delete_even_as_owner(database: Database, world: World, table: str) -> None:
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(text(f"DELETE FROM salonos.{table}"))


def test_audit_log_is_append_only(database: Database, admin: Connection, world: World) -> None:
    with database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type) "
                "VALUES (:a, :o, 'test.event', 'test')"
            ),
            {"a": world.owner_a.profile_id, "o": world.org_a},
        )
    # Cannot be edited or removed through the app role ...
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(text("UPDATE salonos.audit_logs SET action = 'tampered'"))
    # ... and a database trigger blocks even the owner connection.
    with pytest.raises(DBAPIError):
        admin.execute(text("UPDATE salonos.audit_logs SET action = 'tampered'"))
    admin.rollback()
    with pytest.raises(DBAPIError):
        admin.execute(text("DELETE FROM salonos.audit_logs"))
    admin.rollback()
    with pytest.raises(DBAPIError):
        admin.execute(text("TRUNCATE salonos.audit_logs"))
    admin.rollback()


def test_audit_log_insert_rules(database: Database, world: World) -> None:
    # Cannot attribute an event to someone else.
    with pytest.raises(DBAPIError), database.transaction(world.staff_a1.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type) "
                "VALUES (:a, :o, 'x', 'x')"
            ),
            {"a": world.owner_a.profile_id, "o": world.org_a},
        )
    # Cannot write events into an organization they do not belong to.
    with pytest.raises(DBAPIError), database.transaction(world.staff_a1.auth_user_id) as session:
        session.execute(
            text(
                "INSERT INTO salonos.audit_logs (actor_user_id, organization_id, action, resource_type) "
                "VALUES (:a, :o, 'x', 'x')"
            ),
            {"a": world.staff_a1.profile_id, "o": world.org_b},
        )


def test_audit_log_read_requires_audit_permission_and_scope(
    database: Database, admin: Connection, world: World
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.audit_logs (organization_id, branch_id, action, resource_type) VALUES "
            "(:o, :a1, 'seed.a1', 'seed'), (:o, :a2, 'seed.a2', 'seed'), (:o, NULL, 'seed.org', 'seed'), "
            "(:b, :b1, 'seed.b1', 'seed')"
        ),
        {
            "o": world.org_a,
            "a1": world.branch_a1,
            "a2": world.branch_a2,
            "b": world.org_b,
            "b1": world.branch_b1,
        },
    )
    admin.commit()

    def actions(person: Person) -> set[str]:
        return {row[0] for row in rows(database, person, "SELECT action FROM salonos.audit_logs")}

    assert {"seed.a1", "seed.a2", "seed.org"} <= actions(world.owner_a)
    assert "seed.b1" not in actions(world.owner_a)
    manager = actions(world.manager_a1)
    assert "seed.a1" in manager and "seed.a2" not in manager and "seed.org" not in manager
    assert actions(world.staff_a1) == set()  # staff role has no audit.read
    assert actions(world.owner_b) >= {"seed.b1"}


# --------------------------------------------------------------------------- state changes


def test_suspended_membership_profile_or_org_loses_access(
    database: Database, admin: Connection, world: World
) -> None:
    assert ids(rows(database, world.staff_a1, "SELECT id FROM salonos.branches")) == {
        world.branch_a1
    }
    admin.execute(
        text("UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :u"),
        {"u": world.staff_a1.profile_id},
    )
    admin.commit()
    assert rows(database, world.staff_a1, "SELECT id FROM salonos.branches") == []

    admin.execute(
        text("UPDATE salonos.user_profiles SET status = 'suspended' WHERE id = :u"),
        {"u": world.manager_a1.profile_id},
    )
    admin.commit()
    assert rows(database, world.manager_a1, "SELECT id FROM salonos.branches") == []

    admin.execute(
        text("UPDATE salonos.organizations SET status = 'suspended' WHERE id = :o"),
        {"o": world.org_a},
    )
    admin.commit()
    assert rows(database, world.owner_a, "SELECT id FROM salonos.branches") == []


# --------------------------------------------------------------------------- pooled connections


def test_identity_does_not_leak_across_pooled_connections(
    migrated_db_url: str, world: World
) -> None:
    """One physical connection serves consecutive requests; context must never carry over."""
    single = Database(migrated_db_url, app_role="salonos_app", pool_size=1, max_overflow=0)
    try:
        with single.transaction(world.owner_a.auth_user_id) as session:
            first_pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            assert session.execute(text("SELECT count(*) FROM salonos.branches")).scalar_one() >= 2
        # Same connection, unauthenticated request:
        with single.transaction(None) as session:
            second_pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            assert session.execute(text("SELECT count(*) FROM salonos.branches")).scalar_one() == 0
            assert (
                session.execute(
                    text("SELECT current_setting('app.auth_user_id', true)")
                ).scalar_one()
                == ""
            )
        # Same connection, a different user:
        with single.transaction(world.owner_b.auth_user_id) as session:
            third_pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            visible = {row[0] for row in session.execute(text("SELECT id FROM salonos.branches"))}
            assert world.branch_a1 not in visible
        assert first_pid == second_pid == third_pid
        # Outside a transaction the role has been reset as well.
        with single.engine.connect() as connection:
            assert connection.execute(text("SELECT current_user")).scalar_one() != "salonos_app"
    finally:
        single.dispose()


def test_failed_request_rolls_back_and_does_not_poison_the_connection(
    migrated_db_url: str, world: World
) -> None:
    single = Database(migrated_db_url, app_role="salonos_app", pool_size=1, max_overflow=0)
    try:
        with pytest.raises(DBAPIError), single.transaction(world.owner_a.auth_user_id) as session:
            session.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o,'R','RB')"
                ),
                {"o": world.org_a},
            )
            session.execute(text("SELECT 1/0"))
        with single.transaction(world.owner_a.auth_user_id) as session:
            codes = {
                row[0] for row in session.execute(text("SELECT branch_code FROM salonos.branches"))
            }
        assert "RB" not in codes
    finally:
        single.dispose()

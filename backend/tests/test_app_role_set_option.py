"""Migration 0021: the owner role must be able to SET ROLE to the restricted app role on PostgreSQL 16+/Supabase.

Regression for a defect found on the first hosted migration (2026-11-26). On PostgreSQL 16+ a role that is NOT a
superuser (Supabase's `postgres`) and creates a role gets an implicit membership with ADMIN OPTION but `SET` FALSE.
`pg_has_role(.., 'MEMBER')` is true for it, so migration 0001 skipped its own GRANT and the API's per-request
`SET LOCAL ROLE salonos_app` failed. The shared test database user is a superuser, which hides the problem, so these
tests use a separate NON-superuser CREATEROLE login that owns its own scratch database, exactly like Supabase.

The pre-16 branch of the migration cannot run here (it needs an older server); it is a no-op by construction and is
covered by review only. Skipped when the test server is older than PostgreSQL 16 (CI uses 16).
"""

import importlib.util
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from app.db.session import Database
from tests.test_phase4_migration import _config


def _head() -> str:
    """The current Alembic head: this file tests 0021, not which revision happens to be newest."""
    head = ScriptDirectory.from_config(_config("postgresql://unused")).get_current_head()
    assert head is not None
    return head


BACKEND_DIR = Path(__file__).resolve().parent.parent
MIGRATION_FILE = (
    BACKEND_DIR / "alembic" / "versions" / "2026_12_06_1000-0021_app_role_set_option.py"
)
APP_ROLE = "salonos_app"
MEMBERSHIP = (
    "SELECT m.rolname, a.admin_option, a.set_option, g.rolname FROM pg_auth_members a "
    "JOIN pg_roles r ON r.oid = a.roleid JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.grantor "
    "WHERE r.rolname = :role AND m.rolname = :member ORDER BY 1, 2, 3, 4"
)


def _migration_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0021", MIGRATION_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass
class SupabaseLike:
    """A non-superuser CREATEROLE+BYPASSRLS login (the attributes of Supabase's `postgres`) with its own scratch database."""

    role: str
    url: str  # connects as that role to its own scratch database
    server_url: str  # superuser connection to the same server (arranging and inspecting)


@pytest.fixture
def supabase_like(admin_server_url: str) -> Iterator[SupabaseLike]:
    server = make_url(admin_server_url)
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        if int(connection.execute(text("SHOW server_version_num")).scalar_one()) < 160000:
            pytest.skip("membership options (SET/INHERIT) exist from PostgreSQL 16")
    suffix = uuid.uuid4().hex[:10]
    role, database, password = f"mig_owner_{suffix}", f"salonos_set_{suffix}", uuid.uuid4().hex
    with admin.connect() as connection:
        connection.execute(
            text(
                f"CREATE ROLE {role} LOGIN CREATEROLE CREATEDB NOSUPERUSER BYPASSRLS PASSWORD '{password}'"
            )
        )
        # the app role is cluster-wide: create it as migration 0001 would if it is missing
        connection.execute(
            text(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN "
                f"CREATE ROLE {APP_ROLE} NOLOGIN NOBYPASSRLS NOINHERIT; END IF; END $$"
            )
        )
        # exactly what PostgreSQL 16+/Supabase gives a non-superuser that created the role: ADMIN, no SET, no INHERIT
        connection.execute(
            text(f"GRANT {APP_ROLE} TO {role} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE")
        )
        # the anonymous role (migration 0025) is created the same way by whoever ran migrations first in this cluster
        connection.execute(
            text(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'salonos_public') THEN "
                f"GRANT salonos_public TO {role} WITH ADMIN TRUE, INHERIT FALSE, SET FALSE; END IF; END $$"
            )
        )
        connection.execute(text(f'CREATE DATABASE "{database}" OWNER {role}'))
    owner_url = server.set(username=role, password=password, database=database).render_as_string(
        hide_password=False
    )
    try:
        yield SupabaseLike(
            role=role, url=owner_url, server_url=server.render_as_string(hide_password=False)
        )
    finally:
        with admin.connect() as connection:
            connection.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"),
                {"n": database},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))
            connection.execute(text(f"DROP ROLE IF EXISTS {role}"))
        admin.dispose()


def _rows(url: str, sql: str, **params: object) -> list[tuple[object, ...]]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql), params)]
    finally:
        engine.dispose()


def _has_set(url: str, role: str) -> bool:
    return bool(_rows(url, f"SELECT pg_has_role('{role}', '{APP_ROLE}', 'SET')")[0][0])


def _check_three(url: str) -> str:
    """Result ('PASS'/'FAIL') of check 3 of verify_rls.sql block A, run as the connecting role."""
    sql_text = (BACKEND_DIR / "sql" / "verify_rls.sql").read_text(encoding="utf-8")
    block = re.split(r"^-- @@ ", sql_text, flags=re.MULTILINE)[1].split("\n", 1)[1]
    rows = _rows(url, block)
    return str(next(row for row in rows if row[0] == 3)[2])


def test_postgresql_16_gives_a_non_superuser_creator_membership_without_set(
    supabase_like: SupabaseLike,
) -> None:
    """The behaviour itself: MEMBER is true, SET is false, SET ROLE is refused. This is what broke the hosted API."""
    probe = f"probe_{uuid.uuid4().hex[:8]}"
    engine = create_engine(supabase_like.url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.execute(
                text(f"CREATE ROLE {probe} NOLOGIN")
            )  # created by the NON-superuser role
            try:
                member, can_set = connection.execute(
                    text(
                        f"SELECT pg_has_role(current_user, '{probe}', 'MEMBER'), pg_has_role(current_user, '{probe}', 'SET')"
                    )
                ).one()
                assert member is True and can_set is False
                with pytest.raises(ProgrammingError, match="permission denied to set role"):
                    connection.execute(text(f"SET ROLE {probe}"))
            finally:
                connection.execute(text(f"DROP ROLE {probe}"))
    finally:
        engine.dispose()


def test_chain_as_a_non_superuser_reproduces_the_defect_and_0021_fixes_it(
    supabase_like: SupabaseLike,
) -> None:
    config = _config(supabase_like.url)
    command.upgrade(
        config, "0020_branch_business_hours"
    )  # the migration role is NOT a superuser, as on Supabase

    # the defect: membership exists (so 0001 skipped its GRANT), SET is missing
    assert _has_set(supabase_like.server_url, supabase_like.role) is False
    assert (
        _rows(supabase_like.url, f"SELECT pg_has_role(current_user, '{APP_ROLE}', 'MEMBER')")[0][0]
        is True
    )
    assert _check_three(supabase_like.url) == "FAIL"  # verify_rls.sql now catches it
    broken = Database(supabase_like.url, app_role=APP_ROLE, pool_size=1, max_overflow=0)
    try:
        with (
            pytest.raises(ProgrammingError, match="permission denied to set role"),
            broken.transaction(None),
        ):
            pass  # the API's per-request role switch (Database._apply_context)
    finally:
        broken.dispose()

    command.upgrade(config, "head")

    assert _rows(supabase_like.url, "SELECT version_num FROM salonos_alembic.alembic_version") == [
        (_head(),)
    ]
    assert _has_set(supabase_like.server_url, supabase_like.role) is True
    assert _check_three(supabase_like.url) == "PASS"
    fixed = Database(supabase_like.url, app_role=APP_ROLE, pool_size=1, max_overflow=0)
    try:
        with fixed.transaction(None) as session:
            assert session.execute(text("SELECT current_user")).scalar_one() == APP_ROLE
            # RLS applies: an unknown identity sees nothing
            assert (
                session.execute(text("SELECT count(*) FROM salonos.organizations")).scalar_one()
                == 0
            )
    finally:
        fixed.dispose()


def test_the_grant_is_idempotent_and_touches_nothing_else(supabase_like: SupabaseLike) -> None:
    config = _config(supabase_like.url)
    command.upgrade(config, "0021_app_role_set_option")
    first = _rows(supabase_like.server_url, MEMBERSHIP, role=APP_ROLE, member=supabase_like.role)
    policies = "SELECT count(*) FROM pg_policies WHERE schemaname = 'salonos'"
    policies_before = _rows(supabase_like.url, policies)

    sql = _migration_module().grant_set_option_sql()
    for _ in range(2):  # running the migration's statement again changes nothing
        engine = create_engine(supabase_like.url, isolation_level="AUTOCOMMIT")
        with engine.connect() as connection:
            connection.execute(text(sql))
        engine.dispose()

    assert (
        _rows(supabase_like.server_url, MEMBERSHIP, role=APP_ROLE, member=supabase_like.role)
        == first
    )
    assert _rows(supabase_like.url, policies) == policies_before
    command.upgrade(config, "head")  # already at head: a no-op, no error


def test_the_grant_sql_ignores_a_role_that_does_not_exist(supabase_like: SupabaseLike) -> None:
    sql = _migration_module().grant_set_option_sql("no_such_role_" + uuid.uuid4().hex[:6])
    engine = create_engine(supabase_like.url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.execute(text(sql))  # must not raise
    finally:
        engine.dispose()


def test_0021_changes_nothing_for_a_superuser_on_a_fresh_database(admin_server_url: str) -> None:
    """The ordinary (local and CI) path: a superuser already has SET, so 0020 -> 0021 -> 0020 -> 0021 is a no-op."""
    server = make_url(admin_server_url)
    name = f"salonos_set_su_{uuid.uuid4().hex[:8]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    url = server.set(database=name).render_as_string(hide_password=False)
    try:
        config = _config(url)
        command.upgrade(config, "0020_branch_business_hours")
        before = _rows(
            url,
            "SELECT roleid::regrole::text, member::regrole::text, set_option FROM pg_auth_members "
            f"WHERE roleid = '{APP_ROLE}'::regrole ORDER BY 1, 2",
        )
        command.upgrade(config, "0021_app_role_set_option")
        after = _rows(
            url,
            "SELECT roleid::regrole::text, member::regrole::text, set_option FROM pg_auth_members "
            f"WHERE roleid = '{APP_ROLE}'::regrole ORDER BY 1, 2",
        )
        assert after == before
        command.downgrade(config, "0020_branch_business_hours")  # deliberate no-op
        assert _rows(url, "SELECT version_num FROM salonos_alembic.alembic_version") == [
            ("0020_branch_business_hours",)
        ]
        command.upgrade(config, "head")
        assert _rows(url, "SELECT version_num FROM salonos_alembic.alembic_version") == [(_head(),)]
    finally:
        with admin.connect() as connection:
            connection.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"),
                {"n": name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()


def test_verify_rls_check_three_requires_set_not_just_membership() -> None:
    sql_text = (BACKEND_DIR / "sql" / "verify_rls.sql").read_text(encoding="utf-8")
    assert "'SET')" in sql_text and "version_num" in sql_text

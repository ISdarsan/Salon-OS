"""Run the migration the way a hosted Supabase project would, and prove it does not touch Supabase's schemas.

Supabase's `postgres` role is NOT a superuser: it has CREATEROLE, CREATEDB and BYPASSRLS. The database
also contains `auth`/`storage`/`public` schemas owned by other roles, the Data API roles
(anon/authenticated/service_role), and default privileges that expose new `public` tables to them.
This test recreates that shape on the throw-away test server and checks that:

  * upgrade works for a non-superuser owner and creates only salonos / salonos_private / salonos_alembic;
  * every pre-existing object, ACL, policy and row in auth / storage / public is byte-for-byte unchanged;
  * the Data API roles get no access to SalonOS tables;
  * the restricted role works and isolation holds with a BYPASSRLS non-superuser owner;
  * downgrade removes only what the upgrade added.

It does not replace connecting to the real hosted project (see docs/development/INTEGRATION_ACCEPTANCE.md).
"""

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url

from app.db.session import Database
from tests.helpers import seed_world

BACKEND_DIR = Path(__file__).resolve().parent.parent
SB_OWNER = "sb_owner_test"
SB_PASSWORD = "sb-owner-test-pw"  # throw-away role on a throw-away server
OUR_SCHEMAS = {"salonos", "salonos_private", "salonos_alembic"}

SNAPSHOT_SQL = """
SELECT 'rel', n.nspname, c.relname, c.relkind::text, coalesce(c.relacl::text, ''), c.relrowsecurity::text
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname IN ('auth','storage','public')
UNION ALL
SELECT 'fn', n.nspname, p.proname, '', coalesce(p.proacl::text, ''), ''
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname IN ('auth','storage','public')
UNION ALL
SELECT 'policy', schemaname, tablename, policyname, '', '' FROM pg_policies
  WHERE schemaname IN ('auth','storage','public')
UNION ALL
SELECT 'schema', nspname, '', '', coalesce(nspacl::text, ''), nspowner::regrole::text
  FROM pg_namespace WHERE nspname IN ('auth','storage','public')
UNION ALL
SELECT 'data', 'auth', 'users', md5(coalesce(string_agg(id::text || email, ',' ORDER BY id), '')), '', '' FROM auth.users
ORDER BY 1, 2, 3, 4
"""


def _plain(url: URL) -> str:
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _snapshot(conninfo: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(conninfo, autocommit=True) as connection:
        return [tuple(row) for row in connection.execute(SNAPSHOT_SQL).fetchall()]


def _user_schemas(conninfo: str) -> set[str]:
    with psycopg.connect(conninfo, autocommit=True) as connection:
        rows = connection.execute(
            "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' AND nspname <> 'information_schema'"
        ).fetchall()
    return {row[0] for row in rows}


@pytest.fixture
def hosted_like(admin_server_url: str) -> Iterator[dict[str, str]]:
    server_url = make_url(admin_server_url)
    super_conninfo = _plain(server_url)
    database = f"supabase_like_{uuid.uuid4().hex[:8]}"
    created_roles: list[str] = []

    with psycopg.connect(super_conninfo, autocommit=True) as admin:
        existing = {row[0] for row in admin.execute("SELECT rolname FROM pg_roles").fetchall()}
        for role, options in (
            ("anon", "NOLOGIN"),
            ("authenticated", "NOLOGIN"),
            ("service_role", "NOLOGIN BYPASSRLS"),
        ):
            if role not in existing:
                admin.execute(f"CREATE ROLE {role} {options}")
                created_roles.append(role)
        admin.execute(
            f"CREATE ROLE {SB_OWNER} LOGIN PASSWORD '{SB_PASSWORD}' CREATEROLE CREATEDB BYPASSRLS NOSUPERUSER"
        )
        created_roles.append(SB_OWNER)
        # Mirror a project where the role already exists (other databases in this test cluster).
        for shared in ("salonos_app", "salonos_public"):
            if shared in existing:
                admin.execute(f"GRANT {shared} TO {SB_OWNER} WITH ADMIN OPTION")
        admin.execute(f'CREATE DATABASE "{database}" OWNER {SB_OWNER}')

    db_super = _plain(server_url.set(database=database))
    with psycopg.connect(db_super, autocommit=True) as setup:
        # Supabase-managed schemas, owned by someone else: the migration role has NO rights on them.
        setup.execute("CREATE SCHEMA auth")
        setup.execute("CREATE TABLE auth.users (id uuid PRIMARY KEY, email text)")
        setup.execute("INSERT INTO auth.users VALUES (gen_random_uuid(), 'someone@example.test')")
        setup.execute("CREATE SCHEMA storage")
        setup.execute("CREATE TABLE storage.buckets (id text PRIMARY KEY)")
        setup.execute("GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role")
        setup.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {SB_OWNER} IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role"
        )

    owner_url = server_url.set(username=SB_OWNER, password=SB_PASSWORD, database=database)
    owner_conninfo = _plain(owner_url)
    with psycopg.connect(owner_conninfo, autocommit=True) as as_owner:
        as_owner.execute(
            "CREATE TABLE public.customer_notes (id int)"
        )  # picks up the default privileges

    try:
        yield {
            "sqlalchemy_url": owner_url.set(drivername="postgresql+psycopg").render_as_string(
                hide_password=False
            ),
            "owner_conninfo": owner_conninfo,
            "super_conninfo": db_super,
        }
    finally:
        with psycopg.connect(super_conninfo, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (database,),
            )
            admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
            for role in reversed(created_roles):
                admin.execute(f"DROP ROLE IF EXISTS {role}")


def _alembic(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["database_url"] = url
    config.attributes["skip_logging_config"] = True
    return config


def test_the_environment_really_is_hosted_like(hosted_like: dict[str, str]) -> None:
    with psycopg.connect(hosted_like["owner_conninfo"]) as connection:
        superuser, bypass, createrole = connection.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = current_user"
        ).fetchone() or (None, None, None)
    assert (superuser, bypass, createrole) == (False, True, True)
    with (
        psycopg.connect(hosted_like["owner_conninfo"]) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute("SELECT * FROM auth.users")  # the migration role cannot even read auth


def test_migration_runs_as_a_non_superuser_without_touching_supabase_schemas(
    hosted_like: dict[str, str],
) -> None:
    before = _snapshot(hosted_like["super_conninfo"])
    schemas_before = _user_schemas(hosted_like["super_conninfo"])
    assert any(row[0] == "data" and row[1] == "auth" for row in before)

    command.upgrade(_alembic(hosted_like["sqlalchemy_url"]), "head")

    after = _snapshot(hosted_like["super_conninfo"])
    assert after == before, "auth / storage / public changed during upgrade"
    assert _user_schemas(hosted_like["super_conninfo"]) - schemas_before == OUR_SCHEMAS

    with psycopg.connect(hosted_like["owner_conninfo"], autocommit=True) as connection:
        # Data API roles have no way in.
        for role in ("anon", "authenticated", "service_role"):
            for schema in ("salonos", "salonos_private"):
                assert not connection.execute(
                    "SELECT has_schema_privilege(%s, %s, 'USAGE')", (role, schema)
                ).fetchone()[0]  # type: ignore[index]
        leaked = connection.execute(
            "SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'salonos' "
            "AND grantee IN ('anon','authenticated','service_role')"
        ).fetchone()
        assert leaked == (0,)

    command.downgrade(_alembic(hosted_like["sqlalchemy_url"]), "base")
    assert _snapshot(hosted_like["super_conninfo"]) == before, "downgrade altered Supabase schemas"
    remaining = _user_schemas(hosted_like["super_conninfo"]) - schemas_before
    assert remaining == {"salonos_alembic"}  # only Alembic's (now empty) bookkeeping schema stays


def test_isolation_holds_with_a_bypassrls_non_superuser_owner(hosted_like: dict[str, str]) -> None:
    command.upgrade(_alembic(hosted_like["sqlalchemy_url"]), "head")
    database = Database(
        hosted_like["sqlalchemy_url"], app_role="salonos_app", pool_size=2, max_overflow=2
    )
    try:
        with database.admin_connection() as connection:
            world = seed_world(connection)
            connection.commit()
        with database.transaction(world.manager_a1.auth_user_id) as session:
            visible = {row[0] for row in session.execute(text("SELECT id FROM salonos.branches"))}
        assert visible == {world.branch_a1}
        with database.transaction(world.owner_b.auth_user_id) as session:
            assert {row[0] for row in session.execute(text("SELECT id FROM salonos.branches"))} == {
                world.branch_b1
            }
        with database.transaction(None) as session:
            assert (
                session.execute(text("SELECT count(*) FROM salonos.organizations")).scalar_one()
                == 0
            )
        with database.transaction(None) as session:
            role, bypass = session.execute(
                text(
                    "SELECT current_user, (SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user)"
                )
            ).one()
        assert (role, bypass) == ("salonos_app", False)
    finally:
        database.dispose()

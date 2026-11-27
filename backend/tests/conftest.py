"""Shared fixtures.

Database tests run against an ISOLATED, throw-away PostgreSQL database that the test session creates
and drops itself. They never touch Supabase or any shared/production database:

  * CI sets TEST_DATABASE_URL to a PostgreSQL service container (superuser, so it can create roles).
  * Locally, if TEST_DATABASE_URL is unset, an embedded PostgreSQL (pixeltable-pgserver) is started.
  * REQUIRE_DB_TESTS=1 turns "no database available" into a failure instead of a skip.
"""

import os

# Tests must never read a developer's real .env or inherit real credentials from the shell.
os.environ["SALONOS_ENV_FILE"] = os.devnull
for _name in (
    "DATABASE_URL",
    "SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_SECRET_KEY",
    "SUPABASE_JWT_SECRET",
):
    os.environ.pop(_name, None)
os.environ["ENVIRONMENT"] = "test"

import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url

from app.api.deps import get_verifier
from app.api.v1.endpoints.health import get_optional_database
from app.db.session import Database, get_database
from app.main import create_app
from tests.agent_helpers import ag  # noqa: F401  (registers the fixture for the Phase 12 tests)
from tests.feedback_helpers import fb  # noqa: F401  (registers the fixture for the Phase 9 tests)
from tests.finance_helpers import fapi, fin  # noqa: F401  (registers the fixtures for the Phase 8 tests)
from tests.helpers import KeyPair, World, make_verifier, new_key_pair, seed_world
from tests.llm_sim import sim  # noqa: F401  (autouse: every test gets a simulated model, never a real one)
from tests.phase3_seed import seed  # noqa: F401  (registers the fixture for the Phase 3 tests)
from tests.phase4_helpers import p4, ready_a1  # noqa: F401  (registers the fixture for the Phase 4 tests)
from tests.phase5_helpers import p5  # noqa: F401  (registers the fixture for the Phase 5 tests)
from tests.phase6_helpers import api6, p6  # noqa: F401  (registers the fixtures for the Phase 6 tests)
from tests.phase7_helpers import api7, p7  # noqa: F401  (registers the fixtures for the Phase 7 tests)
from tests.reports_helpers import rp  # noqa: F401  (registers the fixture for the Phase 10 tests)

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _to_sqlalchemy_url(url: str) -> str:
    return (
        url.replace("postgresql://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://")
        else url
    )


def _refuse_hosted_database(url: str) -> None:
    lowered = url.lower()
    if "supabase.co" in lowered or "supabase.com" in lowered or "pooler." in lowered:
        pytest.exit(
            "Refusing to run destructive tests against a hosted Supabase database. "
            "Use a local/CI PostgreSQL for TEST_DATABASE_URL.",
            returncode=2,
        )


@pytest.fixture(scope="session")
def admin_server_url() -> Iterator[str]:
    """URL of a PostgreSQL server where tests may create/drop their own database."""
    configured = os.environ.get("TEST_DATABASE_URL")
    if configured:
        _refuse_hosted_database(configured)
        yield _to_sqlalchemy_url(configured)
        return
    try:
        import pixeltable_pgserver as pgserver
    except ImportError:
        message = "No PostgreSQL available: set TEST_DATABASE_URL or install the dev extras."
        if os.environ.get("REQUIRE_DB_TESTS") == "1":
            pytest.fail(message)
        pytest.skip(message)
    data_dir = Path(tempfile.mkdtemp(prefix="salonos-pg-")) / "data"
    # cast: the package is optional (absent in CI) and untyped, so avoid a version-dependent type: ignore
    server = cast(Any, pgserver).get_server(data_dir, cleanup_mode="delete")
    try:
        yield _to_sqlalchemy_url(server.get_uri())
    finally:
        server.cleanup()


@pytest.fixture(scope="session")
def migrated_db_url(admin_server_url: str) -> Iterator[str]:
    """A fresh database with every Alembic migration applied."""
    name = f"salonos_test_{uuid.uuid4().hex[:10]}"
    server_url = make_url(admin_server_url)
    admin_engine = create_engine(server_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    test_url = server_url.set(database=name).render_as_string(hide_password=False)

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["database_url"] = test_url
    config.attributes["skip_logging_config"] = True
    command.upgrade(config, "head")
    try:
        yield test_url
    finally:
        with admin_engine.connect() as connection:
            connection.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"),
                {"n": name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin_engine.dispose()


@pytest.fixture(scope="session")
def database(migrated_db_url: str) -> Iterator[Database]:
    db = Database(migrated_db_url, app_role="salonos_app", pool_size=2, max_overflow=2)
    yield db
    db.dispose()


@pytest.fixture
def admin(database: Database) -> Iterator[Connection]:
    """Owner-level connection (bypasses RLS) used only to arrange test data."""
    with database.admin_connection() as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def legacy_seats(database: Database) -> Iterator[None]:
    """Opt in for tests whose seed data has several managers at one branch (the shape older data has).

    The single-holder trigger (migration 0023) guards new writes only, so existing data keeps working; this switches it
    off for the whole test so those tests keep exercising their own subject. Tests of the rule itself never use it."""
    with database.admin_connection() as connection:
        connection.execute(
            text("ALTER TABLE salonos.memberships DISABLE TRIGGER trg_memberships_single_holder")
        )
        connection.commit()
    try:
        yield
    finally:
        with database.admin_connection() as connection:
            connection.execute(
                text("ALTER TABLE salonos.memberships ENABLE TRIGGER trg_memberships_single_holder")
            )
            connection.commit()


@pytest.fixture
def world(database: Database) -> World:
    with database.admin_connection() as connection:
        created = seed_world(connection)
        connection.commit()
    return created


@pytest.fixture(scope="session")
def keys() -> KeyPair:
    return new_key_pair()


@pytest.fixture
def plain_client() -> Iterator[TestClient]:
    """App with no database and no auth overrides (health/readiness/unauthenticated behaviour)."""
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    """Rate-limit counters are process-wide; every test starts with empty ones."""
    from app.core.ratelimit import reset_rate_limits

    reset_rate_limits()


@pytest.fixture
def client(database: Database, keys: KeyPair) -> Iterator[TestClient]:
    """App wired to the isolated test database and a test JWT key."""
    app = create_app()
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_optional_database] = lambda: database
    app.dependency_overrides[get_verifier] = lambda: make_verifier(keys)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _orchestrator_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the orchestrator tests on the engine named by TEST_ORCHESTRATOR_ENGINE (the default engine, graph, when unset).

    The same scenario tests run on both engines (`classic` loop and `graph` LangGraph): see docs/master/orchestrator-graph.md.
    """
    engine = os.environ.get("TEST_ORCHESTRATOR_ENGINE", "graph")
    from app.services.agents.business import orchestrator

    monkeypatch.setattr(orchestrator, "current_engine", lambda: engine)

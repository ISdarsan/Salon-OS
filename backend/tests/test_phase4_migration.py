"""Migration 0003 is additive and reversible on a scratch database (never a hosted one)."""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent

PHASE4_TABLES = {
    "customers",
    "appointments",
    "appointment_services",
    "appointment_status_history",
    "appointment_internal_notes",
    "staff_schedules",
    "staff_schedule_breaks",
    "staff_schedule_overrides",
    "attendance_records",
    "attendance_corrections",
    "leave_types",
    "leave_requests",
    "notifications",
}


def _config(url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["database_url"] = url
    config.attributes["skip_logging_config"] = True
    return config


@pytest.fixture
def scratch_url(admin_server_url: str) -> Iterator[str]:
    name = f"salonos_mig_{uuid.uuid4().hex[:10]}"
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


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'salonos'")
        ).all()
    engine.dispose()
    return {r[0] for r in rows}


def _scalar(url: str, sql: str) -> object:
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(text(sql)).scalar_one()
    engine.dispose()
    return value


def test_0003_is_additive_and_reversible(scratch_url: str) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0002_catalogue_staff_mapping")
    before = _tables(scratch_url)
    assert not PHASE4_TABLES & before

    # arrange Phase 2/3 data that must survive the round trip
    engine = create_engine(scratch_url)
    with engine.begin() as connection:
        org = connection.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig Org', 'mig-org') RETURNING id"
            )
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'Mig Branch', 'M1')"
            ),
            {"o": org},
        )
        connection.execute(
            text("INSERT INTO salonos.services (organization_id, name) VALUES (:o, 'Mig Service')"),
            {"o": org},
        )
    engine.dispose()
    permissions_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))

    command.upgrade(config, "0003_scheduling_workforce")
    assert _tables(scratch_url) >= PHASE4_TABLES
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.permissions") == permissions_before + 18
    )
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.roles WHERE key = 'receptionist'") == 1
    )
    # additive: existing rows untouched, new branch columns default to NULL (nothing invented)
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.services WHERE name = 'Mig Service'")
        == 1
    )
    assert (
        _scalar(
            scratch_url,
            "SELECT timezone IS NULL AND latitude IS NULL AND geofence_radius_m IS NULL FROM salonos.branches",
        )
        is True
    )
    # nothing business-specific is seeded
    for table in ("staff_schedules", "leave_types", "appointments", "attendance_records"):
        assert _scalar(scratch_url, f"SELECT count(*) FROM salonos.{table}") == 0, table

    command.downgrade(config, "0002_catalogue_staff_mapping")
    after = _tables(scratch_url)
    assert after == before, "downgrade must remove exactly the tables 0003 added"
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.permissions") == permissions_before
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.services WHERE name = 'Mig Service'")
        == 1
    )
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'salonos' AND table_name = 'branches' AND column_name = 'timezone'",
        )
        == 0
    )
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.roles WHERE key = 'receptionist'") == 0
    )

    command.upgrade(config, "0003_scheduling_workforce")  # and it can be applied again
    assert _tables(scratch_url) >= PHASE4_TABLES

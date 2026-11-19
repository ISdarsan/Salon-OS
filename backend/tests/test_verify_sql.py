"""The hosted-database verification script (sql/verify_rls.sql) must itself be correct.

It is executed here against the migrated test database, including a negative control: with RLS
deliberately switched off, the script must FAIL, proving it can detect a real isolation problem.
"""

import re
from pathlib import Path

import psycopg
import pytest
from sqlalchemy.engine import make_url

from tests.helpers import World

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "verify_rls.sql"
PLACEHOLDER = "00000000-0000-0000-0000-000000000000"


def _blocks() -> dict[str, str]:
    text = SQL_FILE.read_text(encoding="utf-8")
    parts = re.split(r"^-- @@ ", text, flags=re.MULTILINE)[1:]
    return {part.split(".", 1)[0].strip(): part.split("\n", 1)[1] for part in parts}


@pytest.fixture
def conninfo(migrated_db_url: str) -> str:
    return (
        make_url(migrated_db_url).set(drivername="postgresql").render_as_string(hide_password=False)
    )


def _notices(connection: psycopg.Connection) -> list[str]:
    notices: list[str] = []
    connection.add_notice_handler(lambda diag: notices.append(diag.message_primary or ""))
    return notices


def test_script_has_the_expected_blocks() -> None:
    assert list(_blocks()) == ["A", "B", "C", "D"]


def test_structure_checks_all_pass(conninfo: str) -> None:
    with psycopg.connect(conninfo, autocommit=True) as connection:
        rows = connection.execute(_blocks()["A"]).fetchall()
    assert len(rows) == 13
    failures = [row for row in rows if row[2] != "PASS"]
    assert failures == [], failures


def test_negative_isolation_block_passes(conninfo: str, world: World) -> None:
    with psycopg.connect(conninfo, autocommit=True) as connection:
        notices = _notices(connection)
        connection.execute(_blocks()["B"])
    assert any(message.startswith("PASS") for message in notices)


def test_positive_isolation_block_for_real_users(conninfo: str, world: World) -> None:
    for person in (world.owner_a, world.manager_a1, world.staff_a1, world.owner_b):
        with psycopg.connect(conninfo, autocommit=True) as connection:
            notices = _notices(connection)
            connection.execute(_blocks()["C"].replace(PLACEHOLDER, str(person.auth_user_id)))
        assert any(message.startswith("PASS") for message in notices), person.email


def test_positive_block_rejects_a_user_without_memberships(conninfo: str, world: World) -> None:
    with (
        psycopg.connect(conninfo, autocommit=True) as connection,
        pytest.raises(psycopg.errors.RaiseException) as info,
    ):
        connection.execute(_blocks()["C"].replace(PLACEHOLDER, str(world.no_access.auth_user_id)))
    assert "FAIL" in str(info.value)


def test_the_block_leaves_no_trace(conninfo: str, world: World) -> None:
    with psycopg.connect(conninfo, autocommit=True) as connection:
        before = connection.execute(
            "SELECT (SELECT count(*) FROM salonos.memberships), (SELECT count(*) FROM salonos.audit_logs), "
            "(SELECT count(*) FROM salonos.organizations)"
        ).fetchone()
        connection.execute(_blocks()["B"])
        connection.execute(_blocks()["C"].replace(PLACEHOLDER, str(world.owner_a.auth_user_id)))
        connection.execute(_blocks()["D"].replace(PLACEHOLDER, str(world.owner_a.auth_user_id)))
        after = connection.execute(
            "SELECT (SELECT count(*) FROM salonos.memberships), (SELECT count(*) FROM salonos.audit_logs), "
            "(SELECT count(*) FROM salonos.organizations)"
        ).fetchone()
        assert connection.execute("SELECT current_user").fetchone() != ("salonos_app",)
    assert before == after


@pytest.mark.parametrize("block", ["B", "C"])
def test_negative_control_the_script_detects_disabled_rls(
    conninfo: str, world: World, block: str
) -> None:
    """If RLS on branches were switched off, the verification must say FAIL (and we roll it back)."""
    sql = _blocks()[block]
    if block == "C":
        sql = sql.replace(PLACEHOLDER, str(world.owner_a.auth_user_id))
    with psycopg.connect(conninfo) as connection:
        connection.execute("ALTER TABLE salonos.branches DISABLE ROW LEVEL SECURITY")
        with pytest.raises(psycopg.errors.RaiseException) as info:
            connection.execute(sql)
        connection.rollback()
    assert "FAIL" in str(info.value)
    # RLS is back (the ALTER was rolled back).
    with psycopg.connect(conninfo, autocommit=True) as connection:
        enabled = connection.execute(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'salonos.branches'::regclass"
        ).fetchone()
    assert enabled == (True,)

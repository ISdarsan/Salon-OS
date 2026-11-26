"""Operator command line for the legacy role migration (D-02) and the retired-role rule. Synthetic data only."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app import cli
from app.db.session import Database
from tests.helpers import World
from tests.phase4_helpers import P4


@pytest.fixture
def slug(admin: Connection, world: World) -> str:
    return str(
        admin.execute(
            text("SELECT slug FROM salonos.organizations WHERE id = :o"), {"o": world.org_a}
        ).scalar_one()
    )


@pytest.fixture(autouse=True)
def _use_the_test_database(database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_database", lambda: database)


def counts(admin: Connection) -> tuple[int, int]:
    row = admin.execute(
        text("SELECT count(*), count(*) FILTER (WHERE status = 'active') FROM salonos.memberships")
    ).one()
    return int(row[0]), int(row[1])


def test_grant_role_refuses_retired_roles_but_still_grants_the_four_business_roles(
    database: Database, admin: Connection, world: World, slug: str
) -> None:
    with database.admin_connection() as connection, Session(connection) as session, session.begin():
        for retired in ("receptionist",):  # the Accountant is a current role again (Stage 3)
            with pytest.raises(SystemExit, match="retired"):
                cli._grant_role(session, slug, world.no_access.email, retired, None)
        code = session.execute(
            text("SELECT branch_code FROM salonos.branches WHERE id = :b"), {"b": world.branch_a1}
        ).scalar_one()
        cli._grant_role(session, slug, world.no_access.email, "staff", code)
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.memberships WHERE user_id = :u"),
            {"u": world.no_access.profile_id},
        ).scalar_one()
        == 1
    )


def test_the_dry_run_prints_every_legacy_membership_and_changes_nothing(
    admin: Connection, world: World, p4: P4, slug: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = counts(admin)
    assert cli._legacy_report(slug) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "nothing was changed" in out
    assert (
        "ORGANIZATION-WIDE" in out
    )  # the organization-wide Accountant is called out, never mapped on its own
    assert counts(admin) == before


def write_plan(tmp_path: Path, owner_email: str, mappings: list[dict[str, Any]]) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps({"confirmed_by_owner": owner_email, "mappings": mappings}), encoding="utf-8"
    )
    return path


def test_apply_needs_a_named_active_owner_and_per_person_confirmation(
    admin: Connection,
    world: World,
    p4: P4,
    slug: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rec = str(
        admin.execute(
            text(
                "SELECT m.id FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u AND r.key = 'receptionist'"
            ),
            {"u": p4.reception.profile_id},
        ).scalar_one()
    )
    before = counts(admin)
    with pytest.raises(SystemExit, match="active owner"):
        cli._legacy_apply(
            slug,
            write_plan(tmp_path, world.staff_a1.email, [{"membership_id": rec, "confirm": True}]),
        )
    with pytest.raises(SystemExit, match="active owner"):
        cli._legacy_apply(
            slug,
            write_plan(tmp_path, "nobody@example.test", [{"membership_id": rec, "confirm": True}]),
        )
    assert counts(admin) == before
    cli._legacy_apply(
        slug, write_plan(tmp_path, world.owner_a.email, [{"membership_id": rec, "confirm": False}])
    )
    assert (
        "not confirmed" in capsys.readouterr().out and counts(admin) == before
    )  # nothing without confirmation

    cli._legacy_apply(
        slug, write_plan(tmp_path, world.owner_a.email, [{"membership_id": rec, "confirm": True}])
    )
    # confirmed but the gained permissions were not accepted: nothing is converted (no automatic elevation)
    assert "not accepted the permissions" in capsys.readouterr().out and counts(admin) == before
    cli._legacy_apply(
        slug,
        write_plan(
            tmp_path,
            world.owner_a.email,
            [{"membership_id": rec, "confirm": True, "accept_added_permissions": True}],
        ),
    )
    assert "Applied 1 mapping" in capsys.readouterr().out
    after = admin.execute(
        text(
            "SELECT r.key, m.status FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE m.user_id = :u"
        ),
        {"u": p4.reception.profile_id},
    ).fetchall()
    assert {(k, s) for k, s in after} == {
        ("receptionist", "revoked"),  # kept, never deleted
        ("staff", "active"),
        ("addon_billing_desk", "active"),
        ("addon_booking_desk", "active"),
    }  # Staff plus add-ons, never Manager
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.audit_logs WHERE action = 'legacy.migration_applied'"
            )
        ).scalar_one()
        == 3
    )
    final = counts(admin)
    cli._legacy_apply(
        slug,
        write_plan(
            tmp_path,
            world.owner_a.email,
            [{"membership_id": rec, "confirm": True, "accept_added_permissions": True}],
        ),
    )
    assert counts(admin) == final  # idempotent

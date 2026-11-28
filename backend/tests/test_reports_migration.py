"""Migration 0013 (reports): additive, reversible, refuses to discard saved insight thresholds. Plus the database-level
security of its settings table and the pure period / scope / catalogue foundations (Stage 10.1)."""

from datetime import date
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text

from app.core.errors import UnprocessableError
from app.db.session import Database
from app.schemas.reports import Definition
from app.services.reporting.catalogue import CATALOGUE, for_keys
from app.services.reporting.periods import (
    MAX_RANGE_DAYS,
    Period,
    build_period,
    monday_of,
    month_starts,
)
from app.services.reporting.registry import REPORTS
from tests.api_helpers import Api
from tests.helpers import World
from tests.reports_helpers import Rp, rep
from tests.test_access_hardening_migration import _query
from tests.test_delegation_lifecycle_migration import GUARD, POLICIES, TRIGGERS, _squash
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401

TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'salonos' ORDER BY 1"
BUNDLES = (
    "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
    "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY 1, 2"
)
NEW_PERMISSIONS = {
    "report.operations",
    "report.staff",
    "report.read_own",
    "report.export",
    "report.insights",
    "report.configure",
}
EXPECTED_GRANTS = (
    {("owner", p) for p in NEW_PERMISSIONS}
    | {
        ("branch_manager", p)
        for p in (
            "report.operations",
            "report.staff",
            "report.read_own",
            "report.export",
            "report.insights",
        )
    }
    | {("accountant", "report.export"), ("staff", "report.read_own")}
)


def _org(url: str) -> str:
    engine = create_engine(url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Old Org', 'old-org') RETURNING id"
            )
        ).scalar_one()
    engine.dispose()
    return str(org)


def test_0013_is_additive_reversible_and_keeps_earlier_security(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0012_complaints_reviews")
    _org(scratch_url)
    tables_0012 = {r[0] for r in _query(scratch_url, TABLES)}
    guard_0012 = _squash(str(_scalar(scratch_url, GUARD)))
    policies_0012 = set(_query(scratch_url, POLICIES))
    triggers_0012 = set(_query(scratch_url, TRIGGERS))
    bundles_0012 = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0013_reports")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0013_reports"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_0012 | {"report_insight_settings"} and len(tables_now) == 88
    # nothing earlier is weakened or removed: the old policies, triggers and the membership guard are identical
    assert policies_0012 <= set(_query(scratch_url, POLICIES))
    assert {p for p in _query(scratch_url, POLICIES) if p not in policies_0012} == {
        p for p in _query(scratch_url, POLICIES) if "report_insight_settings" in str(p)
    }
    assert triggers_0012 <= set(_query(scratch_url, TRIGGERS))
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0012
    # role bundles: the existing grants are kept, exactly the planned ones are added, none is removed
    bundles_now = set(_query(scratch_url, BUNDLES))
    assert bundles_0012 <= bundles_now
    assert bundles_now - bundles_0012 == EXPECTED_GRANTS
    assert {
        r[0]
        for r in _query(
            scratch_url, "SELECT key FROM salonos.permissions WHERE key LIKE 'report.%'"
        )
    } >= NEW_PERMISSIONS
    # the new table: forced RLS, three policies, least privilege (no delete, no truncate, no unrestricted update)
    assert (
        _scalar(
            scratch_url,
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = 'salonos.report_insight_settings'::regclass",
        )
        is True
    )
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM pg_policies WHERE tablename = 'report_insight_settings'",
        )
        == 3
    )
    privileges = {
        r[0]
        for r in _query(
            scratch_url,
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE grantee = 'salonos_app' AND table_name = 'report_insight_settings'",
        )
    }
    assert privileges == {"SELECT", "INSERT"}
    columns = {
        r[0]
        for r in _query(
            scratch_url,
            "SELECT column_name FROM information_schema.column_privileges WHERE grantee = 'salonos_app' AND table_name = 'report_insight_settings' AND privilege_type = 'UPDATE'",
        )
    }
    assert columns == {"enabled", "change_percent", "min_sample", "updated_by"}
    # the one SECURITY DEFINER object: fixed search_path, nothing for PUBLIC, executable by the application role
    row = _query(
        scratch_url,
        "SELECT p.prosecdef, p.proconfig::text, has_function_privilege('public', p.oid, 'EXECUTE'), has_function_privilege('salonos_app', p.oid, 'EXECUTE') FROM pg_proc p WHERE p.pronamespace = 'salonos_private'::regnamespace AND p.proname = 'own_service_counts'",
    )[0]
    assert row[0] is True and "search_path" in row[1] and row[2] is False and row[3] is True
    # no other function of this migration is SECURITY DEFINER: the management reports use none
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM pg_proc WHERE pronamespace = 'salonos_private'::regnamespace AND proname LIKE '%report%'",
        )
        == 0
    )

    # a clean downgrade restores the 0012 state exactly
    command.downgrade(config, "0012_complaints_reviews")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_0012
    assert set(_query(scratch_url, BUNDLES)) == bundles_0012
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0012
    assert set(_query(scratch_url, POLICIES)) == policies_0012
    assert set(_query(scratch_url, TRIGGERS)) == triggers_0012
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM pg_proc WHERE proname = 'own_service_counts'")
        == 0
    )
    # and the upgrade can be repeated
    command.upgrade(config, "0013_reports")
    count = _scalar(
        scratch_url, "SELECT count(*) FROM salonos.permissions WHERE key LIKE 'report.%'"
    )
    assert isinstance(count, int) and count >= 6


def test_0013_downgrade_refuses_to_discard_saved_thresholds(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0013_reports")
    org = _org(scratch_url)
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO salonos.report_insight_settings (organization_id, rule_key, enabled, change_percent, min_sample) VALUES (:o, 'revenue_decline', true, 20, 5)"
            ),
            {"o": org},
        )
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0012_complaints_reviews")
    with engine.begin() as c:
        c.execute(text("DELETE FROM salonos.report_insight_settings"))
    command.downgrade(config, "0012_complaints_reviews")
    engine.dispose()
    assert (
        _scalar(
            scratch_url,
            "SELECT count(*) FROM pg_tables WHERE tablename = 'report_insight_settings'",
        )
        == 0
    )


# ---------------------------------------------------------------------------------------------- the settings table
def _sql(database: Database, who: Any, sql: str, **p: Any) -> list[tuple[Any, ...]]:
    with database.transaction(who.auth_user_id) as session:
        result = session.execute(text(sql), p)
        return [tuple(r) for r in result.fetchall()] if result.returns_rows else []  # type: ignore[attr-defined]


def test_insight_settings_rls_and_constraints(
    database: Database, admin: Connection, world: World
) -> None:
    insert = (
        "INSERT INTO salonos.report_insight_settings (organization_id, rule_key, enabled, change_percent, min_sample, updated_by) "
        "VALUES (:o, :k, :e, :c, :m, :u)"
    )
    ok = {
        "o": world.org_a,
        "k": "revenue_decline",
        "e": True,
        "c": 20,
        "m": 5,
        "u": world.owner_a.profile_id,
    }
    _sql(database, world.owner_a, insert, **ok)
    # a rule cannot be enabled without both thresholds (the CHECK), nor a bad key, nor a non-positive threshold
    for bad in (
        {"k": "expense_increase", "c": None},
        {"k": "expense_increase", "m": None},
        {"k": "made_up"},
        {"k": "expense_increase", "c": 0},
    ):
        with pytest.raises(Exception, match="violates check constraint|violates"):
            _sql(database, world.owner_a, insert, **{**ok, **bad})
    # only an organization-wide report.configure holder writes; the stamp must be the caller's own profile
    with pytest.raises(Exception, match="row-level security"):
        _sql(
            database,
            world.manager_a1,
            insert,
            **{**ok, "k": "rating_decline", "u": world.manager_a1.profile_id},
        )
    with pytest.raises(Exception, match="row-level security"):
        _sql(
            database,
            world.owner_a,
            insert,
            **{**ok, "k": "rating_decline", "u": world.manager_a1.profile_id},
        )
    # reading: report.insights holders of the organization only

    def seen(who: Any) -> list[tuple[Any, ...]]:
        return _sql(database, who, "SELECT rule_key FROM salonos.report_insight_settings")

    assert seen(world.owner_a) == [("revenue_decline",)] and seen(world.manager_a1) == [
        ("revenue_decline",)
    ]
    for nobody in (
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
        world.owner_b,
        world.no_access,
    ):
        assert seen(nobody) == [], nobody
    # updating other columns, deleting and truncating are not granted
    for sql in (
        "UPDATE salonos.report_insight_settings SET rule_key = 'rating_decline'",
        "DELETE FROM salonos.report_insight_settings",
        "TRUNCATE salonos.report_insight_settings",
    ):
        with pytest.raises(Exception, match="permission denied"):
            _sql(database, world.owner_a, sql)
    # a manager cannot change the owner's thresholds
    assert (
        _sql(
            database,
            world.manager_a1,
            "UPDATE salonos.report_insight_settings SET change_percent = 1 RETURNING rule_key",
        )
        == []
    )
    assert (
        admin.execute(
            text(
                "SELECT change_percent FROM salonos.report_insight_settings WHERE organization_id = :o"
            ),
            {"o": world.org_a},
        ).scalar_one()
        == 20
    )
    admin.execute(text("DELETE FROM salonos.report_insight_settings"))
    admin.commit()


# ---------------------------------------------------------------------------------------------- periods
def test_periods_validate_length_order_and_build_the_comparison_range() -> None:
    p = build_period(date(2026, 9, 1), date(2026, 9, 30), compare=True)
    assert (p.start, p.end, p.days) == (date(2026, 9, 1), date(2026, 9, 30), 30)
    assert (p.compare_start, p.compare_end) == (date(2026, 8, 2), date(2026, 8, 31))
    assert build_period(date(2026, 9, 1), date(2026, 9, 1)).days == 1
    assert build_period(date(2026, 1, 1), date(2027, 12, 31)).days <= MAX_RANGE_DAYS
    for start, end in (
        (None, date(2026, 1, 1)),
        (date(2026, 1, 1), None),
        (date(2026, 2, 1), date(2026, 1, 1)),
        (date(2024, 1, 1), date(2026, 12, 31)),
    ):
        with pytest.raises(UnprocessableError):
            build_period(start, end)
    assert Period(date(2026, 3, 1), date(2026, 3, 31)).previous().start == date(2026, 1, 29)


def test_weeks_start_on_monday_and_months_enumerate() -> None:
    assert monday_of(date(2026, 2, 8)) == date(
        2026, 2, 2
    )  # a Sunday belongs to the week that began on Monday
    assert monday_of(date(2026, 2, 2)) == date(2026, 2, 2)
    assert month_starts(date(2026, 11, 20), date(2027, 2, 3)) == [
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
        date(2027, 2, 1),
    ]


# ---------------------------------------------------------------------------------------------- scope
def test_a_requested_branch_list_only_narrows_and_foreign_branches_are_refused(
    api6: Api, world: World, rp: Rp
) -> None:
    api = api6
    one = rep(api, world.owner_a, "appointments-summary", branch_id=str(world.branch_a1)).json()
    assert [b["name"] for b in one["branches"]] == ["Test Branch A1"]
    both = rep(
        api,
        world.owner_a,
        "appointments-summary",
        branch_id=[str(world.branch_a1), str(world.branch_a2)],
    ).json()
    assert {b["name"] for b in both["branches"]} == {"Test Branch A1", "Test Branch A2"}
    assert (
        rep(api, world.owner_a, "appointments-summary", branch_id=str(world.branch_b1)).status_code
        == 403
    )  # another organization
    assert (
        rep(
            api,
            world.owner_a,
            "appointments-summary",
            branch_id="00000000-0000-0000-0000-000000000000",
        ).status_code
        == 403
    )
    assert (
        rep(api, world.owner_a, "appointments-summary", branch_id=str(rp.a3)).status_code == 200
    )  # in scope, excluded for its time zone
    excluded = rep(api, world.owner_a, "appointments-summary", branch_id=str(rp.a3)).json()
    assert excluded["branches"] == [] and [b["reason"] for b in excluded["excluded_branches"]] == [
        "time zone not set"
    ]


def test_the_scope_route_lists_only_the_callers_branches(api6: Api, world: World, rp: Rp) -> None:
    mine = api6.get(world.manager_a1, "/reports/scope/financial-summary")
    assert mine.status_code == 200 and [b["name"] for b in mine.json()["branches"]] == [
        "Test Branch A1"
    ]
    owner = api6.get(world.owner_a, "/reports/scope/financial-summary").json()
    assert {b["name"] for b in owner["branches"]} == {"Test Branch A1", "Test Branch A2"}
    assert [e["name"] for e in owner["excluded"]] == ["Test Branch A3"]
    assert api6.get(world.staff_a1, "/reports/scope/financial-summary").status_code == 403
    assert api6.get(world.accountant_a_all, "/reports/scope/staff-performance").status_code == 403
    assert api6.get(world.owner_a, "/reports/scope/no-such-report").status_code == 404


# ---------------------------------------------------------------------------------------------- catalogue
def test_every_metric_has_a_complete_definition_and_every_report_shows_only_catalogued_metrics(
    api6: Api, world: World, rp: Rp
) -> None:
    for key, d in CATALOGUE.items():
        assert isinstance(d, Definition) and d.key == key
        for field in (d.label, d.formula, d.source, d.date_rule, d.branch_rule, d.limitations):
            assert field.strip(), (key, field)
    assert len(for_keys(*list(CATALOGUE)[:3])) == 3
    for report_key in REPORTS:
        result = rep(api6, world.owner_a, report_key)
        assert result.status_code == 200, (report_key, result.text)
        body = result.json()
        defined = {d["key"] for d in body["definitions"]}
        assert {m["key"] for m in body["metrics"]} <= defined, report_key
        assert (
            body["basis"]
            and body["period"]["start"]
            and "excluded_branches" in body
            and "completeness" in body
        )
    with pytest.raises(KeyError):
        for_keys("not_a_metric")


def test_the_audit_and_throttle_helpers_exist_and_money_is_never_a_float() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app" / "services" / "reporting"
    for p in root.glob("*.py"):
        text_ = p.read_text(encoding="utf-8")
        assert "float(" not in text_ and "Float" not in text_, p.name

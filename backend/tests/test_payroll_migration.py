"""Migration 0010 (payroll, advances, expenses, front-desk role): additive, reversible, refuses to lose records.

The migration under test is upgraded to explicitly (not "head"): later migrations have their own tests.
"""

from alembic import command
from sqlalchemy import create_engine, text

from tests.test_access_hardening_migration import _query
from tests.test_delegation_lifecycle_migration import GUARD, POLICIES, TRIGGERS, _squash
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401

NEW_TABLES = {
    "finance_settings",
    "finance_branch_settings",
    "salary_structures",
    "payroll_runs",
    "payroll_lines",
    "payroll_adjustments",
    "salary_advances",
    "advance_recoveries",
    "expense_categories",
    "expenses",
}
TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'salonos' ORDER BY 1"
BUNDLES = (
    "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
    "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY 1, 2"
)


def test_0010_is_additive_reversible_and_keeps_earlier_security(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0009_delegation_lifecycle")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(text("INSERT INTO salonos.organizations (name, slug) VALUES ('M Org', 'm-org')"))
    engine.dispose()
    tables_0009 = {r[0] for r in _query(scratch_url, TABLES)}
    guard_0009 = _squash(str(_scalar(scratch_url, GUARD)))
    policies_0009 = set(_query(scratch_url, POLICIES))
    triggers_0009 = set(_query(scratch_url, TRIGGERS))
    bundles_0009 = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0010_payroll_expenses")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0010_payroll_expenses"
    )
    tables_now = {r[0] for r in _query(scratch_url, TABLES)}
    assert tables_now == tables_0009 | NEW_TABLES and len(tables_now) == 77
    assert _query(
        scratch_url,
        "SELECT count(*) FROM pg_class WHERE relnamespace = 'salonos'::regnamespace AND relkind = 'r' "
        "AND relname = ANY(:t) AND relrowsecurity AND relforcerowsecurity".replace(
            ":t", "ARRAY[" + ",".join(f"'{t}'" for t in NEW_TABLES) + "]"
        ),
    ) == [(10,)]
    # earlier security objects untouched; existing bundles only gain permissions; legacy roles not converted
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_0009
    assert policies_0009 <= set(_query(scratch_url, POLICIES))
    assert triggers_0009 <= set(_query(scratch_url, TRIGGERS))
    assert bundles_0009 <= set(_query(scratch_url, BUNDLES))
    # the existing organization got its settings and categories
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.expense_categories") == 8
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.finance_settings") == 1

    command.downgrade(config, "0009_delegation_lifecycle")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_0009
    assert set(_query(scratch_url, POLICIES)) == policies_0009
    assert set(_query(scratch_url, TRIGGERS)) == triggers_0009
    assert set(_query(scratch_url, BUNDLES)) == bundles_0009
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.roles WHERE key = 'front_desk'") == 0

    command.upgrade(config, "0010_payroll_expenses")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(text("SELECT id FROM salonos.organizations LIMIT 1")).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B', 'B') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        profile = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id) VALUES (gen_random_uuid()) RETURNING id"
            )
        ).scalar_one()
        cat = c.execute(
            text("SELECT id FROM salonos.expense_categories WHERE organization_id = :o LIMIT 1"),
            {"o": org},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, created_by) "
                "VALUES (:o, :b, :c, 'kept', 10, '2026-01-01', :p)"
            ),
            {"o": org, "b": branch, "c": cat, "p": profile},
        )
    engine.dispose()
    try:
        command.downgrade(config, "0009_delegation_lifecycle")
        raise AssertionError("the downgrade should refuse while expenses exist")
    except Exception as exc:  # noqa: BLE001
        assert "downgrade refused" in str(exc)
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.expenses") == 1

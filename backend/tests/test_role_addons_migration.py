"""Migration 0014 (technical permission add-ons): additive except for the three approved Manager permission rows,
reversible, refuses to discard add-on memberships, keeps every earlier guard, policy and trigger."""

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from tests.test_access_hardening_migration import _query
from tests.test_delegation_lifecycle_migration import GUARD, POLICIES, TRIGGERS, _squash
from tests.test_phase4_migration import _config, _scalar, scratch_url  # noqa: F401

TABLES = "SELECT tablename FROM pg_tables WHERE schemaname = 'salonos' ORDER BY 1"
BUNDLES = (
    "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
    "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY 1, 2"
)
ROLES_BEFORE = (
    "SELECT key, is_assignable, grantable_by_delegate, allows_org_wide, allows_branch_scoped "
    "FROM salonos.roles ORDER BY 1"
)
ROLES = (
    "SELECT key, is_assignable, grantable_by_delegate, allows_org_wide, allows_branch_scoped, addon_base_role "
    "FROM salonos.roles ORDER BY 1"
)

BILLING_DESK = {
    "invoice.create",
    "invoice.read",
    "payment.record",
    "discount.apply",
    "refund.approve",
    "membership.issue",
    "membership.read",
    "appointment.create",
    "appointment.read",
    "complaint.log",
    "complaint.read",
    "staff.read",
}
BOOKING_DESK = {
    "appointment.confirm",
    "appointment.cancel",
    "appointment.assign",
    "appointment.update",
    "schedule.read",
    "customer.link",
}
FINANCIAL_REPORTS = {"report.financial", "report.export", "cash.reconcile", "inventory.report"}
OVERRIDES = {"discount.override", "refund.override", "invoice.price_override"}
FORBIDDEN_PREFIXES = (
    "payroll.",
    "advance.",
    "expense.",
    "user.",
    "inventory.adjust",
    "invoice.cancel",
    "invoice.price_override",
)


def _bundle(rows: list[tuple[str, str]], key: str) -> set[str]:
    return {p for r, p in rows if r == key}


def test_0014_adds_exactly_the_approved_addons_and_removes_exactly_three_manager_rows(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0013_reports")
    tables_before = {r[0] for r in _query(scratch_url, TABLES)}
    guard_before = _squash(str(_scalar(scratch_url, GUARD)))
    policies_before = set(_query(scratch_url, POLICIES))
    triggers_before = set(_query(scratch_url, TRIGGERS))
    bundles_before = set(_query(scratch_url, BUNDLES))
    roles_before = set(_query(scratch_url, ROLES_BEFORE))

    command.upgrade(config, "0014_role_addons")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0014_role_addons"
    )
    # no table, policy or trigger is removed; no RLS policy is added or changed
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables_before
    assert set(_query(scratch_url, POLICIES)) == policies_before
    triggers_now = set(_query(scratch_url, TRIGGERS))
    assert triggers_before <= triggers_now
    assert {t[0] for t in triggers_now - triggers_before} == {
        "trg_memberships_lifecycle_guard_addon",
        "trg_memberships_lifecycle_cascade_addon",
    }
    # bundles: the only removals are the three owner-approved Manager rows; the only additions are the add-ons
    bundles_now = set(_query(scratch_url, BUNDLES))
    assert bundles_before - bundles_now == {("branch_manager", p) for p in OVERRIDES}
    added = bundles_now - bundles_before
    assert {r for r, _ in added} == {
        "addon_billing_desk",
        "addon_booking_desk",
        "addon_financial_reports",
    }
    rows = sorted(bundles_now)
    assert _bundle(rows, "addon_billing_desk") == BILLING_DESK
    assert _bundle(rows, "addon_booking_desk") == BOOKING_DESK
    assert _bundle(rows, "addon_financial_reports") == FINANCIAL_REPORTS
    # the Owner keeps the overrides; the four reporting permissions are STILL in the Manager bundle (staged rollout)
    assert _bundle(rows, "owner") >= OVERRIDES
    assert _bundle(rows, "branch_manager") >= FINANCIAL_REPORTS
    assert not OVERRIDES & _bundle(rows, "branch_manager")
    # no add-on can carry payroll, salary, advance, expense, user-administration, cancellation or override rights
    for key in ("addon_billing_desk", "addon_booking_desk", "addon_financial_reports"):
        assert not [
            p
            for p in _bundle(rows, key)
            if p.startswith(FORBIDDEN_PREFIXES) or p.endswith(".override")
        ]
    # roles: add-ons are branch-scoped, assignable by an Owner only, never delegate-grantable; front_desk is retired
    roles_now = set(_query(scratch_url, ROLES))
    new_roles = {r for r in roles_now if r[0].startswith("addon_")}
    assert new_roles == {
        ("addon_billing_desk", True, False, False, True, "staff"),
        ("addon_booking_desk", True, False, False, True, "staff"),
        ("addon_financial_reports", True, False, False, True, "branch_manager"),
    }
    changed = {
        r for r in {x[:-1] for x in roles_now} - roles_before if not r[0].startswith("addon_")
    }
    assert {r[0] for r in changed} == {"front_desk"}
    assert (
        next(r for r in changed if r[0] == "front_desk")[1] is False
    )  # retired from NEW assignment
    # the guard is the 0013 guard plus the documented cascade let-through, nothing removed
    guard_now = _squash(str(_scalar(scratch_url, GUARD)))
    assert "0014: the lifecycle cascade" not in guard_now  # comments are squashed away
    assert "pg_trigger_depth() > 1" in guard_now and "addon_base_role IS NOT NULL" in guard_now
    for rule in (
        "you cannot grant yourself access",
        "only an owner can change this kind of access",
        "the organization must keep at least one active owner",
    ):
        assert rule in guard_now

    # a clean downgrade restores 0013 exactly
    command.downgrade(config, "0013_reports")
    assert set(_query(scratch_url, BUNDLES)) == bundles_before
    assert not _query(
        scratch_url,
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'roles' AND column_name = 'addon_base_role'",
    )
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.roles WHERE key LIKE 'addon_%'") == 0
    assert (
        _scalar(scratch_url, "SELECT is_assignable FROM salonos.roles WHERE key = 'front_desk'")
        is True
    )
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard_before
    assert set(_query(scratch_url, POLICIES)) == policies_before
    assert set(_query(scratch_url, TRIGGERS)) == triggers_before
    # and the upgrade can be repeated
    command.upgrade(config, "0014_role_addons")


def test_0014_downgrade_refuses_while_addon_memberships_exist(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0014_role_addons")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Addon Org', 'addon-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code, city, timezone) "
                "VALUES (:o, 'B', 'B1', 'T', 'Asia/Kolkata') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        user = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id) VALUES (gen_random_uuid()) RETURNING id"
            )
        ).scalar_one()
        for role in ("staff", "addon_billing_desk"):
            c.execute(
                text(
                    "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
                    "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = :r"
                ),
                {"o": org, "b": branch, "u": user, "r": role},
            )
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0013_reports")
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE salonos.memberships SET status = 'revoked' WHERE role_id = "
                "(SELECT id FROM salonos.roles WHERE key = 'addon_billing_desk')"
            )
        )
    # a revoked add-on is still a membership record, so the downgrade keeps refusing: history is never discarded
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0013_reports")
    engine.dispose()


HR_ADDON = {
    "staff.read",
    "staff.contact.read",
    "attendance.read",
    "attendance.correct",
    "leave.read",
    "leave.approve",
    "payroll.read",
    "payroll.generate",
    "payroll.review",
    "advance.read",
    "report.staff",
}
ACCOUNTANT_ADDON = {
    "invoice.read",
    "cash.reconcile",
    "report.financial",
    "report.export",
    "inventory.read",
    "inventory.report",
    "expense.read",
    "payroll.read",
    "advance.read",
    "staff.read",
}
NEVER_IN_HR_OR_ACCOUNTANT = (
    "payment.",
    "refund.",
    "discount.",
    "invoice.create",
    "invoice.cancel",
    "invoice.price_override",
    "salary.",
    "staff.manage",
    "expense.approve",
    "expense.create",
    "expense.pay",
    "advance.approve",
    "advance.pay",
    "payroll.approve",
    "payroll.finalize",
    "payroll.pay",
    "complaint.",
    "review.",
    "inventory.adjust",
    "inventory.receive",
    "inventory.purchase",
    "audit.",
    "user.",
    "organization.",
    "branch.manage",
)


def test_0015_adds_exactly_the_hr_and_accountant_addons_and_nothing_else(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "0014_role_addons")
    tables = {r[0] for r in _query(scratch_url, TABLES)}
    policies = set(_query(scratch_url, POLICIES))
    triggers = set(_query(scratch_url, TRIGGERS))
    guard = _squash(str(_scalar(scratch_url, GUARD)))
    bundles = set(_query(scratch_url, BUNDLES))

    command.upgrade(config, "0015_hr_accountant_addons")
    assert {r[0] for r in _query(scratch_url, TABLES)} == tables
    assert set(_query(scratch_url, POLICIES)) == policies  # no RLS policy added or changed
    assert (
        set(_query(scratch_url, TRIGGERS)) == triggers
    )  # the 0014 lifecycle already covers every add-on
    assert _squash(str(_scalar(scratch_url, GUARD))) == guard
    now = set(_query(scratch_url, BUNDLES))
    assert bundles <= now  # nothing removed or changed
    added = now - bundles
    assert {r for r, _ in added} == {"addon_hr", "addon_accountant"}
    rows = sorted(now)
    assert _bundle(rows, "addon_hr") == HR_ADDON
    assert _bundle(rows, "addon_accountant") == ACCOUNTANT_ADDON
    for key in ("addon_hr", "addon_accountant"):
        assert not [p for p in _bundle(rows, key) if p.startswith(NEVER_IN_HR_OR_ACCOUNTANT)], key
    roles = {r[0]: r for r in _query(scratch_url, ROLES)}
    for key in ("addon_hr", "addon_accountant"):
        assert roles[key][1:] == (True, False, False, True, "staff"), key
    # the legacy Accountant bundle is untouched
    assert _bundle(rows, "accountant") == _bundle(sorted(bundles), "accountant")

    command.downgrade(config, "0014_role_addons")
    assert set(_query(scratch_url, BUNDLES)) == bundles
    command.upgrade(config, "head")


def test_0015_downgrade_refuses_while_hr_or_accountant_memberships_exist(
    scratch_url: str,  # noqa: F811
) -> None:
    config = _config(scratch_url)
    command.upgrade(config, "head")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Hr Org', 'hr-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code, city, timezone) "
                "VALUES (:o, 'B', 'B1', 'T', 'Asia/Kolkata') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        user = c.execute(
            text(
                "INSERT INTO salonos.user_profiles (auth_user_id) VALUES (gen_random_uuid()) RETURNING id"
            )
        ).scalar_one()
        for role in ("staff", "addon_hr"):
            c.execute(
                text(
                    "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
                    "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = :r"
                ),
                {"o": org, "b": branch, "u": user, "r": role},
            )
    with pytest.raises(Exception, match="downgrade refused"):
        command.downgrade(config, "0014_role_addons")
    engine.dispose()

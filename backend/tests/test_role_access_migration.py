"""Migration 0008 (role & access management) is additive, preserves legacy data and is reversible (scratch DBs only)."""

import re

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from tests.test_access_hardening_migration import (
    BUNDLES,
    MEMBERSHIPS,
    _fingerprint,
    _query,
    _seed,
)
from tests.test_phase4_migration import _config, _scalar, _tables, scratch_url  # noqa: F401

CUSTOMERS = "SELECT * FROM salonos.customers ORDER BY id"
STAFF = "SELECT * FROM salonos.staff_members ORDER BY id"
AUDIT = "SELECT id FROM salonos.audit_logs ORDER BY id"


def _squash(sql: str) -> str:
    """Whitespace-insensitive form: the downgrade re-creates the 0007 body with different indentation and comment layout only (statements identical)."""
    code = re.sub(r"--[^\n]*", "", sql)
    return " ".join(code.split())


def _policy(url: str, table: str, name: str) -> str:
    return str(
        _scalar(
            url,
            f"SELECT coalesce(qual, '') || coalesce(with_check, '') FROM pg_policies WHERE tablename = '{table}' AND policyname = '{name}'",
        )
    )


def test_0008_is_additive_preserves_legacy_memberships_and_is_reversible(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0007_access_hardening")
    _seed(scratch_url)  # all six legacy roles with memberships, a linked staff record and customer
    tables_before = _tables(scratch_url)
    snapshot = {
        "memberships": _fingerprint(scratch_url, MEMBERSHIPS),
        "customers": _fingerprint(scratch_url, CUSTOMERS),
        "staff": _fingerprint(scratch_url, STAFF),
        "audit": _fingerprint(scratch_url, AUDIT),
    }
    bundles_before = {(r[0], r[1]) for r in _query(scratch_url, BUNDLES)}
    names_before = {r[0]: r[1] for r in _query(scratch_url, "SELECT key, name FROM salonos.roles")}
    permissions_before = int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
    guard_sql = (
        "SELECT pg_get_functiondef('salonos_private.guard_membership_change()'::regprocedure)"
    )
    policies_sql = (
        "SELECT tablename, policyname, cmd, coalesce(qual, ''), coalesce(with_check, '') "
        "FROM pg_policies WHERE schemaname = 'salonos' ORDER BY 1, 2"
    )
    triggers_sql = (
        "SELECT tgname, tgrelid::regclass::text, tgenabled FROM pg_trigger WHERE NOT tgisinternal "
        "AND tgname LIKE 'trg_%' ORDER BY 1"
    )
    guard_0007 = str(_scalar(scratch_url, guard_sql))
    policies_0007 = _query(scratch_url, policies_sql)
    triggers_0007 = _query(scratch_url, triggers_sql)

    # ---- upgrade: no existing membership, customer, staff record or audit row changes
    command.upgrade(config, "0008_role_access_management")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0008_role_access_management"
    )
    for name, sql in (
        ("memberships", MEMBERSHIPS),
        ("customers", CUSTOMERS),
        ("staff", STAFF),
        ("audit", AUDIT),
    ):
        assert _fingerprint(scratch_url, sql) == snapshot[name], f"{name} changed"
    assert _tables(scratch_url) == tables_before | {"customer_branch_links"}
    assert _scalar(scratch_url, "SELECT count(*) FROM salonos.customer_branch_links") == 0
    # legacy roles are retired from NEW assignment, never deleted, and every legacy membership still exists and is active
    flags = {
        r[0]: (r[1], r[2])
        for r in _query(
            scratch_url, "SELECT key, is_assignable, grantable_by_delegate FROM salonos.roles"
        )
    }
    assert flags["receptionist"][0] is False and flags["accountant"][0] is False
    assert (
        flags["owner"] == (True, False)
        and flags["staff"] == (True, True)
        and flags["branch_manager"] == (True, False)
    )
    assert flags["delegate_staff_admin"] == (True, False)
    assert (
        _scalar(scratch_url, "SELECT count(*) FROM salonos.memberships WHERE status <> 'active'")
        == 0
    )
    # only the approved permission changes: two new permissions, Owner +2, Manager +1, delegation role, nothing else moves
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before + 2
    )
    added = {(r[0], r[1]) for r in _query(scratch_url, BUNDLES)} - bundles_before
    assert added == {
        ("owner", "user.manage_staff"), ("owner", "staff.contact.read"), ("branch_manager", "staff.contact.read"),
        ("delegate_staff_admin", "user.manage_staff"), ("delegate_staff_admin", "user.read"),
    }  # fmt: skip
    assert bundles_before <= {(r[0], r[1]) for r in _query(scratch_url, BUNDLES)}
    names_after = {r[0]: r[1] for r in _query(scratch_url, "SELECT key, name FROM salonos.roles")}
    assert (
        names_after["branch_manager"] == "Manager"
        and names_after["receptionist"] == names_before["receptionist"]
    )
    # S-1 protections are still installed
    triggers = {
        r[0]
        for r in _query(
            scratch_url,
            "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname LIKE 'trg_%'",
        )
    }
    assert {
        "trg_memberships_guard",
        "trg_memberships_audit",
        "trg_audit_logs_access_guard",
    } <= triggers
    # RLS stays enabled AND forced on the new table
    assert _query(
        scratch_url,
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = 'salonos.customer_branch_links'::regclass",
    ) == [(True, True)]
    assert "customer_in_my_branches" in _policy(scratch_url, "customers", "customers_select")

    # ---- downgrade: the 0007 definitions come back, nothing is lost
    command.downgrade(config, "0007_access_hardening")
    assert _tables(scratch_url) == tables_before
    assert {
        r[0]
        for r in _query(
            scratch_url,
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'roles' AND table_schema = 'salonos'",
        )
    }.isdisjoint({"is_assignable", "grantable_by_delegate"})
    assert (
        int(str(_scalar(scratch_url, "SELECT count(*) FROM salonos.permissions")))
        == permissions_before
    )
    assert {(r[0], r[1]) for r in _query(scratch_url, BUNDLES)} == bundles_before
    assert {
        r[0]: r[1] for r in _query(scratch_url, "SELECT key, name FROM salonos.roles")
    } == names_before
    assert "customer_in_my_branches" not in _policy(scratch_url, "customers", "customers_select")
    assert "customer_in_my_branches" not in str(
        _scalar(
            scratch_url,
            "SELECT pg_get_functiondef('salonos_private.guard_membership_change()'::regprocedure)",
        )
    )
    assert "retired" not in str(
        _scalar(
            scratch_url,
            "SELECT pg_get_functiondef('salonos_private.guard_membership_change()'::regprocedure)",
        )
    )
    assert (
        _fingerprint(scratch_url, MEMBERSHIPS) == snapshot["memberships"]
    )  # memberships untouched all the way
    # the S-1 guard body, every policy and every trigger are EXACTLY what 0007 installed
    assert _squash(str(_scalar(scratch_url, guard_sql))) == _squash(guard_0007)
    assert _query(scratch_url, policies_sql) == policies_0007
    assert _query(scratch_url, triggers_sql) == triggers_0007

    # ---- and it can be applied again
    command.upgrade(config, "0008_role_access_management")
    assert (
        _scalar(
            scratch_url, "SELECT count(*) FROM salonos.roles WHERE key = 'delegate_staff_admin'"
        )
        == 1
    )
    assert (
        _query(scratch_url, triggers_sql) == triggers_0007
    )  # S-1 triggers present and enabled again
    assert str(_scalar(scratch_url, guard_sql)) != guard_0007  # the extended guard is back


def test_the_downgrade_refuses_while_delegation_or_links_exist(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "head")
    _seed(scratch_url)
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(
            text("""
            INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id)
            SELECT m.organization_id, m.branch_id, m.user_id, (SELECT id FROM salonos.roles WHERE key = 'delegate_staff_admin')
            FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id WHERE r.key = 'branch_manager'
        """)
        )
    with pytest.raises(Exception, match="delegate_staff_admin"):
        command.downgrade(config, "0007_access_hardening")
    # the operator removes the delegation deliberately; then link data still blocks the downgrade until handled
    with engine.begin() as c:
        c.execute(
            text(
                "DELETE FROM salonos.memberships WHERE role_id = (SELECT id FROM salonos.roles WHERE key = 'delegate_staff_admin')"
            )
        )
        org, branch = c.execute(
            text("SELECT organization_id, id FROM salonos.branches LIMIT 1")
        ).one()
        customer = c.execute(text("SELECT id FROM salonos.customers LIMIT 1")).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"
            ),
            {"c": customer, "b": branch, "o": org},
        )
    with pytest.raises(Exception, match="customer_branch_links"):
        command.downgrade(config, "0007_access_hardening")
    engine.dispose()

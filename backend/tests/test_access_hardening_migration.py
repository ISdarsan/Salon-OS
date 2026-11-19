"""Migration 0007 (access hardening) is additive, changes no data and is reversible on a scratch database.

Never touches a hosted database. Existing Phase 1-6 data, roles, permission bundles and memberships (including the
legacy Receptionist and Accountant roles) must be identical before and after.
"""

import hashlib
import json
from typing import Any

from alembic import command
from sqlalchemy import create_engine, text

from tests.helpers import _grant, _person
from tests.test_phase4_migration import _config, _scalar, _tables, scratch_url  # noqa: F401

NEW_FUNCTIONS = {
    "guard_membership_change",
    "audit_membership_change",
    "guard_access_audit_insert",
}
NEW_TRIGGERS = {"trg_memberships_guard", "trg_memberships_audit", "trg_audit_logs_access_guard"}


def _query(url: str, sql: str) -> list[tuple[Any, ...]]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(sql)).fetchall()]
    finally:
        engine.dispose()


def _fingerprint(url: str, sql: str) -> str:
    return hashlib.sha256(json.dumps(_query(url, sql), default=str).encode()).hexdigest()


def _seed(url: str) -> None:
    """Existing data at 0006: a tenant with every one of the six current roles and linked staff/customer records."""
    engine = create_engine(url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Mig Org', 'mig-org') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B1', 'B1') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        for label, role, scope in (
            ("owner", "owner", None), ("manager", "branch_manager", branch), ("receptionist", "receptionist", branch),
            ("accountant", "accountant", None), ("staff", "staff", branch), ("customer", "customer", None),
        ):  # fmt: skip
            person = _person(c, f"mig_{label}")
            _grant(c, person, org, role, scope)
            if role == "staff":
                c.execute(
                    text(
                        "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) VALUES (:o, 'S', :p)"
                    ),
                    {"o": org, "p": person.profile_id},
                )
            if role == "customer":
                c.execute(
                    text(
                        "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) VALUES (:o, 'C', :p)"
                    ),
                    {"o": org, "p": person.profile_id},
                )
    engine.dispose()


MEMBERSHIPS = "SELECT id, organization_id, branch_id, user_id, role_id, status FROM salonos.memberships ORDER BY id"
ROLES = "SELECT key, name, allows_org_wide, allows_branch_scoped FROM salonos.roles ORDER BY key"
BUNDLES = (
    "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
    "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY 1, 2"
)
FUNCTIONS = "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'salonos_private'"
TRIGGERS = "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname LIKE 'trg_%'"


def test_0007_changes_no_data_and_is_reversible(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0006_inventory")
    _seed(scratch_url)
    tables_before = _tables(scratch_url)
    snapshot = {
        "memberships": _fingerprint(scratch_url, MEMBERSHIPS),
        "roles": _fingerprint(scratch_url, ROLES),
        "bundles": _fingerprint(scratch_url, BUNDLES),
        "customers": _fingerprint(scratch_url, "SELECT * FROM salonos.customers ORDER BY id"),
        "staff": _fingerprint(scratch_url, "SELECT * FROM salonos.staff_members ORDER BY id"),
        "audit": _fingerprint(scratch_url, "SELECT id FROM salonos.audit_logs ORDER BY id"),
    }
    functions_before = {r[0] for r in _query(scratch_url, FUNCTIONS)}
    triggers_before = {r[0] for r in _query(scratch_url, TRIGGERS)}
    assert not NEW_FUNCTIONS & functions_before and not NEW_TRIGGERS & triggers_before

    # ---- upgrade: nothing is migrated, nothing is added except the functions and triggers
    command.upgrade(config, "0007_access_hardening")
    assert (
        _scalar(scratch_url, "SELECT version_num FROM salonos_alembic.alembic_version")
        == "0007_access_hardening"
    )
    assert _tables(scratch_url) == tables_before  # no table added or removed
    for name in ("memberships", "roles", "bundles", "customers", "staff"):
        sql = {"memberships": MEMBERSHIPS, "roles": ROLES, "bundles": BUNDLES,
               "customers": "SELECT * FROM salonos.customers ORDER BY id",
               "staff": "SELECT * FROM salonos.staff_members ORDER BY id"}[name]  # fmt: skip
        assert _fingerprint(scratch_url, sql) == snapshot[name], f"{name} changed"
    assert (
        _fingerprint(scratch_url, "SELECT id FROM salonos.audit_logs ORDER BY id")
        == snapshot["audit"]
    )  # nothing backfilled
    assert {r[0] for r in _query(scratch_url, FUNCTIONS)} >= NEW_FUNCTIONS
    assert {r[0] for r in _query(scratch_url, TRIGGERS)} >= NEW_TRIGGERS
    # the six legacy roles (including Receptionist and Accountant) are untouched and still assignable
    assert {r[0] for r in _query(scratch_url, "SELECT key FROM salonos.roles")} >= {
        "owner", "branch_manager", "receptionist", "accountant", "staff", "customer",
    }  # fmt: skip

    # ---- a change after the upgrade is audited, then the migration is reversed
    _query(scratch_url, "SELECT 1")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE salonos.memberships SET status = 'suspended' WHERE role_id = (SELECT id FROM salonos.roles WHERE key = 'receptionist')"
            )
        )
    engine.dispose()
    assert (
        _scalar(
            scratch_url, "SELECT count(*) FROM salonos.audit_logs WHERE action = 'access.suspended'"
        )
        == 1
    )

    command.downgrade(config, "0006_inventory")
    assert not NEW_FUNCTIONS & {r[0] for r in _query(scratch_url, FUNCTIONS)}
    assert not NEW_TRIGGERS & {r[0] for r in _query(scratch_url, TRIGGERS)}
    assert _tables(scratch_url) == tables_before
    # the previous definitions are back, and the audit row written while 0007 was active is kept (audit is immutable)
    own_staff = str(
        _scalar(
            scratch_url,
            "SELECT pg_get_functiondef('salonos_private.is_own_staff(uuid, uuid)'::regprocedure)",
        )
    )
    assert "attendance.punch" not in own_staff
    policy = str(
        _scalar(
            scratch_url,
            "SELECT qual FROM pg_policies WHERE tablename = 'customers' AND policyname = 'customers_select'",
        )
    )
    assert "appointment.request" not in policy and "current_profile_id" in policy
    assert (
        _scalar(
            scratch_url, "SELECT count(*) FROM salonos.audit_logs WHERE action = 'access.suspended'"
        )
        == 1
    )
    assert (
        _fingerprint(scratch_url, BUNDLES) == snapshot["bundles"]
        and _fingerprint(scratch_url, ROLES) == snapshot["roles"]
    )

    # ---- and it can be applied again
    command.upgrade(config, "0007_access_hardening")
    assert {r[0] for r in _query(scratch_url, FUNCTIONS)} >= NEW_FUNCTIONS
    assert {r[0] for r in _query(scratch_url, TRIGGERS)} >= NEW_TRIGGERS

"""Role consolidation: technical permission add-ons, and Manager overrides moved to the Owner.

Revision ID: 0014_role_addons
Revises: 0013_reports
Create Date: 2026-11-29

Owner decisions (docs/requirements/OWNER_DECISIONS.md, T-93..T-100): the business has exactly three internal roles
(Owner, Manager, Staff) plus the separate Customer portal account. Front desk and accounting duties are granted as
narrow TECHNICAL ADD-ONS on top of a Staff or Manager membership, never as business roles.

Additive except for the three permission rows named below (an owner-approved removal):

  * `roles.addon_base_role` (nullable text): the key of the base role a membership of this role needs. NULL for every
    ordinary role. A role with a value is an add-on: branch-scoped only, Owner-assignable only (it is not delegate
    grantable), and valid only while the SAME person holds an ACTIVE base membership at the SAME branch.
  * Three add-on roles (rows, not code):
      addon_billing_desk      base Staff     12 permissions: billing, payments, discounts, refunds within the limits,
                                             memberships, appointment create/read, complaint log/read, staff.read
      addon_booking_desk      base Staff     6 permissions: appointment confirm/cancel/assign/update, schedule.read,
                                             customer.link
      addon_financial_reports base Manager   4 permissions: report.financial, report.export, cash.reconcile,
                                             inventory.report
    No add-on contains a payroll, salary, advance, expense, override, user-administration or cancellation permission.
  * Lifecycle (database-enforced, like the delegation of migration 0009): an add-on follows its base membership in the
    same transaction. Base suspended -> add-on suspended (marked `suspended_by_parent`); base reactivated -> only those
    come back; base revoked or changed -> add-on revoked. An add-on cannot be created or reactivated without an active
    base, cannot be organization-wide and cannot be moved to another person, branch or role.
  * `guard_membership_change` (replaced, every earlier rule kept): the lifecycle cascade of an add-on (trigger depth
    above 1, status-only change that matches the base membership's state) is let through, so a delegate who suspends a
    Staff member also suspends that member's add-ons although a delegate may never touch an add-on directly.
  * `front_desk` is retired from NEW assignment (`is_assignable = false`), like Receptionist and Accountant in 0008.
    Nothing is deleted: the role row, its permissions, its memberships and its history stay.
  * Manager loses `discount.override`, `refund.override` and `invoice.price_override` (the Owner keeps them), so the
    configured discount and refund limits apply to Managers and to Staff with billing access.

NOT done here, on purpose (owner decision 10): the four reporting permissions Managers hold today stay in the Manager
bundle. Removing them is a separate, explicit operator step (`python -m app.cli manager-reports-apply`) that refuses to
run until every active Manager holds `addon_financial_reports` at each branch.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0014_role_addons"
down_revision: str | None = "0013_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIV = "salonos_private"

ADDONS: dict[str, tuple[str, str, str, list[str]]] = {
    "addon_billing_desk": (
        "Billing desk access (add-on)",
        "staff",
        "Technical add-on to a Staff membership at one branch: billing, payments, discounts and refunds within the "
        "configured limits, memberships, appointment booking, complaint logging. No payroll, salary, expense, "
        "report or override access.",
        [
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
        ],
    ),
    "addon_booking_desk": (
        "Booking desk access (add-on)",
        "staff",
        "Technical add-on to a Staff membership at one branch: confirm, cancel, assign and change appointments, "
        "see the schedule, link customer accounts.",
        [
            "appointment.confirm",
            "appointment.cancel",
            "appointment.assign",
            "appointment.update",
            "schedule.read",
            "customer.link",
        ],
    ),
    "addon_financial_reports": (
        "Financial reports access (add-on)",
        "branch_manager",
        "Technical add-on to a Manager membership at one branch: financial reports, report export, cash "
        "reconciliation and inventory value reports.",
        ["report.financial", "report.export", "cash.reconcile", "inventory.report"],
    ),
}
MANAGER_OVERRIDES = ["discount.override", "refund.override", "invoice.price_override"]


def _x(sql: str) -> None:
    op.execute(sql)


def _guard_0008() -> str:
    """The deployed `guard_membership_change` body (0008, extended) read from the historical migration, unchanged."""
    path = Path(__file__).with_name("2026_11_23_1000-0008_role_access_management.py")
    spec = importlib.util.spec_from_file_location("_migration_0008_readonly", path)
    assert spec is not None and spec.loader is not None  # noqa: S101
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module._guard_sql(True))


_BYPASS_ANCHOR = """        BEGIN
            IF v_operator THEN"""

_BYPASS = f"""        BEGIN
            -- 0014: the lifecycle cascade of a permission add-on. Only a status change made INSIDE another trigger
            -- (depth above 1) on an add-on membership, that matches the state of its base membership, is let through:
            -- a delegate who suspends a Staff member also suspends that member's add-ons, yet a delegate can never
            -- touch an add-on directly (that case is depth 1 and falls through to the rules below).
            IF pg_trigger_depth() > 1 AND TG_OP = 'UPDATE'
               AND NEW.role_id = OLD.role_id AND NEW.user_id = OLD.user_id
               AND NEW.organization_id = OLD.organization_id AND NEW.branch_id IS NOT DISTINCT FROM OLD.branch_id
               AND NEW.branch_id IS NOT NULL
               AND EXISTS (SELECT 1 FROM salonos.roles ar WHERE ar.id = NEW.role_id AND ar.addon_base_role IS NOT NULL)
               AND (
                    (NEW.status IN ('suspended', 'revoked') AND OLD.status <> NEW.status
                     AND NOT {PRIV}.addon_parent_active(NEW.organization_id, NEW.user_id, NEW.branch_id,
                         (SELECT ar.addon_base_role FROM salonos.roles ar WHERE ar.id = NEW.role_id)))
                 OR (NEW.status = 'active' AND OLD.status = 'suspended' AND OLD.suspended_by_parent
                     AND {PRIV}.addon_parent_active(NEW.organization_id, NEW.user_id, NEW.branch_id,
                         (SELECT ar.addon_base_role FROM salonos.roles ar WHERE ar.id = NEW.role_id)))
               ) THEN
                RETURN NEW;
            END IF;
            IF v_operator THEN"""


def _guard_with_bypass() -> str:
    sql = _guard_0008()
    assert sql.count(_BYPASS_ANCHOR) == 1, "the 0008 guard changed shape; review the 0014 bypass"  # noqa: S101
    return sql.replace(_BYPASS_ANCHOR, _BYPASS)


def upgrade() -> None:
    # ------------------------------------------------------------------ the add-on marker on roles
    _x("ALTER TABLE salonos.roles ADD COLUMN addon_base_role varchar(60)")

    # ------------------------------------------------------------------ the three add-on roles and their permissions
    for key, (name, base, description, permissions) in ADDONS.items():
        _x(f"""
            INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped,
                                       is_assignable, grantable_by_delegate, addon_base_role)
            VALUES ('{key}', '{name}', '{description.replace("'", "''")}', false, true, true, false, '{base}')
        """)
        for permission in permissions:
            _x(f"""
                INSERT INTO salonos.role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = '{key}' AND p.key = '{permission}'
            """)

    # ------------------------------------------------------------------ lifecycle functions
    _x(f"""
        CREATE FUNCTION {PRIV}.addon_parent_active(p_org uuid, p_user uuid, p_branch uuid, p_base text)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT 1 FROM salonos.memberships m
                JOIN salonos.roles r ON r.id = m.role_id AND r.key = p_base
                WHERE m.organization_id = p_org AND m.user_id = p_user AND m.branch_id = p_branch
                  AND m.status = 'active')
        $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.addon_parent_active(uuid, uuid, uuid, text) FROM PUBLIC")

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_addon_membership() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_new_base text;
            v_old_base text;
        BEGIN
            SELECT r.addon_base_role INTO v_new_base FROM salonos.roles r WHERE r.id = NEW.role_id;
            IF TG_OP = 'UPDATE' THEN
                SELECT r.addon_base_role INTO v_old_base FROM salonos.roles r WHERE r.id = OLD.role_id;
                IF (v_old_base IS NOT NULL OR v_new_base IS NOT NULL)
                   AND (NEW.role_id <> OLD.role_id OR NEW.user_id <> OLD.user_id
                        OR NEW.organization_id <> OLD.organization_id
                        OR NEW.branch_id IS DISTINCT FROM OLD.branch_id) THEN
                    RAISE EXCEPTION 'an add-on cannot be moved to another person, branch or role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            IF v_new_base IS NOT NULL THEN
                IF NEW.branch_id IS NULL THEN
                    RAISE EXCEPTION 'an add-on is limited to one branch' USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.status = 'active' AND (TG_OP = 'INSERT' OR OLD.status <> 'active') THEN
                    IF NOT {PRIV}.addon_parent_active(NEW.organization_id, NEW.user_id, NEW.branch_id, v_new_base) THEN
                        RAISE EXCEPTION 'an add-on needs an active % access in the same branch', v_new_base
                            USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.guard_addon_membership() FROM PUBLIC")
    # The name sorts after trg_memberships_lifecycle_guard (0009) and trg_memberships_guard (0007), so those decide first.
    _x(f"""
        CREATE TRIGGER trg_memberships_lifecycle_guard_addon
        BEFORE INSERT OR UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_addon_membership()
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.cascade_addon_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_old_role text;
        BEGIN
            SELECT r.key INTO v_old_role FROM salonos.roles r WHERE r.id = OLD.role_id;
            IF OLD.branch_id IS NULL OR EXISTS (
                SELECT 1 FROM salonos.roles r WHERE r.id = OLD.role_id AND r.addon_base_role IS NOT NULL) THEN
                RETURN NULL;
            END IF;
            IF NEW.status = 'revoked' OR NEW.role_id <> OLD.role_id OR NEW.user_id <> OLD.user_id
               OR NEW.organization_id <> OLD.organization_id OR NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN
                UPDATE salonos.memberships d SET status = 'revoked', suspended_by_parent = false
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.addon_base_role = v_old_role AND d.status <> 'revoked'
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            ELSIF NEW.status = 'suspended' AND OLD.status <> 'suspended' THEN
                UPDATE salonos.memberships d SET status = 'suspended', suspended_by_parent = true
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.addon_base_role = v_old_role AND d.status = 'active'
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            ELSIF NEW.status = 'active' AND OLD.status = 'suspended' THEN
                UPDATE salonos.memberships d SET status = 'active', suspended_by_parent = false
                FROM salonos.roles dr
                WHERE dr.id = d.role_id AND dr.addon_base_role = v_old_role AND d.status = 'suspended'
                  AND d.suspended_by_parent
                  AND d.organization_id = OLD.organization_id AND d.user_id = OLD.user_id
                  AND d.branch_id = OLD.branch_id;
            END IF;
            RETURN NULL;
        END $$
    """)
    _x(f"REVOKE ALL ON FUNCTION {PRIV}.cascade_addon_lifecycle() FROM PUBLIC")
    _x(f"""
        CREATE TRIGGER trg_memberships_lifecycle_cascade_addon
        AFTER UPDATE ON salonos.memberships
        FOR EACH ROW EXECUTE FUNCTION {PRIV}.cascade_addon_lifecycle()
    """)

    # ------------------------------------------------------------------ the S-1 guard, with the cascade let through
    _x(_guard_with_bypass())

    # ------------------------------------------------------------------ retirement and the Manager overrides
    _x("UPDATE salonos.roles SET is_assignable = false WHERE key = 'front_desk'")
    keys = ", ".join(f"'{p}'" for p in MANAGER_OVERRIDES)
    _x(f"""
        DELETE FROM salonos.role_permissions
        WHERE role_id = (SELECT id FROM salonos.roles WHERE key = 'branch_manager')
          AND permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))
    """)


def downgrade() -> None:
    # Refuses while any add-on membership exists: dropping the roles would destroy the record of who held what.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                       WHERE r.addon_base_role IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: add-on memberships exist';
            END IF;
        END $$
    """)
    keys = ", ".join(f"'{p}'" for p in MANAGER_OVERRIDES)
    _x(f"""
        INSERT INTO salonos.role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
        WHERE r.key = 'branch_manager' AND p.key IN ({keys})
        ON CONFLICT DO NOTHING
    """)
    _x("UPDATE salonos.roles SET is_assignable = true WHERE key = 'front_desk'")
    _x(_guard_0008())
    _x("DROP TRIGGER trg_memberships_lifecycle_cascade_addon ON salonos.memberships")
    _x(f"DROP FUNCTION {PRIV}.cascade_addon_lifecycle()")
    _x("DROP TRIGGER trg_memberships_lifecycle_guard_addon ON salonos.memberships")
    _x(f"DROP FUNCTION {PRIV}.guard_addon_membership()")
    _x(f"DROP FUNCTION {PRIV}.addon_parent_active(uuid, uuid, uuid, text)")
    keys = ", ".join(f"'{k}'" for k in ADDONS)
    _x(
        f"DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.roles WHERE key IN ({keys})")
    _x("ALTER TABLE salonos.roles DROP COLUMN addon_base_role")

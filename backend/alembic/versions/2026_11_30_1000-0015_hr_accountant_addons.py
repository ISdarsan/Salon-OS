"""HR and Accountant profiles, delivered as technical permission add-ons on a Staff membership.

Revision ID: 0015_hr_accountant_addons
Revises: 0014_role_addons
Create Date: 2026-11-30

The client confirmed that HR and Accountant are required (owner decisions T-101..T-105). They are delivered with the
existing add-on architecture of migration 0014 (no second authorization system, no RLS policy or permission function
changed): two add-on roles that need an ACTIVE Staff membership at the SAME branch, are branch-scoped only, are
assigned by an Owner only and end with the base membership. Purely additive: two role rows and their permission
rows. Nothing is removed, converted or granted to anybody.

  addon_hr          (11) staff.read, staff.contact.read, attendance.read, attendance.correct, leave.read,
                         leave.approve, payroll.read, payroll.generate, payroll.review, advance.read, report.staff
  addon_accountant  (10) invoice.read, cash.reconcile, report.financial, report.export, inventory.read,
                         inventory.report, expense.read, payroll.read, advance.read, staff.read

Deliberately NOT included (safe minimum; each is a documented open decision for the client): staff.manage and
salary.manage (employee records, branch assignments and salary structures are Owner-only today), expense.approve (the
existing rule: Owner and Manager), any payment, refund, billing-write, discount or override permission, complaint and
review permissions, inventory write permissions, audit.read, user administration, and every organization-wide
permission. The legacy Accountant role is left exactly as it is (it is not converted by this migration or by the legacy
tool).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_hr_accountant_addons"
down_revision: str | None = "0014_role_addons"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ADDONS: dict[str, tuple[str, str, list[str]]] = {
    "addon_hr": (
        "HR access (add-on)",
        "Technical add-on to a Staff membership at one branch: staff contact details, attendance and leave records "
        "and approvals, payroll preparation and review, salary advance records and the staff reports. No customer "
        "billing, refunds, inventory, complaints, financial reports or administration.",
        [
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
        ],
    ),
    "addon_accountant": (
        "Accountant access (add-on)",
        "Technical add-on to a Staff membership at one branch: read-only financial access (invoices, financial "
        "reports and exports, cash reconciliation, expenses, payroll and advance records, inventory value reports). "
        "No payments, refunds, approvals, staff performance, complaints or administration.",
        [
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
        ],
    ),
}


def _x(sql: str) -> None:
    op.execute(sql)


def upgrade() -> None:
    for key, (name, description, permissions) in ADDONS.items():
        _x(f"""
            INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped,
                                       is_assignable, grantable_by_delegate, addon_base_role)
            VALUES ('{key}', '{name}', '{description.replace("'", "''")}', false, true, true, false, 'staff')
        """)
        for permission in permissions:
            _x(f"""
                INSERT INTO salonos.role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
                WHERE r.key = '{key}' AND p.key = '{permission}'
            """)


def downgrade() -> None:
    # Refuses while any membership of these add-ons exists (even revoked): the record of who held what is kept.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                       WHERE r.key IN ('addon_hr', 'addon_accountant')) THEN
                RAISE EXCEPTION 'downgrade refused: HR or Accountant add-on memberships exist';
            END IF;
        END $$
    """)
    keys = ", ".join(f"'{k}'" for k in ADDONS)
    _x(
        f"DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.roles WHERE key IN ({keys})")

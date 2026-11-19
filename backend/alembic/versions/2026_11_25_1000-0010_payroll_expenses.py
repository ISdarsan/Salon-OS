"""Phase 8: payroll, salary advances, expenses, financial settings and the front-desk role.

Revision ID: 0010_payroll_expenses
Revises: 0009_delegation_lifecycle
Create Date: 2026-11-25

Additive only: ten new tables, one new column (`leave_types.is_paid`), nineteen permissions, one new role
(`front_desk`, "Receptionist (front desk)"), helper functions and triggers. No existing row, role bundle or
membership is changed except that permissions are ADDED to existing roles (listed in ROLE_GRANTS below); legacy
Receptionist and Accountant memberships are not converted.

Business rules enforced in the database (the services enforce them too):
  * every table is organization-scoped with composite foreign keys; RLS enabled and FORCED;
  * payroll runs follow DRAFT -> REVIEWED -> APPROVED -> FINALIZED -> PAID (a rejection returns REVIEWED/APPROVED to
    DRAFT); each transition needs its permission at the run's branch; FINALIZED/PAID runs and their lines are
    immutable (corrections are `payroll_adjustments` rows);
  * one included payroll line per employee and month across the organization (no duplicate payroll);
  * advances: REQUESTED -> APPROVED -> PAID -> PARTIALLY_RECOVERED -> RECOVERED (or REJECTED / CANCELLED); recovery can
    never exceed what was actually paid, and a payroll line recovers an advance at most once;
  * expenses: DRAFT -> SUBMITTED -> APPROVED -> PAID (or REJECTED / CANCELLED); approval needs `expense.approve`
    within the effective manager limit (branch override, else organization) or `expense.approve_any`; nobody
    approves their own expense unless the organization allows it; only drafts can be edited;
  * salary structures of one employee never overlap in time;
  * every new organization gets its financial settings row and the eight default expense categories.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_payroll_expenses"
down_revision: str | None = "0009_delegation_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "salonos_app"
PRIV = "salonos_private"

NEW_PERMISSIONS = [
    ("payroll.read", "View payroll runs, lines and payroll reports of a branch"),
    ("payroll.read_own", "View your own finalized payroll records"),
    ("salary.manage", "Create and end salary structures of employees at a branch"),
    ("payroll.generate", "Generate and regenerate draft payroll for a branch"),
    ("payroll.review", "Submit a draft payroll for approval"),
    ("payroll.approve", "Approve or reject a submitted payroll"),
    ("payroll.finalize", "Finalize an approved payroll, record advance recoveries and adjustments"),
    ("payroll.pay", "Record the payment of a finalized payroll"),
    ("advance.request", "Request a salary advance for yourself"),
    ("advance.read", "View salary advances of a branch"),
    ("advance.approve", "Approve or reject salary advance requests"),
    ("advance.pay", "Record the payment of an approved salary advance"),
    ("expense.create", "Create, edit and submit your own expenses at a branch"),
    ("expense.read", "View the expenses of a branch"),
    ("expense.approve", "Approve or reject expenses within the manager approval limit"),
    ("expense.approve_any", "Approve or reject expenses of any amount"),
    ("expense.pay", "Record the payment of an approved expense"),
    ("expense.category.manage", "Create, rename, activate and deactivate expense categories"),
    (
        "finance.configure",
        "Configure payroll date, salary divisor, expense, discount and refund limits",
    ),
]
_ALL = [p[0] for p in NEW_PERMISSIONS]
ROLE_GRANTS = {
    "owner": _ALL,
    # Managers run their branch: prepare and submit payroll, decide and pay advances, record, approve (within the
    # limit) and pay expenses. Salary amounts, payroll approval/finalization and settings stay with the Owner.
    "branch_manager": [
        "payroll.read",
        "payroll.read_own",
        "payroll.generate",
        "payroll.review",
        "advance.request",
        "advance.read",
        "advance.approve",
        "advance.pay",
        "expense.create",
        "expense.read",
        "expense.approve",
        "expense.pay",
    ],
    # Employees: their own payroll and their own advance requests only.
    "staff": ["payroll.read_own", "advance.request"],
    # Legacy (retired) Accountant: read-only finance for the scope of the existing membership.
    "accountant": ["payroll.read", "advance.read", "expense.read"],
}
FRONT_DESK = "front_desk"
FRONT_DESK_PERMISSIONS = [
    "organization.read",
    "branch.read",
    "catalogue.read",
    "notification.read",
    "staff.read",
    "appointment.read",
    "appointment.create",
    "invoice.read",
    "invoice.create",
    "payment.record",
    "discount.apply",
    "refund.approve",
    "membership.read",
    "membership.issue",
]

TABLES = [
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
]
TIMESTAMPED = [
    "finance_settings",
    "finance_branch_settings",
    "salary_structures",
    "payroll_runs",
    "payroll_lines",
    "salary_advances",
    "expense_categories",
    "expenses",
]
UPDATE_COLUMNS = {
    "finance_settings": "payroll_processing_day, salary_divisor, manager_expense_limit, allow_self_approval, advance_limit_percent, updated_by",
    "finance_branch_settings": "payroll_processing_day, manager_expense_limit, discount_limit_percent, refund_limit_amount, updated_by",
    "salary_structures": "effective_to, status, notes, updated_by",
    "payroll_runs": (
        "status, processing_date, salary_divisor, employee_count, gross_total, unpaid_deduction_total, "
        "advance_recovery_total, net_total, generated_by, generated_at, reviewed_by, reviewed_at, approved_by, "
        "approved_at, rejected_by, rejected_at, rejection_reason, finalized_by, finalized_at, paid_by, paid_at, "
        "payment_date, payment_method, payment_reference"
    ),
    "payroll_lines": (
        "status, monthly_salary, period_days, employed_days, paid_leave_days, unpaid_leave_days, absence_days, "
        "half_days, gross_earnings, unpaid_deduction, advance_recovery, other_earnings, other_deductions, "
        "net_payable, breakdown"
    ),
    "salary_advances": (
        "amount_approved, status, decided_by, decided_at, rejection_reason, paid_amount, paid_by, paid_at, "
        "payment_date, payment_method, payment_reference, recovered_amount, cancelled_by, cancelled_at, notes"
    ),
    "expense_categories": "name, description, is_active",
    "expenses": (
        "category_id, title, description, amount, expense_date, payee, payment_method, reference_number, "
        "receipt_reference, notes, status, submitted_at, decided_by, decided_at, approval_basis, rejection_reason, "
        "paid_by, paid_at, payment_date, payment_reference, cancelled_by, cancelled_at"
    ),
}
DEFAULT_CATEGORIES = [
    ("Rent and Maintenance", "Premises rent, maintenance and repairs of the premises"),
    ("Electricity and Water", "Utility bills"),
    ("Staff-related Expenses", "Staff welfare, uniforms, refreshments and similar (not salaries)"),
    ("Salon Supplies", "Consumables and supplies used in the salon"),
    ("Product Purchases", "Products bought outside the purchasing module"),
    ("Marketing and Advertising", "Promotions, advertising and marketing material"),
    ("Equipment and Repairs", "Equipment purchases and repairs"),
    ("Miscellaneous Expenses", "Anything that fits no other category"),
]
FUNCTIONS = [
    "fin_own_staff(uuid, uuid)",
    "payroll_run_published(uuid)",
    "effective_expense_limit(uuid, uuid)",
    "own_current_salary(uuid, uuid, date)",
    "seed_organization_finance()",
    "guard_salary_structure()",
    "guard_payroll_run()",
    "guard_payroll_line()",
    "guard_salary_advance()",
    "guard_expense()",
]


def _x(sql: str) -> None:
    op.execute(sql)


def _policy(table: str, op_name: str, using: str | None = None, check: str | None = None) -> None:
    clause = f"FOR {op_name.upper()} TO {APP_ROLE}"
    if using:
        clause += f" USING ({using})"
    if check:
        clause += f" WITH CHECK ({check})"
    _x(f"CREATE POLICY {table}_{op_name} ON salonos.{table} {clause}")


def _create_tables() -> None:
    op.create_table(
        "expense_categories",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name=op.f("ck_expense_categories_name")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_expense_categories_created_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_expense_categories_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expense_categories")),
        sa.UniqueConstraint("organization_id", "id", name="uq_expense_categories_org_id"),
        schema="salonos",
    )
    op.create_table(
        "finance_settings",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("payroll_processing_day", sa.SmallInteger(), nullable=True),
        sa.Column(
            "salary_divisor", sa.String(length=20), server_default="calendar_days", nullable=False
        ),
        sa.Column(
            "manager_expense_limit",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("5000.00"),
            nullable=True,
        ),
        sa.Column(
            "allow_self_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("advance_limit_percent", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "salary_divisor IN ('calendar_days', 'fixed_30')",
            name=op.f("ck_finance_settings_divisor"),
        ),
        sa.CheckConstraint(
            "advance_limit_percent IS NULL OR advance_limit_percent BETWEEN 0 AND 100",
            name=op.f("ck_finance_settings_advance_limit"),
        ),
        sa.CheckConstraint(
            "manager_expense_limit IS NULL OR manager_expense_limit >= 0",
            name=op.f("ck_finance_settings_expense_limit"),
        ),
        sa.CheckConstraint(
            "payroll_processing_day IS NULL OR payroll_processing_day BETWEEN 1 AND 28",
            name=op.f("ck_finance_settings_processing_day"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_finance_settings_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_finance_settings_updated_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("organization_id", name=op.f("pk_finance_settings")),
        schema="salonos",
    )
    op.create_table(
        "expenses",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("category_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("payee", sa.String(length=200), nullable=True),
        sa.Column("payment_method", sa.String(length=20), nullable=True),
        sa.Column("reference_number", sa.String(length=120), nullable=True),
        sa.Column("receipt_reference", sa.String(length=300), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="DRAFT", nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_basis", sa.String(length=20), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("paid_by", sa.UUID(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("payment_reference", sa.String(length=120), nullable=True),
        sa.Column("cancelled_by", sa.UUID(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "payment_method IS NULL OR payment_method IN ('cash', 'upi', 'card', 'bank_transfer', 'cheque', 'other')",
            name=op.f("ck_expenses_method"),
        ),
        sa.CheckConstraint(
            "status <> 'PAID' OR paid_at IS NOT NULL", name=op.f("ck_expenses_paid")
        ),
        sa.CheckConstraint(
            "status <> 'REJECTED' OR length(btrim(coalesce(rejection_reason, ''))) >= 3",
            name=op.f("ck_expenses_rejection"),
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'CANCELLED', 'PAID')",
            name=op.f("ck_expenses_status"),
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_expenses_amount")),
        sa.CheckConstraint("length(btrim(title)) > 0", name=op.f("ck_expenses_title")),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_expenses_cancelled_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_expenses_created_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_expenses_decided_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_expenses_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "category_id"],
            ["salonos.expense_categories.organization_id", "salonos.expense_categories.id"],
            name="fk_expenses_org_category_id_expense_categories",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_expenses_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["paid_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_expenses_paid_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expenses")),
        sa.UniqueConstraint("organization_id", "id", name="uq_expenses_org_id"),
        schema="salonos",
    )
    op.create_index(
        "ix_expenses_branch_date",
        "expenses",
        ["organization_id", "branch_id", "expense_date"],
        unique=False,
        schema="salonos",
    )
    op.create_index(
        "ix_expenses_status",
        "expenses",
        ["organization_id", "status"],
        unique=False,
        schema="salonos",
    )
    op.create_table(
        "finance_branch_settings",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("payroll_processing_day", sa.SmallInteger(), nullable=True),
        sa.Column("manager_expense_limit", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("discount_limit_percent", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("refund_limit_amount", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "discount_limit_percent IS NULL OR discount_limit_percent BETWEEN 0 AND 100",
            name=op.f("ck_finance_branch_settings_discount_limit"),
        ),
        sa.CheckConstraint(
            "manager_expense_limit IS NULL OR manager_expense_limit >= 0",
            name=op.f("ck_finance_branch_settings_expense_limit"),
        ),
        sa.CheckConstraint(
            "payroll_processing_day IS NULL OR payroll_processing_day BETWEEN 1 AND 28",
            name=op.f("ck_finance_branch_settings_processing_day"),
        ),
        sa.CheckConstraint(
            "refund_limit_amount IS NULL OR refund_limit_amount >= 0",
            name=op.f("ck_finance_branch_settings_refund_limit"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_finance_branch_settings_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_finance_branch_settings_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_finance_branch_settings_updated_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("organization_id", "branch_id", name="pk_finance_branch_settings"),
        schema="salonos",
    )
    op.create_table(
        "payroll_runs",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="DRAFT", nullable=False),
        sa.Column("salary_divisor", sa.String(length=20), nullable=False),
        sa.Column("processing_date", sa.Date(), nullable=True),
        sa.Column("employee_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "gross_total", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False
        ),
        sa.Column(
            "unpaid_deduction_total",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "advance_recovery_total",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "net_total", sa.Numeric(precision=14, scale=2), server_default="0", nullable=False
        ),
        sa.Column("generated_by", sa.UUID(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reviewed_by", sa.UUID(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.UUID(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("finalized_by", sa.UUID(), nullable=True),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_by", sa.UUID(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("payment_method", sa.String(length=20), nullable=True),
        sa.Column("payment_reference", sa.String(length=120), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "payment_method IS NULL OR payment_method IN ('cash', 'upi', 'card', 'bank_transfer', 'cheque', 'other')",
            name=op.f("ck_payroll_runs_method"),
        ),
        sa.CheckConstraint(
            "salary_divisor IN ('calendar_days', 'fixed_30')", name=op.f("ck_payroll_runs_divisor")
        ),
        sa.CheckConstraint(
            "status <> 'PAID' OR paid_at IS NOT NULL", name=op.f("ck_payroll_runs_paid")
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'REVIEWED', 'APPROVED', 'FINALIZED', 'PAID')",
            name=op.f("ck_payroll_runs_status"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('FINALIZED','PAID') OR finalized_at IS NOT NULL",
            name=op.f("ck_payroll_runs_finalized"),
        ),
        sa.CheckConstraint(
            "EXTRACT(DAY FROM period_start) = 1", name=op.f("ck_payroll_runs_period_start")
        ),
        sa.CheckConstraint("period_end >= period_start", name=op.f("ck_payroll_runs_period")),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_approved_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["finalized_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_finalized_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["generated_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_generated_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_payroll_runs_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_payroll_runs_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["paid_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_paid_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rejected_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_rejected_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_runs_reviewed_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_runs")),
        sa.UniqueConstraint(
            "organization_id", "branch_id", "period_start", name="uq_payroll_runs_branch_period"
        ),
        sa.UniqueConstraint("organization_id", "id", name="uq_payroll_runs_org_id"),
        schema="salonos",
    )
    op.create_table(
        "payroll_lines",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("staff_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="included", nullable=False),
        sa.Column("monthly_salary", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("period_days", sa.SmallInteger(), nullable=False),
        sa.Column("employed_days", sa.SmallInteger(), nullable=False),
        sa.Column("paid_leave_days", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("unpaid_leave_days", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("absence_days", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("half_days", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("gross_earnings", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "unpaid_deduction",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "advance_recovery",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "other_earnings",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "other_deductions",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("net_payable", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "breakdown",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('included','excluded')", name=op.f("ck_payroll_lines_status")
        ),
        sa.CheckConstraint(
            "gross_earnings >= 0 AND unpaid_deduction >= 0 AND advance_recovery >= 0 AND other_earnings >= 0 AND other_deductions >= 0 AND net_payable >= 0",
            name=op.f("ck_payroll_lines_amounts"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_payroll_lines_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "run_id"],
            ["salonos.payroll_runs.organization_id", "salonos.payroll_runs.id"],
            name="fk_payroll_lines_org_run_id_payroll_runs",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "staff_id"],
            ["salonos.staff_members.organization_id", "salonos.staff_members.id"],
            name="fk_payroll_lines_org_staff_id_staff_members",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_payroll_lines_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_lines")),
        sa.UniqueConstraint("organization_id", "id", name="uq_payroll_lines_org_id"),
        sa.UniqueConstraint("run_id", "staff_id", name="uq_payroll_lines_run_staff"),
        schema="salonos",
    )
    op.create_index(
        "ix_payroll_lines_staff",
        "payroll_lines",
        ["organization_id", "staff_id", "period_start"],
        unique=False,
        schema="salonos",
    )
    op.create_table(
        "salary_advances",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("staff_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=False),
        sa.Column("amount_requested", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("amount_approved", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "request_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False
        ),
        sa.Column("target_period", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="REQUESTED", nullable=False),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("paid_amount", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("paid_by", sa.UUID(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("payment_method", sa.String(length=20), nullable=True),
        sa.Column("payment_reference", sa.String(length=120), nullable=True),
        sa.Column(
            "recovered_amount",
            sa.Numeric(precision=12, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("cancelled_by", sa.UUID(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "payment_method IS NULL OR payment_method IN ('cash', 'upi', 'card', 'bank_transfer', 'cheque', 'other')",
            name=op.f("ck_salary_advances_method"),
        ),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED', 'PAID', 'PARTIALLY_RECOVERED', 'RECOVERED')",
            name=op.f("ck_salary_advances_status"),
        ),
        sa.CheckConstraint(
            "EXTRACT(DAY FROM target_period) = 1", name=op.f("ck_salary_advances_target_period")
        ),
        sa.CheckConstraint(
            "amount_approved IS NULL OR (amount_approved > 0 AND amount_approved <= amount_requested)",
            name=op.f("ck_salary_advances_approved"),
        ),
        sa.CheckConstraint("amount_requested > 0", name=op.f("ck_salary_advances_requested")),
        sa.CheckConstraint(
            "decided_by IS NULL OR decided_by <> requested_by",
            name=op.f("ck_salary_advances_no_self_decision"),
        ),
        sa.CheckConstraint(
            "paid_amount IS NULL OR (paid_amount > 0 AND paid_amount <= amount_approved)",
            name=op.f("ck_salary_advances_paid"),
        ),
        sa.CheckConstraint(
            "recovered_amount >= 0 AND recovered_amount <= coalesce(paid_amount, 0)",
            name=op.f("ck_salary_advances_recovered"),
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_advances_cancelled_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_advances_decided_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_salary_advances_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "staff_id"],
            ["salonos.staff_members.organization_id", "salonos.staff_members.id"],
            name="fk_salary_advances_org_staff_id_staff_members",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_salary_advances_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["paid_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_advances_paid_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_advances_requested_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_salary_advances")),
        sa.UniqueConstraint("organization_id", "id", name="uq_salary_advances_org_id"),
        schema="salonos",
    )
    op.create_index(
        "ix_salary_advances_branch",
        "salary_advances",
        ["organization_id", "branch_id", "status"],
        unique=False,
        schema="salonos",
    )
    op.create_index(
        "ix_salary_advances_staff",
        "salary_advances",
        ["organization_id", "staff_id", "target_period"],
        unique=False,
        schema="salonos",
    )
    op.create_table(
        "salary_structures",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("staff_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("monthly_salary", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="active", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active','inactive')", name=op.f("ck_salary_structures_status")
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name=op.f("ck_salary_structures_dates"),
        ),
        sa.CheckConstraint("monthly_salary > 0", name=op.f("ck_salary_structures_salary")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_structures_created_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_salary_structures_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "staff_id"],
            ["salonos.staff_members.organization_id", "salonos.staff_members.id"],
            name="fk_salary_structures_org_staff_id_staff_members",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_salary_structures_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_salary_structures_updated_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_salary_structures")),
        sa.UniqueConstraint("organization_id", "id", name="uq_salary_structures_org_id"),
        schema="salonos",
    )
    op.create_index(
        "ix_salary_structures_branch",
        "salary_structures",
        ["organization_id", "branch_id"],
        unique=False,
        schema="salonos",
    )
    op.create_index(
        "ix_salary_structures_staff",
        "salary_structures",
        ["organization_id", "staff_id", "effective_from"],
        unique=False,
        schema="salonos",
    )
    op.create_table(
        "advance_recoveries",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("advance_id", sa.UUID(), nullable=False),
        sa.Column("line_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_advance_recoveries_amount")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_advance_recoveries_created_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "advance_id"],
            ["salonos.salary_advances.organization_id", "salonos.salary_advances.id"],
            name="fk_advance_recoveries_org_advance_id_salary_advances",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_advance_recoveries_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "line_id"],
            ["salonos.payroll_lines.organization_id", "salonos.payroll_lines.id"],
            name="fk_advance_recoveries_org_line_id_payroll_lines",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_advance_recoveries_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_advance_recoveries")),
        sa.UniqueConstraint("advance_id", "line_id", name="uq_advance_recoveries_advance_line"),
        schema="salonos",
    )
    op.create_index(
        "ix_advance_recoveries_advance",
        "advance_recoveries",
        ["organization_id", "advance_id"],
        unique=False,
        schema="salonos",
    )
    op.create_table(
        "payroll_adjustments",
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("branch_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("line_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint("amount <> 0", name=op.f("ck_payroll_adjustments_amount")),
        sa.CheckConstraint(
            "length(btrim(reason)) >= 3", name=op.f("ck_payroll_adjustments_reason")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["salonos.user_profiles.id"],
            name=op.f("fk_payroll_adjustments_created_by_user_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            ["salonos.branches.organization_id", "salonos.branches.id"],
            name="fk_payroll_adjustments_org_branch_id_branches",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "line_id"],
            ["salonos.payroll_lines.organization_id", "salonos.payroll_lines.id"],
            name="fk_payroll_adjustments_org_line_id_payroll_lines",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "run_id"],
            ["salonos.payroll_runs.organization_id", "salonos.payroll_runs.id"],
            name="fk_payroll_adjustments_org_run_id_payroll_runs",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["salonos.organizations.id"],
            name=op.f("fk_payroll_adjustments_organization_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_adjustments")),
        schema="salonos",
    )
    op.create_index(
        "ix_payroll_adjustments_run",
        "payroll_adjustments",
        ["organization_id", "run_id"],
        unique=False,
        schema="salonos",
    )
    op.add_column(
        "leave_types",
        sa.Column("is_paid", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        schema="salonos",
    )


def _functions() -> None:
    hp = f"{PRIV}.has_permission"
    me = f"{PRIV}.current_profile_id()"
    identity = f"{PRIV}.auth_user_id() IS NOT NULL"

    _x(f"""
        CREATE FUNCTION {PRIV}.fin_own_staff(p_org uuid, p_staff uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT p_staff IS NOT NULL AND EXISTS (
                SELECT 1 FROM salonos.staff_members s
                WHERE s.id = p_staff AND s.organization_id = p_org
                  AND s.user_profile_id = {me})
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.payroll_run_published(p_run uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (SELECT 1 FROM salonos.payroll_runs r WHERE r.id = p_run AND r.status IN ('FINALIZED','PAID'))
        $$
    """)
    _x(f"""
        CREATE FUNCTION {PRIV}.effective_expense_limit(p_org uuid, p_branch uuid) RETURNS numeric
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT coalesce(
                (SELECT b.manager_expense_limit FROM salonos.finance_branch_settings b
                  WHERE b.organization_id = p_org AND b.branch_id = p_branch),
                (SELECT s.manager_expense_limit FROM salonos.finance_settings s WHERE s.organization_id = p_org))
        $$
    """)

    # The caller's OWN current salary (for the advance limit), without opening salary_structures to employees.
    _x(f"""
        CREATE FUNCTION {PRIV}.own_current_salary(p_org uuid, p_staff uuid, p_on date)
        RETURNS TABLE (monthly_salary numeric, branch_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT s.monthly_salary, s.branch_id FROM salonos.salary_structures s
             WHERE s.organization_id = p_org AND s.staff_id = p_staff AND s.status = 'active'
               AND s.effective_from <= p_on AND (s.effective_to IS NULL OR s.effective_to >= p_on)
               AND {PRIV}.fin_own_staff(p_org, p_staff)
             ORDER BY s.effective_from DESC LIMIT 1
        $$
    """)

    # Every organization gets its settings row and the default categories (owner-editable data, not code).
    values = ", ".join(f"(NEW.id, '{name}', '{desc}')" for name, desc in DEFAULT_CATEGORIES)
    _x(f"""
        CREATE FUNCTION {PRIV}.seed_organization_finance() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            INSERT INTO salonos.finance_settings (organization_id) VALUES (NEW.id) ON CONFLICT DO NOTHING;
            INSERT INTO salonos.expense_categories (organization_id, name, description) VALUES {values};
            RETURN NULL;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_salary_structure() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtextextended('salonos.salary:' || NEW.staff_id::text, 0));
            IF NEW.status = 'active' AND EXISTS (
                SELECT 1 FROM salonos.salary_structures o
                WHERE o.organization_id = NEW.organization_id AND o.staff_id = NEW.staff_id
                  AND o.id <> NEW.id AND o.status = 'active'
                  AND daterange(o.effective_from, o.effective_to, '[]') && daterange(NEW.effective_from, NEW.effective_to, '[]'))
            THEN
                RAISE EXCEPTION 'this salary overlaps another salary of the same employee'
                    USING ERRCODE = 'exclusion_violation';
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payroll_run() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
        BEGIN
            IF OLD.status = 'PAID' THEN
                RAISE EXCEPTION 'a paid payroll cannot be changed' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status = 'FINALIZED' AND (NEW.status <> 'PAID'
                OR NEW.gross_total <> OLD.gross_total OR NEW.net_total <> OLD.net_total
                OR NEW.unpaid_deduction_total <> OLD.unpaid_deduction_total
                OR NEW.advance_recovery_total <> OLD.advance_recovery_total
                OR NEW.employee_count <> OLD.employee_count) THEN
                RAISE EXCEPTION 'a finalized payroll cannot be changed; record an adjustment instead'
                    USING ERRCODE = 'check_violation';
            END IF;
            v_perm := CASE
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'DRAFT' THEN 'payroll.generate'
                WHEN OLD.status = 'DRAFT' AND NEW.status = 'REVIEWED' THEN 'payroll.review'
                WHEN OLD.status = 'REVIEWED' AND NEW.status = 'APPROVED' THEN 'payroll.approve'
                WHEN OLD.status IN ('REVIEWED','APPROVED') AND NEW.status = 'DRAFT' THEN 'payroll.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'FINALIZED' THEN 'payroll.finalize'
                WHEN OLD.status = 'FINALIZED' AND NEW.status = 'PAID' THEN 'payroll.pay'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'payroll cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {identity} AND NOT {hp}(OLD.organization_id, OLD.branch_id, v_perm) THEN
                RAISE EXCEPTION 'you need % at this branch for this payroll step', v_perm
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_payroll_line() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_status text;
        BEGIN
            SELECT r.status INTO v_status FROM salonos.payroll_runs r
             WHERE r.id = NEW.run_id AND r.organization_id = NEW.organization_id;
            IF v_status IS DISTINCT FROM 'DRAFT' THEN
                RAISE EXCEPTION 'payroll lines can only change while the payroll is a draft'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_salary_advance() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_perm text;
        BEGIN
            IF NEW.recovered_amount < OLD.recovered_amount THEN
                RAISE EXCEPTION 'a recovered amount cannot decrease' USING ERRCODE = 'check_violation';
            END IF;
            IF OLD.status IN ('PAID','PARTIALLY_RECOVERED','RECOVERED')
               AND NEW.paid_amount IS DISTINCT FROM OLD.paid_amount THEN
                RAISE EXCEPTION 'a paid advance cannot be re-paid or changed' USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.status = OLD.status AND NEW.recovered_amount = OLD.recovered_amount
               AND NEW.paid_amount IS NOT DISTINCT FROM OLD.paid_amount
               AND NEW.amount_approved IS NOT DISTINCT FROM OLD.amount_approved THEN
                RETURN NEW;  -- notes only
            END IF;
            v_perm := CASE
                WHEN OLD.status = 'REQUESTED' AND NEW.status IN ('APPROVED','REJECTED') THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'REJECTED' THEN 'advance.approve'
                WHEN OLD.status = 'APPROVED' AND NEW.status = 'PAID' THEN 'advance.pay'
                WHEN OLD.status IN ('REQUESTED','APPROVED') AND NEW.status = 'CANCELLED' THEN 'cancel'
                WHEN OLD.status IN ('PAID','PARTIALLY_RECOVERED') AND NEW.status IN ('PARTIALLY_RECOVERED','RECOVERED')
                    THEN 'payroll.finalize'
                ELSE NULL END;
            IF v_perm IS NULL THEN
                RAISE EXCEPTION 'an advance cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF {identity} THEN
                IF v_perm = 'cancel' THEN
                    IF NOT (OLD.requested_by = {me} OR {hp}(OLD.organization_id, OLD.branch_id, 'advance.approve')) THEN
                        RAISE EXCEPTION 'only the requester or an approver can cancel this advance'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                ELSIF NOT {hp}(OLD.organization_id, OLD.branch_id, v_perm) THEN
                    RAISE EXCEPTION 'you need % at this branch for this advance step', v_perm
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF v_perm IN ('advance.approve', 'advance.pay') AND OLD.requested_by = {me} THEN
                    RAISE EXCEPTION 'you cannot decide or pay your own advance' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            RETURN NEW;
        END $$
    """)

    _x(f"""
        CREATE FUNCTION {PRIV}.guard_expense() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            v_limit numeric;
            v_self boolean;
            v_me uuid := {me};
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.category_id IS DISTINCT FROM OLD.category_id THEN
                IF NOT EXISTS (SELECT 1 FROM salonos.expense_categories c
                               WHERE c.id = NEW.category_id AND c.organization_id = NEW.organization_id AND c.is_active) THEN
                    RAISE EXCEPTION 'that expense category is not active' USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            IF TG_OP = 'INSERT' THEN
                IF NEW.status NOT IN ('DRAFT','SUBMITTED') THEN
                    RAISE EXCEPTION 'a new expense is a draft or submitted' USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status <> 'DRAFT' AND (NEW.amount, NEW.category_id, NEW.title, NEW.expense_date,
                    coalesce(NEW.description, ''), coalesce(NEW.payee, ''), coalesce(NEW.reference_number, ''),
                    coalesce(NEW.receipt_reference, ''))
                IS DISTINCT FROM (OLD.amount, OLD.category_id, OLD.title, OLD.expense_date,
                    coalesce(OLD.description, ''), coalesce(OLD.payee, ''), coalesce(OLD.reference_number, ''),
                    coalesce(OLD.receipt_reference, '')) THEN
                RAISE EXCEPTION 'only a draft expense can be edited' USING ERRCODE = 'check_violation';
            END IF;
            IF NOT (
                (OLD.status = 'DRAFT' AND NEW.status IN ('DRAFT','SUBMITTED','CANCELLED'))
                OR (OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED','CANCELLED'))
                OR (OLD.status = 'REJECTED' AND NEW.status = 'DRAFT')
                OR (OLD.status = 'APPROVED' AND NEW.status = 'PAID')
                OR (OLD.status = NEW.status AND OLD.status IN ('SUBMITTED','APPROVED','PAID','REJECTED','CANCELLED')
                    AND NEW.notes IS DISTINCT FROM OLD.notes AND NEW.status = OLD.status)
            ) THEN
                RAISE EXCEPTION 'an expense cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NOT ({identity}) THEN
                RETURN NEW;
            END IF;
            IF NEW.status IN ('DRAFT','SUBMITTED') AND OLD.status IN ('DRAFT','REJECTED') AND OLD.created_by <> v_me THEN
                RAISE EXCEPTION 'only the person who created this expense can edit or submit it'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.status = 'CANCELLED' AND OLD.created_by <> v_me
               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve')
               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any') THEN
                RAISE EXCEPTION 'only the creator or an approver can cancel this expense'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF OLD.status = 'SUBMITTED' AND NEW.status IN ('APPROVED','REJECTED') THEN
                SELECT coalesce(s.allow_self_approval, false) INTO v_self
                  FROM salonos.finance_settings s WHERE s.organization_id = OLD.organization_id;
                IF OLD.created_by = v_me AND NOT coalesce(v_self, false) THEN
                    RAISE EXCEPTION 'you cannot decide on your own expense' USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve_any') THEN
                    IF NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.approve') THEN
                        RAISE EXCEPTION 'you cannot decide on expenses at this branch'
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                    v_limit := {PRIV}.effective_expense_limit(OLD.organization_id, OLD.branch_id);
                    IF NEW.status = 'APPROVED' AND v_limit IS NOT NULL AND OLD.amount > v_limit THEN
                        RAISE EXCEPTION 'this expense is above your approval limit of %', v_limit
                            USING ERRCODE = 'insufficient_privilege';
                    END IF;
                END IF;
            END IF;
            IF OLD.status = 'APPROVED' AND NEW.status = 'PAID'
               AND NOT {hp}(OLD.organization_id, OLD.branch_id, 'expense.pay') THEN
                RAISE EXCEPTION 'you cannot record expense payments at this branch'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN NEW;
        END $$
    """)
    for fn in FUNCTIONS:
        _x(f"REVOKE ALL ON FUNCTION {PRIV}.{fn} FROM PUBLIC")
    for fn in (
        "fin_own_staff(uuid, uuid)",
        "payroll_run_published(uuid)",
        "effective_expense_limit(uuid, uuid)",
        "own_current_salary(uuid, uuid, date)",
    ):
        _x(f"GRANT EXECUTE ON FUNCTION {PRIV}.{fn} TO {APP_ROLE}")


def _triggers() -> None:
    _x(f"""CREATE TRIGGER trg_organizations_finance_seed AFTER INSERT ON salonos.organizations
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.seed_organization_finance()""")
    _x(f"""CREATE TRIGGER trg_salary_structures_guard BEFORE INSERT OR UPDATE ON salonos.salary_structures
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_salary_structure()""")
    _x(f"""CREATE TRIGGER trg_payroll_runs_guard BEFORE UPDATE ON salonos.payroll_runs
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payroll_run()""")
    _x(f"""CREATE TRIGGER trg_payroll_lines_guard BEFORE INSERT OR UPDATE ON salonos.payroll_lines
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_payroll_line()""")
    _x(f"""CREATE TRIGGER trg_salary_advances_guard BEFORE UPDATE ON salonos.salary_advances
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_salary_advance()""")
    _x(f"""CREATE TRIGGER trg_expenses_guard BEFORE INSERT OR UPDATE ON salonos.expenses
           FOR EACH ROW EXECUTE FUNCTION {PRIV}.guard_expense()""")
    for table in TIMESTAMPED:
        _x(f"""CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON salonos.{table}
               FOR EACH ROW EXECUTE FUNCTION {PRIV}.set_updated_at()""")


def _security() -> None:
    hp = f"{PRIV}.has_permission"
    hpa = f"{PRIV}.has_permission_anywhere"
    member = f"{PRIV}.is_org_member(organization_id)"
    me = f"{PRIV}.current_profile_id()"
    own = f"{PRIV}.fin_own_staff(organization_id, staff_id)"

    def p(perm: str, branch: str = "branch_id") -> str:
        return f"{hp}(organization_id, {branch}, '{perm}')"

    for table in TABLES:
        _x(f"ALTER TABLE salonos.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE salonos.{table} FORCE ROW LEVEL SECURITY")

    org_cfg = p("finance.configure", "NULL")
    for table in ("finance_settings", "finance_branch_settings"):
        _policy(table, "select", using=member)
        _policy(table, "insert", check=org_cfg)
        _policy(table, "update", using=org_cfg, check=org_cfg)

    _policy("salary_structures", "select", using=f"{p('payroll.read')} OR {p('salary.manage')}")
    _policy("salary_structures", "insert", check=f"created_by = {me} AND {p('salary.manage')}")
    _policy("salary_structures", "update", using=p("salary.manage"), check=p("salary.manage"))

    run_writers = " OR ".join(
        p(k)
        for k in (
            "payroll.generate",
            "payroll.review",
            "payroll.approve",
            "payroll.finalize",
            "payroll.pay",
        )
    )
    _policy("payroll_runs", "select", using=p("payroll.read"))
    _policy("payroll_runs", "insert", check=f"generated_by = {me} AND {p('payroll.generate')}")
    _policy("payroll_runs", "update", using=run_writers, check=run_writers)

    own_line = (
        f"({own} AND {hpa}(organization_id, 'payroll.read_own') "
        f"AND {PRIV}.payroll_run_published(run_id) AND status = 'included')"
    )
    _policy("payroll_lines", "select", using=f"{p('payroll.read')} OR {own_line}")
    _policy("payroll_lines", "insert", check=p("payroll.generate"))
    _policy("payroll_lines", "update", using=p("payroll.generate"), check=p("payroll.generate"))

    _policy("payroll_adjustments", "select", using=p("payroll.read"))
    _policy("payroll_adjustments", "insert", check=f"created_by = {me} AND {p('payroll.finalize')}")

    adv_writers = f"{p('advance.approve')} OR {p('advance.pay')} OR {p('payroll.finalize')}"
    _policy("salary_advances", "select", using=f"{p('advance.read')} OR {own}")
    _policy(
        "salary_advances",
        "insert",
        check=f"requested_by = {me} AND {own} AND {hpa}(organization_id, 'advance.request') AND status = 'REQUESTED'",
    )
    _policy(
        "salary_advances",
        "update",
        using=f"{adv_writers} OR (requested_by = {me} AND {own})",
        check=f"{adv_writers} OR (requested_by = {me} AND {own})",
    )

    _policy("advance_recoveries", "select", using=f"{p('advance.read')} OR {p('payroll.read')}")
    _policy("advance_recoveries", "insert", check=f"created_by = {me} AND {p('payroll.finalize')}")

    cat_mgr = p("expense.category.manage", "NULL")
    _policy("expense_categories", "select", using=member)
    _policy("expense_categories", "insert", check=cat_mgr)
    _policy("expense_categories", "update", using=cat_mgr, check=cat_mgr)

    exp_writers = (
        f"({p('expense.create')} AND created_by = {me}) OR {p('expense.approve')} "
        f"OR {p('expense.approve_any')} OR {p('expense.pay')}"
    )
    _policy("expenses", "select", using=f"{p('expense.read')} OR created_by = {me}")
    _policy("expenses", "insert", check=f"created_by = {me} AND {p('expense.create')}")
    _policy("expenses", "update", using=exp_writers, check=exp_writers)

    for table in TABLES:
        _x(f"GRANT SELECT, INSERT ON salonos.{table} TO {APP_ROLE}")
        if table in UPDATE_COLUMNS:
            _x(f"GRANT UPDATE ({UPDATE_COLUMNS[table]}) ON salonos.{table} TO {APP_ROLE}")
    _x(f"GRANT UPDATE (is_paid) ON salonos.leave_types TO {APP_ROLE}")
    _x("""
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA salonos FROM %I', r);
                    EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA salonos_private FROM %I', r);
                END IF;
            END LOOP;
        END $$
    """)


def _reference_data() -> None:
    for key, description in NEW_PERMISSIONS:
        _x(f"INSERT INTO salonos.permissions (key, description) VALUES ('{key}', '{description}')")
    for role, perms in ROLE_GRANTS.items():
        for perm in perms:
            _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
                   SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{role}' AND p.key = '{perm}'""")
    _x(f"""
        INSERT INTO salonos.roles (key, name, description, allows_org_wide, allows_branch_scoped, is_assignable, grantable_by_delegate)
        VALUES ('{FRONT_DESK}', 'Receptionist (front desk)',
                'Billing, payments, discounts and refunds within the configured limits, and the customer and booking information the front desk needs, at one branch. No payroll, salaries, advances, settings or administration.',
                false, true, true, false)
    """)
    for perm in FRONT_DESK_PERMISSIONS:
        _x(f"""INSERT INTO salonos.role_permissions (role_id, permission_id)
               SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = '{FRONT_DESK}' AND p.key = '{perm}'""")
    # Existing organizations: their settings row and the default categories (new ones get them from the trigger).
    _x(
        "INSERT INTO salonos.finance_settings (organization_id) SELECT id FROM salonos.organizations ON CONFLICT DO NOTHING"
    )
    for name, desc in DEFAULT_CATEGORIES:
        _x(
            f"INSERT INTO salonos.expense_categories (organization_id, name, description) "
            f"SELECT id, '{name}', '{desc}' FROM salonos.organizations"
        )


def upgrade() -> None:
    _create_tables()
    _x(
        "CREATE UNIQUE INDEX ux_expense_categories_name ON salonos.expense_categories (organization_id, lower(btrim(name)))"
    )
    _x("""CREATE UNIQUE INDEX ux_payroll_lines_staff_period ON salonos.payroll_lines (organization_id, staff_id, period_start)
          WHERE status = 'included'""")
    _functions()
    _triggers()
    _security()
    _reference_data()


def downgrade() -> None:
    # Refuses when financial records exist: dropping them would destroy payroll and expense history.
    _x("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM salonos.payroll_runs) OR EXISTS (SELECT 1 FROM salonos.salary_advances)
               OR EXISTS (SELECT 1 FROM salonos.expenses) OR EXISTS (SELECT 1 FROM salonos.salary_structures)
               OR EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
                          WHERE r.key = 'front_desk') THEN
                RAISE EXCEPTION 'downgrade refused: payroll, advance, expense, salary or front-desk records exist';
            END IF;
        END $$
    """)
    _x("DROP TRIGGER IF EXISTS trg_organizations_finance_seed ON salonos.organizations")
    for table in reversed(
        [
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
        ]
    ):
        _x(f"DROP TABLE IF EXISTS salonos.{table}")
    for fn in FUNCTIONS:
        _x(f"DROP FUNCTION IF EXISTS {PRIV}.{fn}")
    op.drop_column("leave_types", "is_paid", schema="salonos")
    _x(
        f"DELETE FROM salonos.role_permissions WHERE role_id IN (SELECT id FROM salonos.roles WHERE key = '{FRONT_DESK}')"
    )
    _x(f"DELETE FROM salonos.roles WHERE key = '{FRONT_DESK}'")
    keys = ", ".join(f"'{p[0]}'" for p in NEW_PERMISSIONS)
    _x(
        f"DELETE FROM salonos.role_permissions WHERE permission_id IN (SELECT id FROM salonos.permissions WHERE key IN ({keys}))"
    )
    _x(f"DELETE FROM salonos.permissions WHERE key IN ({keys})")

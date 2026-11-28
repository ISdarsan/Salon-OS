"""Phase 8 models: financial settings, salary structures, payroll, salary advances and expenses.

Mirrors migration 0010 (a test compares the two). Money is Numeric(12, 2) / Decimal, never float. Every row carries
`organization_id` (and `branch_id` where branch-scoped) with composite foreign keys, so a row can never point at another
organization's staff, branch, run or category. State machines are enforced by database triggers (see the migration).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import _created_at, _tz, profile_column

PAYMENT_METHODS = ("cash", "upi", "card", "bank_transfer", "cheque", "other")
SALARY_DIVISORS = ("calendar_days", "fixed_30")
PAYROLL_STATES = ("DRAFT", "REVIEWED", "APPROVED", "FINALIZED", "PARTIALLY_PAID", "PAID")
ADVANCE_STATES = (
    "REQUESTED",
    "REVIEWED",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
    "PAID",
    "PARTIALLY_RECOVERED",
    "RECOVERED",
)
EXPENSE_STATES = ("DRAFT", "SUBMITTED", "VERIFIED", "REJECTED", "CANCELLED", "PAID")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _money(nullable: bool = False, default: str | None = None) -> Mapped[Any]:
    return mapped_column(
        Numeric(12, 2),
        nullable=nullable,
        server_default=text(default) if default is not None else None,
    )


class FinanceSettings(TimestampMixin, Base):
    """Organization-level financial policy. One row per organization (created with the organization)."""

    __tablename__ = "finance_settings"
    __table_args__ = (
        CheckConstraint(
            "payroll_processing_day IS NULL OR payroll_processing_day BETWEEN 1 AND 28",
            name="processing_day",
        ),
        CheckConstraint(f"salary_divisor IN {_in(SALARY_DIVISORS)}", name="divisor"),
        CheckConstraint(
            "manager_expense_limit IS NULL OR manager_expense_limit >= 0", name="expense_limit"
        ),
        CheckConstraint(
            "advance_limit_percent IS NULL OR advance_limit_percent BETWEEN 0 AND 100",
            name="advance_limit",
        ),
        CheckConstraint(
            "reorder_manager_limit IS NULL OR reorder_manager_limit >= 0", name="reorder_limit"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    payroll_processing_day: Mapped[int | None] = mapped_column(SmallInteger)
    salary_divisor: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="calendar_days"
    )
    manager_expense_limit: Mapped[Decimal | None] = _money(nullable=True, default="5000.00")
    advance_limit_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    # C4 fixes: the order value a Manager may approve for a reorder; NULL = not set = only the Admin approves
    reorder_manager_limit: Mapped[Decimal | None] = _money(nullable=True)
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class FinanceBranchSettings(TimestampMixin, Base):
    """Optional per-branch overrides. NULL means: inherit the organization setting."""

    __tablename__ = "finance_branch_settings"
    __table_args__ = (
        PrimaryKeyConstraint("organization_id", "branch_id", name="pk_finance_branch_settings"),
        tenant_fk("branch_id", "branches", "fk_finance_branch_settings_org_branch_id_branches"),
        CheckConstraint(
            "payroll_processing_day IS NULL OR payroll_processing_day BETWEEN 1 AND 28",
            name="processing_day",
        ),
        CheckConstraint(
            "manager_expense_limit IS NULL OR manager_expense_limit >= 0", name="expense_limit"
        ),
        CheckConstraint(
            "discount_limit_percent IS NULL OR discount_limit_percent BETWEEN 0 AND 100",
            name="discount_limit",
        ),
        CheckConstraint(
            "refund_limit_amount IS NULL OR refund_limit_amount >= 0", name="refund_limit"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    payroll_processing_day: Mapped[int | None] = mapped_column(SmallInteger)
    manager_expense_limit: Mapped[Decimal | None] = _money(nullable=True)
    discount_limit_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    refund_limit_amount: Mapped[Decimal | None] = _money(nullable=True)
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class SalaryStructure(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A monthly fixed salary for one employee, valid from `effective_from` (to `effective_to`, inclusive).

    A change of salary is a NEW row; the previous row is closed. Finalized payroll keeps its own snapshot.
    """

    __tablename__ = "salary_structures"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_salary_structures_org_id"),
        tenant_fk("staff_id", "staff_members", "fk_salary_structures_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_salary_structures_org_branch_id_branches"),
        CheckConstraint("monthly_salary > 0", name="salary"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("status IN ('active','inactive','draft','rejected')", name="status"),
        CheckConstraint(
            "approved_by IS NULL OR approved_by <> created_by", name="not_self_approved"
        ),
        Index("ix_salary_structures_staff", "organization_id", "staff_id", "effective_from"),
        Index("ix_salary_structures_branch", "organization_id", "branch_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    monthly_salary: Mapped[Decimal] = _money()
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="active")
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    updated_by: Mapped[uuid.UUID | None] = profile_column()
    approved_by: Mapped[uuid.UUID | None] = (
        profile_column()
    )  # the Admin who approved an HR draft (migration 0035)
    approved_at: Mapped[datetime | None] = _tz()


class PayrollRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One branch's payroll for one calendar month.

    DRAFT -> REVIEWED -> APPROVED -> FINALIZED -> PARTIALLY_PAID -> PAID. Payments are recorded per employee in
    `payroll_payments`; the run is PAID only when every employee balance is zero. The run-level payment_* columns are
    historical (migration 0010) and no longer written.
    """

    __tablename__ = "payroll_runs"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_payroll_runs_org_id"),
        UniqueConstraint(
            "organization_id", "branch_id", "period_start", name="uq_payroll_runs_branch_period"
        ),
        tenant_fk("branch_id", "branches", "fk_payroll_runs_org_branch_id_branches"),
        CheckConstraint(f"status IN {_in(PAYROLL_STATES)}", name="status"),
        CheckConstraint("EXTRACT(DAY FROM period_start) = 1", name="period_start"),
        CheckConstraint("period_end >= period_start", name="period"),
        CheckConstraint(f"salary_divisor IN {_in(SALARY_DIVISORS)}", name="divisor"),
        CheckConstraint(
            f"payment_method IS NULL OR payment_method IN {_in(PAYMENT_METHODS)}", name="method"
        ),
        CheckConstraint("status <> 'PAID' OR paid_at IS NOT NULL", name="paid"),
        CheckConstraint(
            "override_reason IS NOT NULL OR ((approved_by IS NULL OR approved_by <> generated_by) "
            "AND (finalized_by IS NULL OR finalized_by <> generated_by))",
            name="separation",
        ),
        CheckConstraint(
            "NOT paid_before_payment_records OR status IN ('PARTIALLY_PAID', 'PAID')",
            name="legacy_paid",
        ),
        CheckConstraint(
            "status NOT IN ('FINALIZED','PARTIALLY_PAID','PAID') OR finalized_at IS NOT NULL",
            name="finalized",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="DRAFT")
    salary_divisor: Mapped[str] = mapped_column(String(20), nullable=False)
    processing_date: Mapped[date | None] = mapped_column(Date)
    override_reason: Mapped[str | None] = mapped_column(Text)
    employee_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    gross_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default="0")
    unpaid_deduction_total: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default="0"
    )
    advance_recovery_total: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default="0"
    )
    net_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default="0")
    generated_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    generated_at: Mapped[datetime] = _created_at()
    reviewed_by: Mapped[uuid.UUID | None] = profile_column()
    reviewed_at: Mapped[datetime | None] = _tz()
    approved_by: Mapped[uuid.UUID | None] = profile_column()
    approved_at: Mapped[datetime | None] = _tz()
    rejected_by: Mapped[uuid.UUID | None] = profile_column()
    rejected_at: Mapped[datetime | None] = _tz()
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    finalized_by: Mapped[uuid.UUID | None] = profile_column()
    finalized_at: Mapped[datetime | None] = _tz()
    paid_by: Mapped[uuid.UUID | None] = profile_column()
    paid_at: Mapped[datetime | None] = _tz()
    payment_date: Mapped[date | None] = mapped_column(Date)
    payment_method: Mapped[str | None] = mapped_column(String(20))
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    # True for runs that were already PAID under migration 0010 (one run-level payment, no payment rows). Written
    # only by migration 0011; the application role cannot update it.
    paid_before_payment_records: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class PayrollLine(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One employee in one payroll run, with the full, reproducible calculation in `breakdown`."""

    __tablename__ = "payroll_lines"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_payroll_lines_org_id"),
        UniqueConstraint("run_id", "staff_id", name="uq_payroll_lines_run_staff"),
        tenant_fk("run_id", "payroll_runs", "fk_payroll_lines_org_run_id_payroll_runs"),
        tenant_fk("staff_id", "staff_members", "fk_payroll_lines_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_payroll_lines_org_branch_id_branches"),
        CheckConstraint("status IN ('included','excluded')", name="status"),
        CheckConstraint(
            "gross_earnings >= 0 AND unpaid_deduction >= 0 AND advance_recovery >= 0 "
            "AND other_earnings >= 0 AND other_deductions >= 0 AND net_payable >= 0",
            name="amounts",
        ),
        Index("ix_payroll_lines_staff", "organization_id", "staff_id", "period_start"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="included")
    monthly_salary: Mapped[Decimal] = _money()
    period_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    employed_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    paid_leave_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    unpaid_leave_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    absence_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    half_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    gross_earnings: Mapped[Decimal] = _money()
    unpaid_deduction: Mapped[Decimal] = _money(default="0")
    advance_recovery: Mapped[Decimal] = _money(default="0")
    other_earnings: Mapped[Decimal] = _money(default="0")
    other_deductions: Mapped[Decimal] = _money(default="0")
    net_payable: Mapped[Decimal] = _money()
    breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class PayrollAdjustment(UUIDPrimaryKeyMixin, Base):
    """A correction to a finalized payroll line. The finalized line itself never changes."""

    __tablename__ = "payroll_adjustments"
    __table_args__ = (
        tenant_fk("run_id", "payroll_runs", "fk_payroll_adjustments_org_run_id_payroll_runs"),
        tenant_fk("line_id", "payroll_lines", "fk_payroll_adjustments_org_line_id_payroll_lines"),
        tenant_fk("branch_id", "branches", "fk_payroll_adjustments_org_branch_id_branches"),
        CheckConstraint("amount <> 0", name="amount"),
        CheckConstraint("length(btrim(reason)) >= 3", name="reason"),
        Index("ix_payroll_adjustments_run", "organization_id", "run_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    line_id: Mapped[uuid.UUID] = uuid_column()
    amount: Mapped[Decimal] = _money()
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()


class PayrollPayment(UUIDPrimaryKeyMixin, Base):
    """One payment to ONE employee of ONE payroll run. Append-only (a trigger refuses UPDATE and DELETE).

    The database refuses a payment above the line's remaining balance (net payable + adjustments - payments).
    """

    __tablename__ = "payroll_payments"
    __table_args__ = (
        tenant_fk("run_id", "payroll_runs", "fk_payroll_payments_org_run_id_payroll_runs"),
        tenant_fk("line_id", "payroll_lines", "fk_payroll_payments_org_line_id_payroll_lines"),
        tenant_fk("staff_id", "staff_members", "fk_payroll_payments_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_payroll_payments_org_branch_id_branches"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint(f"payment_method IN {_in(PAYMENT_METHODS)}", name="method"),
        Index("ix_payroll_payments_line", "organization_id", "line_id"),
        Index("ix_payroll_payments_run", "organization_id", "run_id"),
        Index("ix_payroll_payments_staff", "organization_id", "staff_id"),
        Index(
            "ux_payroll_payments_reference",
            "organization_id",
            "line_id",
            text("lower(btrim(payment_reference))"),
            unique=True,
            postgresql_where=text("payment_reference IS NOT NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    line_id: Mapped[uuid.UUID] = uuid_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    amount: Mapped[Decimal] = _money()
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(20), nullable=False)
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    recorded_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()


class SalaryAdvance(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A part of salary paid before payroll. Recovered only from what was actually PAID."""

    __tablename__ = "salary_advances"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_salary_advances_org_id"),
        tenant_fk("staff_id", "staff_members", "fk_salary_advances_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_salary_advances_org_branch_id_branches"),
        CheckConstraint(f"status IN {_in(ADVANCE_STATES)}", name="status"),
        CheckConstraint("amount_requested > 0", name="requested"),
        CheckConstraint(
            "amount_approved IS NULL OR (amount_approved > 0 AND amount_approved <= amount_requested)",
            name="approved",
        ),
        CheckConstraint(
            "paid_amount IS NULL OR (paid_amount > 0 AND paid_amount <= amount_approved)",
            name="paid",
        ),
        CheckConstraint(
            "recovered_amount >= 0 AND recovered_amount <= coalesce(paid_amount, 0)",
            name="recovered",
        ),
        CheckConstraint("EXTRACT(DAY FROM target_period) = 1", name="target_period"),
        CheckConstraint(
            "decided_by IS NULL OR decided_by <> requested_by", name="no_self_decision"
        ),
        CheckConstraint(
            "reviewed_by IS NULL OR reviewed_by <> requested_by", name="no_self_review"
        ),
        CheckConstraint("paid_by IS NULL OR paid_by <> requested_by", name="no_self_pay"),
        CheckConstraint(
            f"payment_method IS NULL OR payment_method IN {_in(PAYMENT_METHODS)}", name="method"
        ),
        Index("ix_salary_advances_staff", "organization_id", "staff_id", "target_period"),
        Index("ix_salary_advances_branch", "organization_id", "branch_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    requested_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    amount_requested: Mapped[Decimal] = _money()
    amount_approved: Mapped[Decimal | None] = _money(nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    request_date: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=text("CURRENT_DATE")
    )
    target_period: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="REQUESTED")
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = _tz()
    reviewed_by: Mapped[uuid.UUID | None] = profile_column()
    reviewed_at: Mapped[datetime | None] = _tz()
    review_note: Mapped[str | None] = mapped_column(Text)
    override_reason: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    paid_amount: Mapped[Decimal | None] = _money(nullable=True)
    paid_by: Mapped[uuid.UUID | None] = profile_column()
    paid_at: Mapped[datetime | None] = _tz()
    payment_date: Mapped[date | None] = mapped_column(Date)
    payment_method: Mapped[str | None] = mapped_column(String(20))
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    recovered_amount: Mapped[Decimal] = _money(default="0")
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_at: Mapped[datetime | None] = _tz()


class AdvanceRecovery(UUIDPrimaryKeyMixin, Base):
    """The part of an advance recovered by one finalized payroll line. Never more than once per line."""

    __tablename__ = "advance_recoveries"
    __table_args__ = (
        UniqueConstraint("advance_id", "line_id", name="uq_advance_recoveries_advance_line"),
        tenant_fk(
            "advance_id", "salary_advances", "fk_advance_recoveries_org_advance_id_salary_advances"
        ),
        tenant_fk("line_id", "payroll_lines", "fk_advance_recoveries_org_line_id_payroll_lines"),
        tenant_fk("branch_id", "branches", "fk_advance_recoveries_org_branch_id_branches"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_advance_recoveries_advance", "organization_id", "advance_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    advance_id: Mapped[uuid.UUID] = uuid_column()
    line_id: Mapped[uuid.UUID] = uuid_column()
    amount: Mapped[Decimal] = _money()
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()


class ExpenseCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner-configurable categories. Never deleted (deactivated instead); the defaults are created per organization."""

    __tablename__ = "expense_categories"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_expense_categories_org_id"),
        CheckConstraint("length(btrim(name)) > 0", name="name"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = profile_column()


class Expense(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A branch expense. DRAFT -> SUBMITTED -> APPROVED -> PAID (or REJECTED / CANCELLED)."""

    __tablename__ = "expenses"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_expenses_org_id"),
        tenant_fk("branch_id", "branches", "fk_expenses_org_branch_id_branches"),
        tenant_fk(
            "category_id", "expense_categories", "fk_expenses_org_category_id_expense_categories"
        ),
        CheckConstraint(f"status IN {_in(EXPENSE_STATES)}", name="status"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint("length(btrim(title)) > 0", name="title"),
        CheckConstraint(
            f"payment_method IS NULL OR payment_method IN {_in(PAYMENT_METHODS)}", name="method"
        ),
        CheckConstraint(
            "status <> 'REJECTED' OR length(btrim(coalesce(rejection_reason, ''))) >= 3",
            name="rejection",
        ),
        CheckConstraint("status <> 'PAID' OR paid_at IS NOT NULL", name="paid"),
        Index("ix_expenses_branch_date", "organization_id", "branch_id", "expense_date"),
        Index("ix_expenses_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    category_id: Mapped[uuid.UUID] = uuid_column()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = _money()
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    payee: Mapped[str | None] = mapped_column(String(200))
    payment_method: Mapped[str | None] = mapped_column(String(20))
    reference_number: Mapped[str | None] = mapped_column(String(120))
    receipt_reference: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="DRAFT")
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    submitted_at: Mapped[datetime | None] = _tz()
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = _tz()
    approval_basis: Mapped[str | None] = mapped_column(String(20))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    paid_by: Mapped[uuid.UUID | None] = profile_column()
    paid_at: Mapped[datetime | None] = _tz()
    payment_date: Mapped[date | None] = mapped_column(Date)
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_at: Mapped[datetime | None] = _tz()
    admin_approved_by: Mapped[uuid.UUID | None] = profile_column()
    admin_approved_at: Mapped[datetime | None] = _tz()
    override_reason: Mapped[str | None] = mapped_column(Text)


class ExpenseReceipt(UUIDPrimaryKeyMixin, Base):
    """A receipt kept privately in the database (no public URL). Append-only; type and size are CHECKed."""

    __tablename__ = "expense_receipts"
    __table_args__ = (
        tenant_fk("expense_id", "expenses", "fk_expense_receipts_org_expense_id_expenses"),
        CheckConstraint(
            "content_type IN ('application/pdf','image/png','image/jpeg')", name="type"
        ),
        CheckConstraint(
            "size_bytes BETWEEN 1 AND 5242880 AND octet_length(content) = size_bytes", name="size"
        ),
        CheckConstraint("length(btrim(filename)) > 0", name="name"),
        Index("ix_expense_receipts_expense", "organization_id", "expense_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    expense_id: Mapped[uuid.UUID] = uuid_column()
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    uploaded_at: Mapped[datetime] = _created_at()


class PayrollDayResolution(UUIDPrimaryKeyMixin, Base):
    """HR's decision for a scheduled day with no attendance and no approved leave. Append-only; the latest wins."""

    __tablename__ = "payroll_day_resolutions"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_payroll_day_resolutions_org_branch_id_branches"),
        tenant_fk(
            "staff_id", "staff_members", "fk_payroll_day_resolutions_org_staff_id_staff_members"
        ),
        CheckConstraint(
            "resolution IN ('present','paid_leave','unpaid_leave','absent')", name="resolution"
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason"),
        Index(
            "ix_payroll_day_resolutions_staff_date",
            "organization_id",
            "staff_id",
            "work_date",
            "resolved_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    resolution: Mapped[str] = mapped_column(String(12), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    resolved_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    resolved_at: Mapped[datetime] = _created_at()

"""Phase 8 request and response models: financial settings, salaries, payroll, advances, expenses and reports.

Money crosses the API as decimal strings ("25000.00"), never as floats. Requests reject unknown fields.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.billing import Money, PositiveMoney
from app.schemas.catalogue import WriteModel

PaymentMethod = Literal["cash", "upi", "card", "bank_transfer", "cheque", "other"]
SalaryDivisor = Literal["calendar_days", "fixed_30"]
Period = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")]
Reason = Annotated[str, Field(min_length=3, max_length=1000)]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


# --------------------------------------------------------------------------- settings
class FinanceSettingsRead(BaseModel):
    payroll_processing_day: int | None
    salary_divisor: SalaryDivisor
    manager_expense_limit: Decimal | None
    allow_self_approval: bool = (
        False  # always false: the switch was removed (D-035); kept so older screens still read
    )
    advance_limit_percent: Decimal | None
    reorder_manager_limit: Decimal | None = (
        None  # None = not set: only the Admin approves a reorder
    )
    # existing Phase 6 billing limits (organization level), shown together for the owner
    discount_limit_percent: Decimal | None
    refund_limit_amount: Decimal | None


class FinanceSettingsWrite(WriteModel):
    payroll_processing_day: Annotated[int, Field(ge=1, le=28)] | None = None
    salary_divisor: SalaryDivisor = "calendar_days"
    manager_expense_limit: Money | None = None
    allow_self_approval: bool = False
    advance_limit_percent: Percent | None = None
    reorder_manager_limit: Money | None = None


class BranchFinanceRead(BaseModel):
    branch_id: uuid.UUID
    branch_name: str
    payroll_processing_day: int | None
    manager_expense_limit: Decimal | None
    discount_limit_percent: Decimal | None
    refund_limit_amount: Decimal | None
    effective_payroll_processing_day: int | None
    effective_manager_expense_limit: Decimal | None
    effective_discount_limit_percent: Decimal | None
    effective_refund_limit_amount: Decimal | None


class BranchFinanceWrite(WriteModel):
    """NULL clears an override (the branch then inherits the organization setting)."""

    payroll_processing_day: Annotated[int, Field(ge=1, le=28)] | None = None
    manager_expense_limit: Money | None = None
    discount_limit_percent: Percent | None = None
    refund_limit_amount: Money | None = None


class FinanceSettingsBundle(BaseModel):
    organization: FinanceSettingsRead
    branches: list[BranchFinanceRead]


# --------------------------------------------------------------------------- salary structures
class SalaryCreate(WriteModel):
    staff_id: uuid.UUID
    branch_id: uuid.UUID
    monthly_salary: PositiveMoney
    effective_from: date
    notes: Annotated[str, Field(max_length=1000)] | None = None


class SalaryEnd(WriteModel):
    effective_to: date
    reason: Reason


class SalaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None = None
    branch_id: uuid.UUID
    monthly_salary: Decimal
    effective_from: date
    effective_to: date | None
    status: str
    notes: str | None
    created_at: datetime


# --------------------------------------------------------------------------- payroll
class PayrollGenerate(WriteModel):
    period: Period


class PayrollReject(WriteModel):
    reason: Reason


class PayrollOverride(WriteModel):
    """Only the Admin may approve or finalize a run that someone prepared themself, and only with a reason."""

    override_reason: Reason | None = None


class DayResolve(WriteModel):
    staff_id: uuid.UUID
    work_date: date
    resolution: Literal["present", "paid_leave", "unpaid_leave", "absent"]
    reason: Reason


class UnresolvedDay(BaseModel):
    staff_id: uuid.UUID
    staff_name: str | None = None
    work_date: date


class BlockingException(BaseModel):
    staff_id: uuid.UUID
    staff_name: str | None = None
    kind: Literal["no_salary_structure", "no_schedule", "salary_end_date_missing"]


class PayrollPay(WriteModel):
    payment_date: date
    payment_method: PaymentMethod
    payment_reference: Annotated[str, Field(max_length=120)] | None = None


class PayrollLinePay(WriteModel):
    """One payment to ONE employee (a part of, or all of, what is still payable)."""

    amount: PositiveMoney
    payment_date: date
    payment_method: PaymentMethod
    payment_reference: Annotated[str, Field(min_length=1, max_length=120)] | None = None


class PayrollPaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    line_id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None = None
    branch_id: uuid.UUID
    amount: Decimal
    payment_date: date
    payment_method: str
    payment_reference: str | None
    recorded_by: uuid.UUID
    recorded_by_name: str | None = None
    created_at: datetime


class AdjustmentCreate(WriteModel):
    amount: Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
    reason: Reason


class AdjustmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    line_id: uuid.UUID
    amount: Decimal
    reason: str
    created_by: uuid.UUID
    created_at: datetime


class PayrollLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None = None
    branch_id: uuid.UUID
    period_start: date
    status: str
    monthly_salary: Decimal
    period_days: int
    employed_days: int
    paid_leave_days: int
    unpaid_leave_days: int
    absence_days: int
    half_days: int
    gross_earnings: Decimal
    unpaid_deduction: Decimal
    advance_recovery: Decimal
    other_earnings: Decimal
    other_deductions: Decimal
    net_payable: Decimal
    breakdown: dict[str, Any]
    adjustments: list[AdjustmentRead] = []
    run_status: str | None = None
    # payment tracking (derived: net payable + adjustments - payments)
    adjustment_total: Decimal = Decimal("0.00")
    payable_amount: Decimal = Decimal("0.00")
    paid_amount: Decimal = Decimal("0.00")
    outstanding_amount: Decimal = Decimal("0.00")
    payment_status: Literal["unpaid", "partially_paid", "paid"] = "unpaid"
    legacy_paid_amount: Decimal = Decimal(
        "0.00"
    )  # paid at run level before payment records existed
    payments: list[PayrollPaymentRead] = []


class PayrollRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    branch_name: str | None = None
    period_start: date
    period_end: date
    status: str
    salary_divisor: str
    processing_date: date | None
    employee_count: int
    gross_total: Decimal
    unpaid_deduction_total: Decimal
    advance_recovery_total: Decimal
    net_total: Decimal
    generated_by: uuid.UUID
    generated_at: datetime
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    rejected_by: uuid.UUID | None
    rejected_at: datetime | None
    rejection_reason: str | None
    finalized_by: uuid.UUID | None
    finalized_at: datetime | None
    paid_by: uuid.UUID | None
    paid_at: datetime | None
    payment_date: date | None
    payment_method: str | None  # historical (0010); payments now carry their own method/reference
    payment_reference: str | None
    # payment tracking over the included employees (adjustments included)
    payable_total: Decimal = Decimal("0.00")
    paid_total: Decimal = Decimal("0.00")
    outstanding_total: Decimal = Decimal("0.00")
    employees_paid: int = 0
    employees_outstanding: int = 0
    paid_before_payment_records: bool = False


STATUTORY_NOTE = "Statutory deductions (PF, ESI, TDS, professional tax) are NOT calculated until the accountant specifies them."


class PayrollRunDetail(PayrollRunRead):
    lines: list[PayrollLineRead]
    warnings: list[str] = []
    unresolved_days: list[UnresolvedDay] = []
    blocking_exceptions: list[BlockingException] = []
    statutory_deductions: str = STATUTORY_NOTE


# --------------------------------------------------------------------------- advances
class AdvanceRequest(WriteModel):
    amount: PositiveMoney
    reason: Annotated[str, Field(min_length=3, max_length=1000)]
    target_period: Period | None = None
    notes: Annotated[str, Field(max_length=1000)] | None = None


class AdvanceApprove(WriteModel):
    amount_approved: PositiveMoney | None = None
    # Admin only: approving an advance HR has not reviewed needs a reason (audited)
    override_reason: Reason | None = None


class AdvanceReview(WriteModel):
    note: Reason


class AdvancePay(WriteModel):
    amount: PositiveMoney
    payment_date: date
    payment_method: PaymentMethod
    payment_reference: Annotated[str, Field(max_length=120)] | None = None


class AdvanceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None = None
    branch_id: uuid.UUID
    requested_by: uuid.UUID
    amount_requested: Decimal
    amount_approved: Decimal | None
    reason: str
    notes: str | None
    request_date: date
    target_period: date
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reviewed_by: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    rejection_reason: str | None
    paid_amount: Decimal | None
    paid_by: uuid.UUID | None
    paid_at: datetime | None
    payment_date: date | None
    payment_method: str | None
    payment_reference: str | None
    recovered_amount: Decimal
    outstanding: Decimal = Decimal("0.00")
    created_at: datetime


class AdvanceSummary(BaseModel):
    total: int
    requested: int
    approved: int
    rejected: int
    paid: int
    outstanding_amount: Decimal
    by_branch: list[dict[str, Any]]


# --------------------------------------------------------------------------- expenses
class CategoryWrite(WriteModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str, Field(max_length=500)] | None = None
    is_active: bool = True


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool
    in_use: bool = False


class ExpenseFields(WriteModel):
    category_id: uuid.UUID
    title: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=2000)] | None = None
    amount: PositiveMoney
    expense_date: date
    payee: Annotated[str, Field(max_length=200)] | None = None
    payment_method: PaymentMethod | None = None
    reference_number: Annotated[str, Field(max_length=120)] | None = None
    receipt_reference: Annotated[str, Field(max_length=300)] | None = None
    notes: Annotated[str, Field(max_length=2000)] | None = None


class ExpenseCreate(ExpenseFields):
    branch_id: uuid.UUID
    submit: bool = False


class ExpenseUpdate(ExpenseFields):
    pass


class ExpensePay(WriteModel):
    payment_date: date
    payment_method: PaymentMethod
    payment_reference: Annotated[str, Field(max_length=120)] | None = None
    # Admin only, for an expense the Admin created themself (audited)
    override_reason: Reason | None = None


class ExpenseDecision(WriteModel):
    """Verify or admin-approve. `override_reason` is only for an Admin deciding on their own expense."""

    override_reason: Reason | None = None


class ReceiptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: uuid.UUID
    uploaded_at: datetime


class ExpenseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    category_id: uuid.UUID
    category_name: str | None = None
    title: str
    description: str | None
    amount: Decimal
    expense_date: date
    payee: str | None
    payment_method: str | None
    reference_number: str | None
    receipt_reference: str | None
    notes: str | None
    status: str
    created_by: uuid.UUID
    created_at: datetime
    submitted_at: datetime | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    approval_basis: str | None
    rejection_reason: str | None
    paid_by: uuid.UUID | None
    paid_at: datetime | None
    payment_date: date | None
    payment_reference: str | None
    admin_approved_by: uuid.UUID | None = None
    admin_approved_at: datetime | None = None
    override_reason: str | None = None
    receipt_count: int = 0
    # computed for the caller: what they may do next (the server re-checks every action)
    needs_owner_approval: bool = False


# --------------------------------------------------------------------------- reports
class FinanceSummary(BaseModel):
    month: str
    branch_id: uuid.UUID | None
    can_see: dict[str, bool]
    expenses: dict[str, Any] | None
    payroll: dict[str, Any] | None
    advances: dict[str, Any] | None
    by_branch: list[dict[str, Any]]
    by_category: list[dict[str, Any]]
    trend: list[dict[str, Any]]

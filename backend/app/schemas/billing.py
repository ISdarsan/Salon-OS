"""Request/response models for Phase 6 (billing, payments, membership, collections).

Money crosses the API as decimal strings ("1500.00"), never as floats. Requests reject unknown fields.
"""

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.catalogue import WriteModel
from app.schemas.staff import Phone
from app.services.billing_math import looks_like_card_number

Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
Method = Literal["cash", "upi", "card"]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]

IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")


class PaymentIn(WriteModel):
    method: Method
    amount: PositiveMoney
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None

    @field_validator("reference")
    @classmethod
    def _no_card_numbers(cls, value: str | None) -> str | None:
        if value is not None and looks_like_card_number(value):
            raise ValueError(
                "Do not enter a card number; a short reference such as an approval code is enough."
            )
        return value or None


class LineIn(WriteModel):
    variant_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=99)
    staff_id: uuid.UUID | None = None
    # A price typed by staff. Allowed when no price is published, for "onwards" services and for the confirmed
    # choice below; changing an already published price needs the price-override permission.
    unit_price: Money | None = None
    price_note: Reason | None = None
    # Confirms that a member is charged the regular price where the menu has no member price (NA).
    accept_regular_price: bool = False
    discount_amount: Money | None = None
    discount_percent: Percent | None = None
    discount_reason: Reason | None = None

    @model_validator(mode="after")
    def _one_discount(self) -> "LineIn":
        if self.discount_amount is not None and self.discount_percent is not None:
            raise ValueError("Give either a discount amount or a discount percent, not both.")
        has = bool(self.discount_amount) or bool(self.discount_percent)
        if has and not self.discount_reason:
            raise ValueError("A discount needs a reason.")
        if self.unit_price is not None and not self.price_note:
            raise ValueError("A typed price needs a note explaining it.")
        return self


class SaleIn(WriteModel):
    """A retail product sold with the bill (the paper job card's "Sale" column and "Product Purchased").

    Products have no price list yet (Phase 7), so the price is what the till charges, typed by staff and
    GST-inclusive like every price. `product_id` optionally links a retail product from the catalogue.
    """

    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    quantity: int = Field(default=1, ge=1, le=99)
    unit_price: PositiveMoney
    product_id: uuid.UUID | None = None


class WalkIn(WriteModel):
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    phone: Phone | None = None


class InvoiceCreate(WriteModel):
    customer_id: uuid.UUID | None = None
    walk_in: WalkIn | None = None
    appointment_id: uuid.UUID | None = None
    lines: list[LineIn] = Field(default_factory=list, max_length=40)
    sales: list[SaleIn] = Field(default_factory=list, max_length=40)
    payments: list[PaymentIn] = Field(default_factory=list, max_length=10)
    note: str | None = Field(default=None, max_length=1000)
    # Optional free text from the job card. Not for health information (a separate, approved feature).
    client_feedback: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None
    ) = None
    client_source: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None
    ) = None

    @model_validator(mode="after")
    def _shape(self) -> "InvoiceCreate":
        if self.customer_id is not None and self.walk_in is not None:
            raise ValueError("Choose a customer or enter walk-in details, not both.")
        if self.customer_id is None and self.walk_in is None and self.appointment_id is None:
            raise ValueError("Choose a customer or enter walk-in details.")
        if not self.lines and not self.sales and self.appointment_id is None:
            raise ValueError("Add at least one service or product.")
        return self


class PreviewIssue(BaseModel):
    code: str
    message: str
    line_index: int | None = None


class PreviewLine(BaseModel):
    index: int
    variant_id: uuid.UUID
    service_id: uuid.UUID | None = None
    description: str
    quantity: int
    price_basis: str | None = None
    unit_price: Decimal | None = None
    gross_amount: Decimal | None = None
    discount_amount: Decimal | None = None
    net_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    staff_id: uuid.UUID | None = None
    status: str
    code: str | None = None
    message: str | None = None
    regular_price: Decimal | None = None


class PreviewSale(BaseModel):
    index: int
    description: str
    quantity: int
    unit_price: Decimal | None = None
    net_amount: Decimal | None = None
    tax_amount: Decimal | None = None


class InvoicePreview(BaseModel):
    customer_id: uuid.UUID | None
    is_member: bool
    tax_rate_percent: Decimal | None
    lines: list[PreviewLine]
    sales: list[PreviewSale] = Field(default_factory=list)
    subtotal: Decimal | None
    discount_total: Decimal | None
    total: Decimal | None
    tax_total: Decimal | None
    issues: list[PreviewIssue]
    can_issue: bool
    allow_outstanding_balance: bool


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    method: str
    amount: Decimal
    reference: str | None
    reason: str | None
    recorded_by: uuid.UUID
    recorded_by_name: str | None = None
    recorded_at: datetime


class InvoiceLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sort_order: int
    line_type: str
    service_id: uuid.UUID | None
    variant_id: uuid.UUID | None
    product_id: uuid.UUID | None = None
    description: str
    quantity: int
    price_basis: str
    unit_price: Decimal
    gross_amount: Decimal
    discount_amount: Decimal
    net_amount: Decimal
    tax_rate_percent: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal
    discount_reason: str | None
    discount_by: uuid.UUID | None
    discount_by_name: str | None = None
    discount_at: datetime | None
    pricing_note: str | None
    staff_id: uuid.UUID | None
    staff_name: str | None = None
    service_started_at: datetime | None
    service_ended_at: datetime | None


PaymentStatus = Literal["unpaid", "partial", "paid", "partially_refunded", "refunded"]


class InvoiceSummary(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    invoice_number: str
    kind: str
    status: str
    customer_id: uuid.UUID
    customer_name: str
    issued_at: datetime
    total: Decimal
    amount_paid: Decimal
    amount_refunded: Decimal
    balance_due: Decimal
    payment_status: PaymentStatus
    member_pricing_applied: bool


class InvoiceRead(InvoiceSummary):
    appointment_id: uuid.UUID | None
    currency: str
    subtotal: Decimal
    discount_total: Decimal
    taxable_total: Decimal
    tax_total: Decimal
    tax_rate_percent: Decimal
    tax_treatment: str
    # Job-card totals: what was charged for services (after discounts) and for products sold.
    service_total: Decimal
    sales_total: Decimal
    client_feedback: str | None = None
    client_source: str | None = None
    seller: dict[str, Any]
    customer: dict[str, Any]
    note: str | None
    issued_by: uuid.UUID
    issued_by_name: str | None
    cancelled_at: datetime | None
    cancelled_by: uuid.UUID | None
    cancel_reason: str | None
    lines: list[InvoiceLineRead]
    payments: list[PaymentRead]


class AddPayments(WriteModel):
    payments: list[PaymentIn] = Field(min_length=1, max_length=10)


class RefundCreate(WriteModel):
    method: Method
    amount: PositiveMoney
    reason: Reason
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None

    @field_validator("reference")
    @classmethod
    def _no_card_numbers(cls, value: str | None) -> str | None:
        if value is not None and looks_like_card_number(value):
            raise ValueError("Do not enter a card number.")
        return value or None


class CancelBody(WriteModel):
    reason: Reason


# --------------------------------------------------------------------------- membership
class MembershipIssue(WriteModel):
    customer_id: uuid.UUID
    payments: list[PaymentIn] = Field(default_factory=list, max_length=10)


class MembershipRead(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str | None = None
    issued_branch_id: uuid.UUID
    status: str
    issued_at: datetime
    issued_by: uuid.UUID
    issued_by_name: str | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    lifetime: bool = True


class MembershipStatus(BaseModel):
    customer_id: uuid.UUID
    is_member: bool
    card: MembershipRead | None


class RevokeBody(WriteModel):
    reason: Reason


# --------------------------------------------------------------------------- settings
MembershipScope = Literal["all_branches", "issuing_branch"]
MembershipFeeTax = Literal["taxable", "not_applied"]


class BillingSettingsWrite(WriteModel):
    membership_fee: Money | None = None
    membership_branch_scope: MembershipScope | None = None
    membership_fee_tax: MembershipFeeTax | None = None
    allow_outstanding_balance: bool | None = None
    discount_limit_percent: Percent | None = None
    refund_limit_amount: Money | None = None
    clear_discount_limit: bool = False
    clear_refund_limit: bool = False


class BillingSettingsRead(BaseModel):
    membership_fee: Decimal
    membership_fee_is_default: bool
    # None = the owner has not decided yet; issuing membership cards is blocked until both are set.
    membership_branch_scope: MembershipScope | None
    membership_fee_tax: MembershipFeeTax | None
    allow_outstanding_balance: bool
    discount_limit_percent: Decimal | None
    refund_limit_amount: Decimal | None


class TaxSettingsWrite(WriteModel):
    legal_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = (
        None
    )
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    gst_registration_number: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[0-9A-Z]{15}$")
        ]
        | None
    ) = None
    tax_rate_percent: Percent | None = None


class TaxSettingsRead(BaseModel):
    branch_id: uuid.UUID
    legal_name: str | None
    address: str | None
    gst_registration_number: str | None
    tax_rate_percent: Decimal | None
    configured: bool


# --------------------------------------------------------------------------- catalogue for the POS
class PosVariant(BaseModel):
    variant_id: uuid.UUID
    label: str | None
    regular_price: Decimal | None
    member_price: Decimal | None
    member_available: bool
    is_starting_price: bool
    price_status: str
    price_code: str | None = None
    price_message: str | None = None
    unit_price: Decimal | None = None


class PosService(BaseModel):
    service_id: uuid.UUID
    name: str
    category: str | None
    audience: str
    variants: list[PosVariant]


class PosCatalogue(BaseModel):
    is_member: bool
    # True when the customer holds an active card that is not valid at this branch (regular prices apply).
    card_not_valid_here: bool = False
    tax_configured: bool
    services: list[PosService]


# --------------------------------------------------------------------------- collections
class MethodTotals(BaseModel):
    method: str
    received: Decimal
    refunded: Decimal
    net: Decimal


class ReconciliationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    business_date: date
    expected_cash: Decimal
    counted_cash: Decimal
    variance: Decimal
    note: str | None
    recorded_by: uuid.UUID
    recorded_at: datetime
    verified_by: uuid.UUID | None = None
    verified_at: datetime | None = None
    verify_note: str | None = None


class CollectionSummary(BaseModel):
    branch_id: uuid.UUID
    business_date: date
    timezone: str
    invoices_issued: int
    membership_invoices: int
    invoices_cancelled: int
    invoiced_total: Decimal
    discount_total: Decimal
    tax_total: Decimal
    membership_fees: Decimal
    outstanding_from_day: Decimal
    methods: list[MethodTotals]
    received_total: Decimal
    refunded_total: Decimal
    net_total: Decimal
    reconciliation: ReconciliationRead | None


class VerifyClosingBody(WriteModel):
    note: str | None = Field(default=None, max_length=1000)


class ReconcileBody(WriteModel):
    business_date: date
    counted_cash: Money
    note: str | None = Field(default=None, max_length=1000)

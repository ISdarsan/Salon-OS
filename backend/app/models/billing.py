"""Phase 6 models: billing settings, invoices, payments (the ledger), membership cards, cash reconciliation.

Mirrors migration 0005 (a test compares the two). Money is Numeric(12, 2) / Decimal everywhere. Nothing
business-specific is defaulted except the confirmed membership fee.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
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

INVOICE_KINDS = ("service", "membership")
INVOICE_STATUSES = ("issued", "cancelled")
PAYMENT_METHODS = ("cash", "upi", "card")


class BillingSettings(TimestampMixin, Base):
    """Owner-controlled billing switches. No row means: fee 100.00 (confirmed), no outstanding balances, no limits."""

    __tablename__ = "billing_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    membership_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default=text("100.00")
    )
    # Both NULL until the owner decides (open questions P6-14 and P6-16): issuing a card is blocked meanwhile.
    membership_branch_scope: Mapped[str | None] = mapped_column(String(20))
    membership_fee_tax: Mapped[str | None] = mapped_column(String(20))
    allow_outstanding_balance: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    discount_limit_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    refund_limit_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class BranchTaxSettings(TimestampMixin, Base):
    """Per-branch GST details. A NULL rate means 'not configured': invoices for the branch are blocked, never guessed."""

    __tablename__ = "branch_tax_settings"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_branch_tax_settings_org_branch_id_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    legal_name: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(Text)
    gst_registration_number: Mapped[str | None] = mapped_column(String(15))
    tax_rate_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class InvoiceCounter(Base):
    """Per-branch invoice counter. Only salonos_private.next_invoice_number() touches it."""

    __tablename__ = "invoice_counters"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_invoice_counters_org_branch_id_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class Invoice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_invoices_org_id"),
        UniqueConstraint("id", "branch_id", name="uq_invoices_id_branch"),
        UniqueConstraint("organization_id", "invoice_number", name="uq_invoices_org_number"),
        tenant_fk("branch_id", "branches", "fk_invoices_org_branch_id_branches"),
        tenant_fk("customer_id", "customers", "fk_invoices_org_customer_id_customers"),
        tenant_fk("appointment_id", "appointments", "fk_invoices_org_appointment_id_appointments"),
        Index("ix_invoices_branch_issued", "organization_id", "branch_id", "issued_at"),
        Index("ix_invoices_customer", "organization_id", "customer_id", "issued_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    kind: Mapped[str] = mapped_column(String(12), nullable=False, server_default="service")
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="issued")
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, server_default="INR")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0"
    )
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    taxable_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    member_pricing_applied: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    tax_treatment: Mapped[str] = mapped_column(
        String(12), nullable=False, server_default="inclusive"
    )
    seller_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    customer_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    client_feedback: Mapped[str | None] = mapped_column(Text)
    client_source: Mapped[str | None] = mapped_column(String(120))
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    created_txid: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("txid_current()")
    )
    issued_at: Mapped[datetime] = _created_at()
    issued_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    cancelled_at: Mapped[datetime | None] = _tz()
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancel_reason: Mapped[str | None] = mapped_column(Text)


class InvoiceLine(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "invoice_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "branch_id"],
            [f"{APP_SCHEMA}.invoices.id", f"{APP_SCHEMA}.invoices.branch_id"],
            name="fk_invoice_lines_invoice_branch",
            ondelete="RESTRICT",
        ),
        tenant_fk("service_id", "services", "fk_invoice_lines_org_service_id_services"),
        ForeignKeyConstraint(
            ["service_id", "variant_id"],
            [f"{APP_SCHEMA}.service_variants.service_id", f"{APP_SCHEMA}.service_variants.id"],
            name="fk_invoice_lines_service_variant",
            ondelete="RESTRICT",
        ),
        tenant_fk("product_id", "products", "fk_invoice_lines_org_product_id_products"),
        tenant_fk("staff_id", "staff_members", "fk_invoice_lines_org_staff_id_staff_members"),
        Index("ix_invoice_lines_invoice", "organization_id", "invoice_id", "sort_order"),
        Index("ix_invoice_lines_service", "organization_id", "service_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    invoice_id: Mapped[uuid.UUID] = uuid_column()
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    line_type: Mapped[str] = mapped_column(String(12), nullable=False, server_default="service")
    service_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    variant_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    product_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    price_basis: Mapped[str] = mapped_column(String(10), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gross_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0"
    )
    net_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    taxable_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_reason: Mapped[str | None] = mapped_column(Text)
    discount_by: Mapped[uuid.UUID | None] = profile_column()
    discount_at: Mapped[datetime | None] = _tz()
    pricing_note: Mapped[str | None] = mapped_column(Text)
    staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    service_started_at: Mapped[datetime | None] = _tz()
    service_ended_at: Mapped[datetime | None] = _tz()
    created_at: Mapped[datetime] = _created_at()


class Payment(UUIDPrimaryKeyMixin, Base):
    """The ledger. A row is a payment received or a refund paid out; rows are never changed."""

    __tablename__ = "payments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["invoice_id", "branch_id"],
            [f"{APP_SCHEMA}.invoices.id", f"{APP_SCHEMA}.invoices.branch_id"],
            name="fk_payments_invoice_branch",
            ondelete="RESTRICT",
        ),
        Index("ix_payments_invoice", "organization_id", "invoice_id", "recorded_at"),
        Index("ix_payments_branch_recorded", "organization_id", "branch_id", "recorded_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    invoice_id: Mapped[uuid.UUID] = uuid_column()
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    line_no: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    recorded_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    recorded_at: Mapped[datetime] = _created_at()


class MembershipCard(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Lifetime membership of a customer. There is deliberately no expiry column."""

    __tablename__ = "membership_cards"
    __table_args__ = (
        UniqueConstraint("invoice_id", name="uq_membership_cards_invoice"),
        tenant_fk("customer_id", "customers", "fk_membership_cards_org_customer_id_customers"),
        tenant_fk("invoice_id", "invoices", "fk_membership_cards_org_invoice_id_invoices"),
        tenant_fk("issued_branch_id", "branches", "fk_membership_cards_org_issued_branch_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    invoice_id: Mapped[uuid.UUID] = uuid_column()
    issued_branch_id: Mapped[uuid.UUID] = uuid_column()
    status: Mapped[str] = mapped_column(String(8), nullable=False, server_default="active")
    issued_at: Mapped[datetime] = _created_at()
    issued_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    revoked_at: Mapped[datetime | None] = _tz()
    revoked_by: Mapped[uuid.UUID | None] = profile_column()
    revoke_reason: Mapped[str | None] = mapped_column(Text)


class CashReconciliation(UUIDPrimaryKeyMixin, Base):
    """Counted cash of a branch day against the cash the ledger expects. Append-only; the latest row wins."""

    __tablename__ = "cash_reconciliations"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_cash_reconciliations_org_branch_id_branches"),
        CheckConstraint("counted_cash >= 0", name="counted"),
        CheckConstraint(
            "variance = 0 OR (note IS NOT NULL AND length(btrim(note)) > 0)", name="reason"
        ),
        Index(
            "ix_cash_reconciliations_branch_date",
            "organization_id",
            "branch_id",
            "business_date",
            "recorded_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_cash: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    counted_cash: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    variance: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    recorded_at: Mapped[datetime] = _created_at()


class CashClosingCheck(UUIDPrimaryKeyMixin, Base):
    """The Accountant's check of one closing. Append-only; never by the person who recorded the count."""

    __tablename__ = "cash_closing_checks"
    __table_args__ = (
        UniqueConstraint("reconciliation_id", name="uq_cash_closing_checks_reconciliation"),
        tenant_fk("branch_id", "branches", "fk_cash_closing_checks_org_branch_id_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    reconciliation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.cash_reconciliations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    verified_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    verified_at: Mapped[datetime] = _created_at()
    note: Mapped[str | None] = mapped_column(Text)

"""Phase 7 models: stock ledger, batches, aggregates, suppliers, purchasing, transfers, consumption, imports.

Mirrors migration 0006 (a test compares the two). Quantities are Numeric(14, 3) / Decimal in the product's base
unit (g, ml, piece, kit); nothing is defaulted that the owner has not decided.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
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

BASE_UNITS = ("g", "ml", "piece", "kit")
ENTRY_UNITS = ("g", "kg", "ml", "l", "piece", "kit")
MOVEMENT_TYPES = (
    "opening",
    "inward",
    "outward",
    "consumption",
    "wastage",
    "damage",
    "expiry_writeoff",
    "adjustment",
    "transfer_out",
    "transfer_in",
    "sale",
    "reversal",
)


class UnitConversion(Base):
    """Physical unit definitions (kg = 1000 g, l = 1000 ml). Nothing converts across g/ml/piece/kit."""

    __tablename__ = "unit_conversions"

    unit: Mapped[str] = mapped_column(String(8), primary_key=True)
    base_unit: Mapped[str] = mapped_column(String(8), nullable=False)
    factor: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)


class InventorySettings(TimestampMixin, Base):
    """Owner decisions about inventory policy. Every value is NULL until the owner decides."""

    __tablename__ = "inventory_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    consumption_trigger: Mapped[str | None] = mapped_column(String(30))
    retail_stock_posting: Mapped[str | None] = mapped_column(String(20))
    overuse_tolerance_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    expiry_alert_days: Mapped[int | None] = mapped_column(Integer)
    kits_may_be_partial: Mapped[bool | None] = mapped_column(Boolean)
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class Supplier(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("organization_id", "id", name="uq_suppliers_org_id"),)

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_name: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(254))
    address: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]


class ProductInventoryProfile(TimestampMixin, Base):
    """Inventory facts about a Phase 3 product (category, expiry tracking, supplier, optional retail price)."""

    __tablename__ = "product_inventory_profiles"
    __table_args__ = (
        tenant_fk(
            "product_id", "products", "fk_product_inventory_profiles_org_product_id_products"
        ),
        tenant_fk(
            "default_supplier_id",
            "suppliers",
            "fk_product_inventory_profiles_org_supplier_id_suppliers",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    product_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    category: Mapped[str | None] = mapped_column(String(120))
    tracks_expiry: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    default_supplier_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    retail_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class BranchStockSetting(TimestampMixin, Base):
    """Branch-specific availability and the optional minimum stock (reorder level, unset until configured)."""

    __tablename__ = "branch_stock_settings"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_branch_stock_settings_org_branch_id_branches"),
        tenant_fk("product_id", "products", "fk_branch_stock_settings_org_product_id_products"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    product_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    min_stock: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class StockBatch(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "stock_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_stock_batches_org_id"),
        UniqueConstraint(
            "id", "branch_id", "product_id", name="uq_stock_batches_id_branch_product"
        ),
        tenant_fk("branch_id", "branches", "fk_stock_batches_org_branch_id_branches"),
        tenant_fk("product_id", "products", "fk_stock_batches_org_product_id_products"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    batch_code: Mapped[str | None] = mapped_column(String(80))
    expiry_date: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()


class StockMovement(UUIDPrimaryKeyMixin, Base):
    """The append-only ledger. quantity is signed, in the product's base unit."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_stock_movements_org_id"),
        tenant_fk("branch_id", "branches", "fk_stock_movements_org_branch_id_branches"),
        tenant_fk("product_id", "products", "fk_stock_movements_org_product_id_products"),
        ForeignKeyConstraint(
            ["batch_id", "branch_id", "product_id"],
            [
                f"{APP_SCHEMA}.stock_batches.id",
                f"{APP_SCHEMA}.stock_batches.branch_id",
                f"{APP_SCHEMA}.stock_batches.product_id",
            ],
            name="fk_stock_movements_batch",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_stock_movements_branch_product",
            "organization_id",
            "branch_id",
            "product_id",
            "occurred_at",
        ),
        Index("ix_stock_movements_reference", "organization_id", "reference_type", "reference_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    batch_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    entered_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    entered_unit: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    reference_type: Mapped[str | None] = mapped_column(String(30))
    reference_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    reverses_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=True,
    )
    actor_id: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    occurred_at: Mapped[datetime] = _created_at()
    recorded_at: Mapped[datetime] = _created_at()
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class StockLevel(Base):
    """Current quantity per branch and product. Written only by the ledger trigger."""

    __tablename__ = "stock_levels"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_stock_levels_org_branch_id_branches"),
        tenant_fk("product_id", "products", "fk_stock_levels_org_product_id_products"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    product_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, server_default="0")
    updated_at: Mapped[datetime] = _created_at()


class PurchaseOrder(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_purchase_orders_org_id"),
        UniqueConstraint("id", "branch_id", name="uq_purchase_orders_id_branch"),
        tenant_fk("branch_id", "branches", "fk_purchase_orders_org_branch_id_branches"),
        tenant_fk("supplier_id", "suppliers", "fk_purchase_orders_org_supplier_id_suppliers"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    supplier_id: Mapped[uuid.UUID] = uuid_column()
    reference: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="draft")
    ordered_on: Mapped[date | None] = mapped_column(Date)
    expected_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    ordered_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_at: Mapped[datetime | None] = _tz()
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class PurchaseOrderLine(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["purchase_order_id", "branch_id"],
            [f"{APP_SCHEMA}.purchase_orders.id", f"{APP_SCHEMA}.purchase_orders.branch_id"],
            name="fk_purchase_order_lines_order",
            ondelete="RESTRICT",
        ),
        tenant_fk("product_id", "products", "fk_purchase_order_lines_org_product_id_products"),
        Index("ix_purchase_order_lines_order", "organization_id", "purchase_order_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    purchase_order_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    ordered_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    base_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class GoodsReceipt(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "goods_receipts"
    __table_args__ = (
        UniqueConstraint("id", "branch_id", name="uq_goods_receipts_id_branch"),
        tenant_fk("branch_id", "branches", "fk_goods_receipts_org_branch_id_branches"),
        ForeignKeyConstraint(
            ["purchase_order_id", "branch_id"],
            [f"{APP_SCHEMA}.purchase_orders.id", f"{APP_SCHEMA}.purchase_orders.branch_id"],
            name="fk_goods_receipts_order",
            ondelete="RESTRICT",
        ),
        tenant_fk("supplier_id", "suppliers", "fk_goods_receipts_org_supplier_id_suppliers"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    purchase_order_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    supplier_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    reference: Mapped[str | None] = mapped_column(String(80))
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    received_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    notes: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class GoodsReceiptLine(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "goods_receipt_lines"
    __table_args__ = (
        UniqueConstraint("movement_id", name="uq_goods_receipt_lines_movement"),
        ForeignKeyConstraint(
            ["receipt_id", "branch_id"],
            [f"{APP_SCHEMA}.goods_receipts.id", f"{APP_SCHEMA}.goods_receipts.branch_id"],
            name="fk_goods_receipt_lines_receipt",
            ondelete="RESTRICT",
        ),
        tenant_fk("product_id", "products", "fk_goods_receipt_lines_org_product_id_products"),
        ForeignKeyConstraint(
            ["batch_id", "branch_id", "product_id"],
            [
                f"{APP_SCHEMA}.stock_batches.id",
                f"{APP_SCHEMA}.stock_batches.branch_id",
                f"{APP_SCHEMA}.stock_batches.product_id",
            ],
            name="fk_goods_receipt_lines_batch",
            ondelete="RESTRICT",
        ),
        Index("ix_goods_receipt_lines_receipt", "organization_id", "receipt_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    receipt_id: Mapped[uuid.UUID] = uuid_column()
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.purchase_order_lines.id", ondelete="RESTRICT"),
        nullable=True,
    )
    product_id: Mapped[uuid.UUID] = uuid_column()
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    base_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    batch_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    movement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = _created_at()


class StockTransfer(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_stock_transfers_org_id"),
        tenant_fk("from_branch_id", "branches", "fk_stock_transfers_org_from_branch_branches"),
        tenant_fk("to_branch_id", "branches", "fk_stock_transfers_org_to_branch_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    from_branch_id: Mapped[uuid.UUID] = uuid_column()
    to_branch_id: Mapped[uuid.UUID] = uuid_column()
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="requested")
    notes: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    requested_at: Mapped[datetime] = _created_at()
    dispatched_by: Mapped[uuid.UUID | None] = profile_column()
    dispatched_at: Mapped[datetime | None] = _tz()
    received_by: Mapped[uuid.UUID | None] = profile_column()
    received_at: Mapped[datetime | None] = _tz()
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_at: Mapped[datetime | None] = _tz()
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class StockTransferLine(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "stock_transfer_lines"
    __table_args__ = (
        tenant_fk(
            "transfer_id",
            "stock_transfers",
            "fk_stock_transfer_lines_org_transfer_id_stock_transfers",
        ),
        tenant_fk("product_id", "products", "fk_stock_transfer_lines_org_product_id_products"),
        Index("ix_stock_transfer_lines_transfer", "organization_id", "transfer_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    transfer_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_batches.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # The source batch's identity, copied when the transfer is requested so the destination (who cannot read the
    # source branch's batches) can create the matching batch on receipt.
    batch_code: Mapped[str | None] = mapped_column(String(80))
    batch_expiry: Mapped[date | None] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    dispatched_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    received_quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    out_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=True,
    )
    in_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = _created_at()


class ServiceConsumption(UUIDPrimaryKeyMixin, Base):
    """A person's confirmation of what was actually used for one service. Nothing is deducted silently."""

    __tablename__ = "service_consumptions"
    __table_args__ = (
        UniqueConstraint("id", "branch_id", name="uq_service_consumptions_id_branch"),
        tenant_fk("branch_id", "branches", "fk_service_consumptions_org_branch_id_branches"),
        tenant_fk(
            "appointment_id",
            "appointments",
            "fk_service_consumptions_org_appointment_id_appointments",
        ),
        tenant_fk("invoice_id", "invoices", "fk_service_consumptions_org_invoice_id_invoices"),
        tenant_fk("service_id", "services", "fk_service_consumptions_org_service_id_services"),
        ForeignKeyConstraint(
            ["service_id", "variant_id"],
            [f"{APP_SCHEMA}.service_variants.service_id", f"{APP_SCHEMA}.service_variants.id"],
            name="fk_service_consumptions_variant",
            ondelete="RESTRICT",
        ),
        tenant_fk(
            "staff_id", "staff_members", "fk_service_consumptions_org_staff_id_staff_members"
        ),
        CheckConstraint("review_status IN ('none','pending','reviewed')", name="review_status"),
        CheckConstraint(
            "(review_status = 'reviewed') = (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed",
        ),
        Index(
            "ix_service_consumptions_review",
            "organization_id",
            "branch_id",
            postgresql_where=text("review_status = 'pending'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    appointment_service_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.appointment_services.id", ondelete="RESTRICT"),
        nullable=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    invoice_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.invoice_lines.id", ondelete="RESTRICT"),
        nullable=True,
    )
    service_id: Mapped[uuid.UUID] = uuid_column()
    variant_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="confirmed")
    trigger_policy: Mapped[str | None] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    confirmed_at: Mapped[datetime] = _created_at()
    reversed_by: Mapped[uuid.UUID | None] = profile_column()
    reversed_at: Mapped[datetime | None] = _tz()
    reverse_reason: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="none")
    review_reason: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = profile_column()
    reviewed_at: Mapped[datetime | None] = _tz()
    review_note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class ServiceConsumptionLine(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "service_consumption_lines"
    __table_args__ = (
        UniqueConstraint("movement_id", name="uq_service_consumption_lines_movement"),
        ForeignKeyConstraint(
            ["consumption_id", "branch_id"],
            [
                f"{APP_SCHEMA}.service_consumptions.id",
                f"{APP_SCHEMA}.service_consumptions.branch_id",
            ],
            name="fk_service_consumption_lines_consumption",
            ondelete="RESTRICT",
        ),
        tenant_fk("product_id", "products", "fk_service_consumption_lines_org_product_id_products"),
        Index("ix_service_consumption_lines_consumption", "organization_id", "consumption_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    consumption_id: Mapped[uuid.UUID] = uuid_column()
    mapping_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.service_product_mappings.id", ondelete="RESTRICT"),
        nullable=True,
    )
    product_id: Mapped[uuid.UUID] = uuid_column()
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity_source: Mapped[str] = mapped_column(String(24), nullable=False)
    movement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = _created_at()


class InvoiceStockPosting(UUIDPrimaryKeyMixin, Base):
    """Links a retail invoice line to the ledger row that took its stock (and to the reversal, if any)."""

    __tablename__ = "invoice_stock_postings"
    __table_args__ = (
        UniqueConstraint("invoice_line_id", name="uq_invoice_stock_postings_line"),
        UniqueConstraint("movement_id", name="uq_invoice_stock_postings_movement"),
        ForeignKeyConstraint(
            ["invoice_id", "branch_id"],
            [f"{APP_SCHEMA}.invoices.id", f"{APP_SCHEMA}.invoices.branch_id"],
            name="fk_invoice_stock_postings_invoice",
            ondelete="RESTRICT",
        ),
        tenant_fk("product_id", "products", "fk_invoice_stock_postings_org_product_id_products"),
        Index("ix_invoice_stock_postings_invoice", "organization_id", "invoice_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    invoice_id: Mapped[uuid.UUID] = uuid_column()
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.invoice_lines.id", ondelete="RESTRICT"),
        nullable=False,
    )
    product_id: Mapped[uuid.UUID] = uuid_column()
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="posted")
    rule: Mapped[str] = mapped_column(String(20), nullable=False)
    posted_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    posted_at: Mapped[datetime] = _created_at()
    movement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reversed_by: Mapped[uuid.UUID | None] = profile_column()
    reversed_at: Mapped[datetime | None] = _tz()
    reversal_movement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.stock_movements.id", ondelete="RESTRICT"),
        nullable=True,
    )


class InventoryImportBatch(UUIDPrimaryKeyMixin, Base):
    """A previewed stock-sheet import. Approving it writes opening movements for the clean rows only."""

    __tablename__ = "inventory_import_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_inventory_import_batches_org_id"),
        tenant_fk("branch_id", "branches", "fk_inventory_import_batches_org_branch_id_branches"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    sheet_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="previewed")
    mapping: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    clean_rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    as_of_date: Mapped[date | None] = mapped_column(Date)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()
    approved_by: Mapped[uuid.UUID | None] = profile_column()
    approved_at: Mapped[datetime | None] = _tz()
    rejected_by: Mapped[uuid.UUID | None] = profile_column()
    rejected_at: Mapped[datetime | None] = _tz()

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column

UNITS = ("g", "ml", "piece", "kit")
QUANTITY_MODES = ("fixed", "range", "actual", "excluded")


class Product(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Product master entry (no stock here: stock and movements arrive in Phase 7)."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_products_org_id"),
        CheckConstraint("kind IN ('consumable','retail')", name="kind"),
        CheckConstraint("base_unit IN ('g','ml','piece','kit')", name="unit"),
        CheckConstraint("status IN ('draft','active','inactive','archived')", name="status"),
        CheckConstraint("source IN ('manual','import')", name="source"),
        CheckConstraint("pack_size IS NULL OR pack_size > 0", name="pack"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(120))
    product_line: Mapped[str | None] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12), nullable=False, server_default="consumable")
    base_unit: Mapped[str] = mapped_column(String(8), nullable=False)
    pack_size: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    sku: Mapped[str | None] = mapped_column(String(80))
    barcode: Mapped[str | None] = mapped_column(String(80))
    shade_code: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="manual")
    source_reference: Mapped[str | None] = mapped_column(Text)


class ProductGroup(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """'Any of these products' (e.g. a brand line such as colour from several brands). All members share one unit."""

    __tablename__ = "product_groups"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_product_groups_org_id"),
        CheckConstraint("base_unit IN ('g','ml','piece','kit')", name="unit"),
        CheckConstraint("status IN ('draft','active','inactive','archived')", name="status"),
        CheckConstraint("source IN ('manual','import')", name="source"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    base_unit: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="manual")
    source_reference: Mapped[str | None] = mapped_column(Text)


class ProductGroupMember(Base):
    __tablename__ = "product_group_members"
    __table_args__ = (
        tenant_fk(
            "group_id", "product_groups", "fk_product_group_members_org_group_id_product_groups"
        ),
        tenant_fk("product_id", "products", "fk_product_group_members_org_product_id_products"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    group_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class ServiceProductMapping(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One consumption line: 'this service (variant, branch) uses this product/group in this quantity'.

    quantity_mode: fixed (one quantity) | range (min..max) | actual (staff enters the real amount) |
    excluded (suppresses an inherited line, e.g. a branch that does not use a default component).
    branch_id NULL = organization default; set = branch override. Lines start as drafts and become active only
    when approved (approved_by / approved_at), so imported data is reviewed line by line.
    """

    __tablename__ = "service_product_mappings"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_service_product_mappings_org_branch_id_branches"),
        tenant_fk("service_id", "services", "fk_service_product_mappings_org_service_id_services"),
        tenant_fk("product_id", "products", "fk_service_product_mappings_org_product_id_products"),
        tenant_fk(
            "product_group_id",
            "product_groups",
            "fk_service_product_mappings_org_group_id_product_groups",
        ),
        ForeignKeyConstraint(
            ["service_id", "variant_id"],
            [f"{APP_SCHEMA}.service_variants.service_id", f"{APP_SCHEMA}.service_variants.id"],
            name="fk_service_product_mappings_service_variant",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(product_id IS NOT NULL)::int + (product_group_id IS NOT NULL)::int = 1", name="target"
        ),
        CheckConstraint("quantity_mode IN ('fixed','range','actual','excluded')", name="mode"),
        CheckConstraint("unit IS NULL OR unit IN ('g','ml','piece','kit')", name="unit"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("status IN ('draft','active','archived')", name="status"),
        CheckConstraint("source IN ('manual','import')", name="source"),
        CheckConstraint("status <> 'active' OR approved_at IS NOT NULL", name="approval"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    service_id: Mapped[uuid.UUID] = uuid_column()
    variant_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    product_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    product_group_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    quantity_mode: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    quantity_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    quantity_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    unit: Mapped[str | None] = mapped_column(String(8))
    effective_from: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=text("current_date")
    )
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="manual")
    source_reference: Mapped[str | None] = mapped_column(Text)
    # The original wording from the source (e.g. "15-20 gms", "DEPENDS"), kept verbatim for review.
    source_text: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "ix_service_product_mappings_service",
    ServiceProductMapping.organization_id,
    ServiceProductMapping.service_id,
)

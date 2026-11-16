from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column

SERVICE_STATUSES = ("draft", "active", "inactive", "archived")
AUDIENCES = ("all", "women", "men")
VARIANT_TYPES = ("standard", "hair_length", "area", "quantity", "other")


class ServiceCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "service_categories"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_service_categories_org_id"),
        CheckConstraint("status IN ('active','inactive','archived')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")


class Service(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A sellable service. Prices live on its variants (a service with no length tiers has one standard variant)."""

    __tablename__ = "services"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_services_org_id"),
        tenant_fk(
            "category_id", "service_categories", "fk_services_org_category_id_service_categories"
        ),
        CheckConstraint("audience IN ('all','women','men')", name="audience"),
        CheckConstraint("status IN ('draft','active','inactive','archived')", name="status"),
        CheckConstraint("source IN ('manual','import')", name="source"),
        CheckConstraint(
            "duration_minutes IS NULL OR (duration_minutes > 0 AND duration_minutes <= 1440)",
            name="duration",
        ),
        CheckConstraint("buffer_minutes >= 0 AND buffer_minutes <= 240", name="buffer"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    category_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    audience: Mapped[str] = mapped_column(String(10), nullable=False, server_default="all")
    description: Mapped[str | None] = mapped_column(Text)
    # NULL = duration not yet provided by the owner (open question P3-05); never guessed.
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    buffer_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_best_seller: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="manual")
    source_reference: Mapped[str | None] = mapped_column(Text)

    variants: Mapped[list[ServiceVariant]] = relationship(
        back_populates="service", order_by="ServiceVariant.sort_order"
    )


class ServiceVariant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A priced option of a service: hair length (Short/Medium/Long), area, quantity, or the standard option."""

    __tablename__ = "service_variants"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_service_variants_org_id"),
        UniqueConstraint("service_id", "id", name="uq_service_variants_service_id"),
        tenant_fk("service_id", "services", "fk_service_variants_org_service_id_services"),
        CheckConstraint(
            "variant_type IN ('standard','hair_length','area','quantity','other')", name="type"
        ),
        CheckConstraint("status IN ('draft','active','inactive','archived')", name="status"),
        CheckConstraint(
            "(regular_price IS NULL OR regular_price >= 0) AND (member_price IS NULL OR member_price >= 0)",
            name="prices",
        ),
        CheckConstraint("member_available OR member_price IS NULL", name="member"),
        CheckConstraint(
            "duration_minutes IS NULL OR (duration_minutes > 0 AND duration_minutes <= 1440)",
            name="duration",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    service_id: Mapped[uuid.UUID] = uuid_column()
    label: Mapped[str | None] = mapped_column(String(80))
    variant_type: Mapped[str] = mapped_column(String(20), nullable=False, server_default="standard")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # NULL price = not yet known (e.g. a menu entry with no price); never defaulted to 0.
    regular_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # member_available False = "NA" for members on the menu; member_price NULL with available True = unknown.
    member_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    member_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    # True for "onwards" prices whose final amount is set at service time (open question P6-08).
    is_starting_price: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")

    service: Mapped[Service] = relationship(back_populates="variants")


class BranchVariantOverride(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-branch availability and price override for one variant. NULL price = inherit the organization price."""

    __tablename__ = "branch_variant_overrides"
    __table_args__ = (
        UniqueConstraint("branch_id", "variant_id", name="uq_branch_variant_overrides_pair"),
        tenant_fk("branch_id", "branches", "fk_branch_variant_overrides_org_branch_id_branches"),
        tenant_fk(
            "variant_id",
            "service_variants",
            "fk_branch_variant_overrides_org_variant_id_service_variants",
        ),
        CheckConstraint("status IN ('active','archived')", name="status"),
        CheckConstraint(
            "(regular_price IS NULL OR regular_price >= 0) AND (member_price IS NULL OR member_price >= 0)",
            name="prices",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    variant_id: Mapped[uuid.UUID] = uuid_column()
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    regular_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    member_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")


Index("ix_services_category_id", Service.organization_id, Service.category_id)

__all__ = [
    "APP_SCHEMA",
    "AUDIENCES",
    "SERVICE_STATUSES",
    "VARIANT_TYPES",
    "BranchVariantOverride",
    "ForeignKeyConstraint",
    "Service",
    "ServiceCategory",
    "ServiceVariant",
]

"""Stage 11 models (mirror migration 0033): shelf zones and private shelf photos."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import _created_at, _tz, profile_column


class ShelfZone(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "shelf_zones"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_shelf_zones_org_id"),
        CheckConstraint(
            "x0 >= 0 AND y0 >= 0 AND x1 <= 1 AND y1 <= 1 AND x0 < x1 AND y0 < y1", name="box"
        ),
        CheckConstraint("status IN ('active','retired')", name="status"),
        tenant_fk("branch_id", "branches", "fk_shelf_zones_org_branch_id_branches"),
        tenant_fk("product_id", "products", "fk_shelf_zones_org_product_id_products"),
        Index(
            "uq_shelf_zones_active_name",
            "organization_id",
            "branch_id",
            "name",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    x0: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    y0: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    x1: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    y1: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = _created_at()


class ShelfPhoto(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "shelf_photos"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_shelf_photos_org_id"),
        CheckConstraint(
            "status IN ('queued','processing','done','rejected','failed')", name="status"
        ),
        CheckConstraint("width > 0 AND height > 0 AND byte_size > 0", name="size"),
        tenant_fk("branch_id", "branches", "fk_shelf_photos_org_branch_id_branches"),
        Index(
            "ix_shelf_photos_queue",
            "uploaded_at",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_shelf_photos_retention",
            "retain_until",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    storage_key: Mapped[str] = mapped_column(String(80), nullable=False)
    sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    quality: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="queued")
    reject_reason: Mapped[str | None] = mapped_column(String(40))
    error_code: Mapped[str | None] = mapped_column(String(60))
    model_version: Mapped[str | None] = mapped_column(String(80))
    uploaded_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    uploaded_at: Mapped[datetime] = _created_at()
    processed_at: Mapped[datetime | None] = _tz()
    retain_until: Mapped[datetime] = _tz(nullable=False)  # type: ignore[assignment]
    deleted_at: Mapped[datetime | None] = _tz()

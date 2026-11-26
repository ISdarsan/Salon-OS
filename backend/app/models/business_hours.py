"""Branch business hours: one row per (branch, weekday); open with a local interval, or explicitly closed (migration 0020)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Index,
    SmallInteger,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import profile_column


class BranchBusinessHours(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "branch_business_hours"
    __table_args__ = (
        UniqueConstraint("branch_id", "weekday", name="uq_branch_business_hours_branch_weekday"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
        CheckConstraint(
            "(is_open AND opens_at IS NOT NULL AND closes_at IS NOT NULL AND opens_at < closes_at) "
            "OR (NOT is_open AND opens_at IS NULL AND closes_at IS NULL)",
            name="times",
        ),
        tenant_fk("branch_id", "branches", "fk_branch_business_hours_org_branch_id_branches"),
        Index("ix_branch_business_hours_organization_id", "organization_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0 = Monday ... 6 = Sunday
    is_open: Mapped[bool] = mapped_column(nullable=False)
    opens_at: Mapped[time | None] = mapped_column(Time)
    closes_at: Mapped[time | None] = mapped_column(Time)
    updated_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class BranchClosure(UUIDPrimaryKeyMixin, Base):
    """A date range on which a branch is closed: a holiday or a one-off closure (migration 0022). Cancelled, never deleted."""

    __tablename__ = "branch_closures"
    __table_args__ = (
        CheckConstraint("kind IN ('holiday', 'closure')", name="kind"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status"),
        CheckConstraint("starts_on <= ends_on", name="dates"),
        CheckConstraint("length(btrim(reason)) >= 3", name="reason"),
        tenant_fk("branch_id", "branches", "fk_branch_closures_org_branch_id_branches"),
        Index("ix_branch_closures_organization_id", "organization_id"),
        Index(
            "ix_branch_closures_branch_dates",
            "branch_id",
            "starts_on",
            "ends_on",
            postgresql_where=text("status = 'active'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    created_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    cancelled_by: Mapped[uuid.UUID | None] = profile_column()
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

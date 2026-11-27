"""Stage 9 model: the churn verdict per customer (mirrors migration 0031).

Only `salonos_private.refresh_churn` writes it; people read it with `churn.view` at the branch of the last visit."""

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
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base
from app.models._helpers import tenant_fk, uuid_column


class ChurnStatus(Base):
    __tablename__ = "churn_status"
    __table_args__ = (
        CheckConstraint("rule IN ('gap_median','fixed_60')", name="rule"),
        CheckConstraint(
            "excluded_reason IS NULL OR excluded_reason = 'upcoming_booking'", name="excluded"
        ),
        CheckConstraint("excluded_reason IS NULL OR NOT at_risk", name="excluded_not_risk"),
        CheckConstraint("visits >= 1", name="visits"),
        ForeignKeyConstraint(
            ["organization_id", "customer_id"],
            [f"{APP_SCHEMA}.customers.organization_id", f"{APP_SCHEMA}.customers.id"],
            name="fk_churn_status_org_customer_id_customers",
            ondelete="CASCADE",
        ),
        tenant_fk("last_branch_id", "branches", "fk_churn_status_org_last_branch_id_branches"),
        Index("ix_churn_status_risk", "organization_id", "at_risk", "last_branch_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    customer_id: Mapped[uuid.UUID] = uuid_column(primary_key=True)
    last_branch_id: Mapped[uuid.UUID] = uuid_column()
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    visits: Mapped[int] = mapped_column(Integer, nullable=False)
    last_visit_date: Mapped[date] = mapped_column(Date, nullable=False)
    days_since: Mapped[int] = mapped_column(Integer, nullable=False)
    median_gap_days: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    threshold_days: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    rule: Mapped[str] = mapped_column(String(12), nullable=False)
    at_risk: Mapped[bool] = mapped_column(Boolean, nullable=False)
    excluded_reason: Mapped[str | None] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, nullable=False)

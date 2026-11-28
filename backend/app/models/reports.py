"""Phase 10 models: report insight settings. Mirrors migration 0013 (a test compares the two).

The Owner's thresholds for the deterministic insights. A rule can be enabled only when both thresholds are set (a
CHECK), so an unconfigured insight is disabled: no threshold is ever defaulted.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin
from app.models.scheduling import profile_column

RULE_KEYS = (
    "revenue_decline",
    "expense_increase",
    "cancellation_increase",
    "rating_decline",
    "complaint_increase",
    "wastage_increase",
    "expiry_loss_increase",
    "staff_productivity_change",
)


class ReportInsightSetting(TimestampMixin, Base):
    __tablename__ = "report_insight_settings"
    __table_args__ = (
        CheckConstraint(
            "rule_key IN (" + ", ".join(f"'{k}'" for k in RULE_KEYS) + ")", name="rule"
        ),
        CheckConstraint("change_percent IS NULL OR change_percent > 0", name="change"),
        CheckConstraint("min_sample IS NULL OR min_sample >= 1", name="sample"),
        CheckConstraint(
            "NOT enabled OR (change_percent IS NOT NULL AND min_sample IS NOT NULL)",
            name="enabled",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    rule_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    change_percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    min_sample: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[uuid.UUID | None] = profile_column()

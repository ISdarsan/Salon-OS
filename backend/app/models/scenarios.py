"""Stage 10 models (mirror migration 0032): business events, scenario cases and steps, shelf observations."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import _created_at, _tz, profile_column


class BusinessEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "business_events"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_business_events_org_id"),
        UniqueConstraint("organization_id", "dedupe_key", name="uq_business_events_key"),
        CheckConstraint("status IN ('pending','handled','skipped','failed')", name="status"),
        tenant_fk("branch_id", "branches", "fk_business_events_org_branch_id_branches"),
        Index(
            "ix_business_events_pending",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(30), nullable=False)
    subject_id: Mapped[uuid.UUID] = uuid_column()
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = _created_at()
    handled_at: Mapped[datetime | None] = _tz()


class ScenarioCase(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "scenario_cases"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_scenario_cases_org_id"),
        UniqueConstraint("event_id", name="uq_scenario_cases_event"),
        CheckConstraint("scenario IN ('S1','S2','S3','S4','S5')", name="scenario"),
        CheckConstraint("status IN ('open','queued','running','ready','failed')", name="status"),
        CheckConstraint("(status = 'open') = (started_by IS NULL)", name="started"),
        tenant_fk("branch_id", "branches", "fk_scenario_cases_org_branch_id_branches"),
        tenant_fk("event_id", "business_events", "fk_scenario_cases_org_event_id_business_events"),
        Index("ix_scenario_cases_branch", "organization_id", "branch_id", "status", "detected_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    event_id: Mapped[uuid.UUID] = uuid_column()
    scenario: Mapped[str] = mapped_column(String(2), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="open")
    findings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    detected_at: Mapped[datetime] = _created_at()
    started_by: Mapped[uuid.UUID | None] = profile_column()
    started_at: Mapped[datetime | None] = _tz()
    finished_at: Mapped[datetime | None] = _tz()


class ScenarioStep(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "scenario_steps"
    __table_args__ = (
        UniqueConstraint("case_id", "position", name="uq_scenario_steps_position"),
        CheckConstraint(
            "status IN ('queued','running','completed','failed','skipped')", name="status"
        ),
        tenant_fk("case_id", "scenario_cases", "fk_scenario_steps_org_case_id_scenario_cases"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    case_id: Mapped[uuid.UUID] = uuid_column()
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="queued")
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{APP_SCHEMA}.agent_runs.id", ondelete="RESTRICT")
    )
    started_at: Mapped[datetime | None] = _tz()
    finished_at: Mapped[datetime | None] = _tz()
    error_code: Mapped[str | None] = mapped_column(String(60))


class ShelfObservation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "shelf_observations"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_shelf_observations_org_id"),
        CheckConstraint("counted_units >= 0", name="counted"),
        CheckConstraint("source IN ('vision','manual')", name="source"),
        tenant_fk("branch_id", "branches", "fk_shelf_observations_org_branch_id_branches"),
        CheckConstraint("verified_units IS NULL OR verified_units >= 0", name="verified"),
        tenant_fk("product_id", "products", "fk_shelf_observations_org_product_id_products"),
        tenant_fk("photo_id", "shelf_photos", "fk_shelf_observations_org_photo_id_shelf_photos"),
        tenant_fk("zone_id", "shelf_zones", "fk_shelf_observations_org_zone_id_shelf_zones"),
        Index(
            "ix_shelf_observations_product",
            "organization_id",
            "branch_id",
            "product_id",
            "observed_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    product_id: Mapped[uuid.UUID] = uuid_column()
    counted_units: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    image_ref: Mapped[str | None] = mapped_column(String(300))
    model_version: Mapped[str | None] = mapped_column(String(80))
    observed_at: Mapped[datetime] = _created_at()
    created_by: Mapped[uuid.UUID | None] = profile_column()
    # Stage 11 (migration 0033): the evidence of a vision count and the person's verdict
    photo_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    zone_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    mean_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    boxes: Mapped[list[Any] | None] = mapped_column(JSONB)
    verified_units: Mapped[int | None] = mapped_column(Integer)
    verified_by: Mapped[uuid.UUID | None] = profile_column()
    verified_at: Mapped[datetime | None] = _tz()

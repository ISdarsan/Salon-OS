"""Phase 5 models: portal settings, account linking, consent records and privacy requests (mirror migration 0004)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import _created_at, _tz, profile_column


class OrganizationPortalSettings(TimestampMixin, Base):
    """Owner-controlled portal switches. No row means: self-registration off, no slot length (manual review)."""

    __tablename__ = "organization_portal_settings"
    __table_args__ = (
        CheckConstraint("slot_minutes IS NULL OR slot_minutes BETWEEN 5 AND 240", name="slot"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    self_registration_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    slot_minutes: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class CustomerLinkRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "customer_link_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_customer_link_requests_org_id"),
        tenant_fk(
            "customer_id", "customers", "fk_customer_link_requests_org_customer_id_customers"
        ),
        CheckConstraint("status IN ('pending','approved','rejected')", name="status"),
        CheckConstraint(
            "(status = 'pending' AND decided_by IS NULL AND decided_at IS NULL) OR "
            "(status <> 'pending' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decision",
        ),
        CheckConstraint("(status = 'approved') = (customer_id IS NOT NULL)", name="approved"),
        CheckConstraint("decided_by IS NULL OR decided_by <> profile_id", name="not_self"),
        Index("ix_customer_link_requests_profile", "profile_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="pending")
    # A snapshot at request time so reviewers can see who asked without needing access to user profiles.
    requester_name: Mapped[str | None] = mapped_column(String(200))
    requester_email: Mapped[str | None] = mapped_column(String(320))
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    customer_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = _tz()
    decision_note: Mapped[str | None] = mapped_column(Text)


class CustomerLinkCandidate(Base):
    __tablename__ = "customer_link_candidates"
    __table_args__ = (
        tenant_fk(
            "request_id",
            "customer_link_requests",
            "fk_customer_link_candidates_org_request_id_requests",
        ),
        tenant_fk(
            "customer_id", "customers", "fk_customer_link_candidates_org_customer_id_customers"
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = _created_at()


class ConsentVersion(UUIDPrimaryKeyMixin, Base):
    """An owner-authored consent text. Nothing is seeded; the system never supplies legal wording."""

    __tablename__ = "consent_versions"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_consent_versions_org_id"),
        UniqueConstraint(
            "organization_id", "purpose", "version", name="uq_consent_versions_version"
        ),
        CheckConstraint("status IN ('draft','published','retired')", name="status"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("status = 'draft' OR published_at IS NOT NULL", name="published"),
        CheckConstraint("purpose ~ '^[a-z][a-z0-9_]{1,58}$'", name="purpose"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    purpose: Mapped[str] = mapped_column(String(60), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="draft")
    published_at: Mapped[datetime | None] = _tz()
    published_by: Mapped[uuid.UUID | None] = profile_column()
    created_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = _created_at()


class CustomerConsent(UUIDPrimaryKeyMixin, Base):
    """Append-only: a withdrawal is a new row, never an edit."""

    __tablename__ = "customer_consents"
    __table_args__ = (
        tenant_fk("customer_id", "customers", "fk_customer_consents_org_customer_id_customers"),
        tenant_fk("version_id", "consent_versions", "fk_customer_consents_org_version_id_versions"),
        CheckConstraint("decision IN ('granted','withdrawn')", name="decision"),
        CheckConstraint("source IN ('portal','staff')", name="source"),
        Index("ix_customer_consents_customer", "organization_id", "customer_id", "recorded_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    version_id: Mapped[uuid.UUID] = uuid_column()
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    recorded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recorded_at: Mapped[datetime] = _created_at()


class PrivacyRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "privacy_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_privacy_requests_org_id"),
        tenant_fk("customer_id", "customers", "fk_privacy_requests_org_customer_id_customers"),
        CheckConstraint("kind IN ('access','deletion')", name="kind"),
        CheckConstraint(
            "status IN ('submitted','in_review','approved','rejected','fulfilled','cancelled')",
            name="status",
        ),
        Index("ix_privacy_requests_customer", "organization_id", "customer_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="submitted")
    customer_note: Mapped[str | None] = mapped_column(Text)
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = _tz()


class PrivacyRequestEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "privacy_request_events"
    __table_args__ = (
        tenant_fk(
            "request_id", "privacy_requests", "fk_privacy_request_events_org_request_id_requests"
        ),
        Index("ix_privacy_request_events_request", "organization_id", "request_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    request_id: Mapped[uuid.UUID] = uuid_column()
    from_status: Mapped[str | None] = mapped_column(String(12))
    to_status: Mapped[str] = mapped_column(String(12), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = _created_at()

"""Stage 4 models: one-time codes, address/phone counters and the notification outbox (mirror migration 0025).

These tables have no application-role policy that allows anything (forced RLS, deny-all). They are reached only through
the `salonos_private.public_*` definer functions and the expiry / outbox jobs, never through ORM queries in a request."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, UUIDPrimaryKeyMixin
from app.models._helpers import tenant_fk


class OtpChallenge(UUIDPrimaryKeyMixin, Base):
    """One sent code. Only an HMAC of it is stored; the database counts attempts and expiry."""

    __tablename__ = "otp_challenges"
    __table_args__ = (Index("ix_otp_challenges_phone", "phone_e164", "created_at"),)

    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False)
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    ip_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PublicRateEvent(Base):
    """One counted request (a code sent or checked), keyed by phone number or hashed address."""

    __tablename__ = "public_rate_events"
    __table_args__ = (Index("ix_public_rate_events_key", "bucket", "key", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(30), nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class NotificationOutbox(UUIDPrimaryKeyMixin, Base):
    """Messages waiting for a delivery provider. Never holds a one-time code."""

    __tablename__ = "notification_outbox"
    __table_args__ = (
        CheckConstraint("status IN ('pending','sent','failed','suppressed')", name="status"),
        CheckConstraint("category IN ('transactional','marketing')", name="category"),
        CheckConstraint(
            "category = 'transactional' OR customer_id IS NOT NULL", name="marketing_customer"
        ),
        CheckConstraint(
            "(status = 'suppressed') = (suppressed_reason IS NOT NULL)", name="suppressed"
        ),
        tenant_fk("customer_id", "customers", "fk_notification_outbox_org_customer_id_customers"),
        Index(
            "uq_notification_outbox_key",
            "organization_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "ix_notification_outbox_pending",
            "available_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    category: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="transactional"
    )
    template: Mapped[str] = mapped_column(String(60), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    last_error: Mapped[str | None] = mapped_column(String(200))
    suppressed_reason: Mapped[str | None] = mapped_column(String(40))
    recipient_phone: Mapped[str | None] = mapped_column(String(20))
    payload: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

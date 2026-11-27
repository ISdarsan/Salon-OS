"""Phase 9 models: complaints and customer reviews.

Mirrors migration 0012 (a test compares the two). Complaints (private, handled by management) and reviews (customer
feedback with moderation) are separate concepts: a complaint never becomes a review and a review is never published
outside the system by this module. Every row carries `organization_id` with composite foreign keys; messages,
responses and the two history tables are append-only (database triggers refuse updates and deletes), and the history
rows are written by database triggers so a status change cannot skip the trail.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    SmallInteger,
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

COMPLAINT_STATES = (
    "SUBMITTED",
    "UNDER_REVIEW",
    "ASSIGNED",
    "IN_PROGRESS",
    "WAITING_FOR_CUSTOMER",
    "RESOLVED",
    "REJECTED",
    "REOPENED",
    "CLOSED",
)
COMPLAINT_PRIORITIES = ("low", "normal", "high", "urgent")
REVIEW_STATES = ("PENDING", "PUBLISHED", "HIDDEN", "FLAGGED", "REJECTED")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class FeedbackSettings(TimestampMixin, Base):
    """One row per organization: the external public-review link (never rating-dependent) and the reopen window."""

    __tablename__ = "feedback_settings"
    __table_args__ = (
        CheckConstraint(
            "public_review_url IS NULL OR (public_review_url ~* '^https://[^ ]+$' "
            "AND length(public_review_url) <= 500)",
            name="review_url",
        ),
        CheckConstraint("complaint_reopen_days BETWEEN 1 AND 365", name="reopen_days"),
        CheckConstraint("complaint_first_response_hours BETWEEN 1 AND 720", name="first_hours"),
        CheckConstraint(
            "complaint_resolution_hours BETWEEN 1 AND 2160 "
            "AND complaint_resolution_hours >= complaint_first_response_hours",
            name="resolution_hours",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    public_review_url: Mapped[str | None] = mapped_column(String(500))
    complaint_reopen_days: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="14"
    )
    complaint_first_response_hours: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="24"
    )
    complaint_resolution_hours: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="72"
    )
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class FeedbackBranchSettings(TimestampMixin, Base):
    """Optional per-branch review link. NULL means: use the organization's link."""

    __tablename__ = "feedback_branch_settings"
    __table_args__ = (
        PrimaryKeyConstraint("organization_id", "branch_id", name="pk_feedback_branch_settings"),
        tenant_fk("branch_id", "branches", "fk_feedback_branch_settings_org_branch_id_branches"),
        CheckConstraint(
            "public_review_url IS NULL OR (public_review_url ~* '^https://[^ ]+$' "
            "AND length(public_review_url) <= 500)",
            name="review_url",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    public_review_url: Mapped[str | None] = mapped_column(String(500))
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class ComplaintCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner-configurable categories. Never deleted (deactivated instead); the defaults are created per organization."""

    __tablename__ = "complaint_categories"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_complaint_categories_org_id"),
        CheckConstraint("length(btrim(name)) > 0", name="name"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = profile_column()


class Review(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A customer's rating of one completed appointment. The original rating and text are kept forever."""

    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_reviews_org_id"),
        tenant_fk("branch_id", "branches", "fk_reviews_org_branch_id_branches"),
        tenant_fk("customer_id", "customers", "fk_reviews_org_customer_id_customers"),
        tenant_fk("appointment_id", "appointments", "fk_reviews_org_appointment_id_appointments"),
        tenant_fk("service_id", "services", "fk_reviews_org_service_id_services"),
        tenant_fk("staff_id", "staff_members", "fk_reviews_org_staff_id_staff_members"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating"),
        CheckConstraint("original_rating BETWEEN 1 AND 5", name="original_rating"),
        CheckConstraint(f"status IN {_in(REVIEW_STATES)}", name="status"),
        CheckConstraint("edit_count BETWEEN 0 AND 1", name="edit_count"),
        CheckConstraint("feedback IS NULL OR length(feedback) <= 4000", name="feedback_length"),
        Index("ix_reviews_branch_created", "organization_id", "branch_id", "created_at"),
        Index("ix_reviews_staff", "organization_id", "staff_id"),
        Index("ix_reviews_customer", "organization_id", "customer_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID] = uuid_column()
    service_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    feedback: Mapped[str | None] = mapped_column(Text)
    original_rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    original_feedback: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="PENDING")
    edit_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    edited_at: Mapped[datetime | None] = _tz()
    withdrawn_at: Mapped[datetime | None] = _tz()
    created_by: Mapped[uuid.UUID | None] = profile_column()


class Complaint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A private complaint. Internal notes live in `complaint_messages` (visibility 'internal') and are never shown to the customer."""

    __tablename__ = "complaints"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_complaints_org_id"),
        tenant_fk("branch_id", "branches", "fk_complaints_org_branch_id_branches"),
        tenant_fk("customer_id", "customers", "fk_complaints_org_customer_id_customers"),
        tenant_fk(
            "appointment_id", "appointments", "fk_complaints_org_appointment_id_appointments"
        ),
        tenant_fk("service_id", "services", "fk_complaints_org_service_id_services"),
        tenant_fk(
            "assigned_staff_id",
            "staff_members",
            "fk_complaints_org_assigned_staff_id_staff_members",
        ),
        tenant_fk(
            "category_id",
            "complaint_categories",
            "fk_complaints_org_category_id_complaint_categories",
        ),
        tenant_fk("review_id", "reviews", "fk_complaints_org_review_id_reviews"),
        CheckConstraint(f"status IN {_in(COMPLAINT_STATES)}", name="status"),
        CheckConstraint(f"priority IN {_in(COMPLAINT_PRIORITIES)}", name="priority"),
        CheckConstraint("submitted_via IN ('customer','staff','system')", name="submitted_via"),
        CheckConstraint("escalation_level BETWEEN 0 AND 2", name="escalation_level"),
        Index(
            "uq_complaints_review",
            "organization_id",
            "review_id",
            unique=True,
            postgresql_where=text("review_id IS NOT NULL"),
        ),
        Index(
            "ix_complaints_sla",
            "organization_id",
            "resolution_due_at",
            postgresql_where=text(
                "status IN ('SUBMITTED','UNDER_REVIEW','ASSIGNED','IN_PROGRESS','REOPENED')"
            ),
        ),
        CheckConstraint("length(btrim(subject)) > 0", name="subject"),
        CheckConstraint("length(btrim(description)) > 0", name="description"),
        CheckConstraint("length(description) <= 4000", name="description_length"),
        CheckConstraint("reopen_count >= 0", name="reopen_count"),
        CheckConstraint(
            "status NOT IN ('RESOLVED','REJECTED') OR length(btrim(coalesce(resolution_notes, ''))) > 0",
            name="resolution_notes",
        ),
        Index("ix_complaints_branch_status", "organization_id", "branch_id", "status"),
        Index("ix_complaints_customer", "organization_id", "customer_id"),
        Index("ix_complaints_assigned", "organization_id", "assigned_staff_id"),
        Index("ix_complaints_submitted", "organization_id", "submitted_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    service_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    assigned_staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    category_id: Mapped[uuid.UUID] = uuid_column()
    review_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(8), nullable=False, server_default="normal")
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="SUBMITTED")
    submitted_via: Mapped[str] = mapped_column(
        String(10), nullable=False, server_default="customer"
    )
    due_at: Mapped[datetime | None] = _tz()
    submitted_at: Mapped[datetime] = _created_at()
    assigned_at: Mapped[datetime | None] = _tz()
    assigned_by: Mapped[uuid.UUID | None] = profile_column()
    resolved_at: Mapped[datetime | None] = _tz()
    resolved_by: Mapped[uuid.UUID | None] = profile_column()
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = _tz()
    closed_by: Mapped[uuid.UUID | None] = profile_column()
    reopened_at: Mapped[datetime | None] = _tz()
    reopen_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    first_response_due_at: Mapped[datetime | None] = _tz()
    resolution_due_at: Mapped[datetime | None] = _tz()
    first_response_at: Mapped[datetime | None] = _tz()
    escalation_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    escalated_at: Mapped[datetime | None] = _tz()
    created_by: Mapped[uuid.UUID | None] = profile_column()
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class ComplaintMessage(UUIDPrimaryKeyMixin, Base):
    """Append-only. visibility 'customer' is part of the conversation the customer sees; 'internal' is never shown to them."""

    __tablename__ = "complaint_messages"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_complaint_messages_org_branch_id_branches"),
        tenant_fk(
            "complaint_id", "complaints", "fk_complaint_messages_org_complaint_id_complaints"
        ),
        CheckConstraint("visibility IN ('customer','internal')", name="visibility"),
        CheckConstraint("author_role IN ('customer','staff')", name="author_role"),
        CheckConstraint(
            "author_role = 'staff' OR visibility = 'customer'", name="customer_visible"
        ),
        CheckConstraint("length(btrim(body)) > 0 AND length(body) <= 4000", name="body"),
        Index("ix_complaint_messages_complaint", "organization_id", "complaint_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    complaint_id: Mapped[uuid.UUID] = uuid_column()
    visibility: Mapped[str] = mapped_column(String(10), nullable=False)
    author_role: Mapped[str] = mapped_column(String(10), nullable=False)
    author_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class ComplaintStatusHistory(UUIDPrimaryKeyMixin, Base):
    """Written only by the database trigger on `complaints`. Never updated or deleted."""

    __tablename__ = "complaint_status_history"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_complaint_status_history_org_branch_id_branches"),
        tenant_fk(
            "complaint_id", "complaints", "fk_complaint_status_history_org_complaint_id_complaints"
        ),
        Index(
            "ix_complaint_status_history_complaint", "organization_id", "complaint_id", "created_at"
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    complaint_id: Mapped[uuid.UUID] = uuid_column()
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    actor: Mapped[uuid.UUID | None] = profile_column()
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class ReviewResponse(UUIDPrimaryKeyMixin, Base):
    """A management response. Append-only: the customer's original feedback is never overwritten."""

    __tablename__ = "review_responses"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_review_responses_org_branch_id_branches"),
        tenant_fk("review_id", "reviews", "fk_review_responses_org_review_id_reviews"),
        CheckConstraint("length(btrim(body)) > 0 AND length(body) <= 2000", name="body"),
        Index("ix_review_responses_review", "organization_id", "review_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    review_id: Mapped[uuid.UUID] = uuid_column()
    author_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class ReviewModerationHistory(UUIDPrimaryKeyMixin, Base):
    """Written only by the database trigger on `reviews`. Never updated or deleted."""

    __tablename__ = "review_moderation_history"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_review_moderation_history_org_branch_id_branches"),
        tenant_fk("review_id", "reviews", "fk_review_moderation_history_org_review_id_reviews"),
        Index("ix_review_moderation_history_review", "organization_id", "review_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    review_id: Mapped[uuid.UUID] = uuid_column()
    from_status: Mapped[str | None] = mapped_column(String(12))
    to_status: Mapped[str] = mapped_column(String(12), nullable=False)
    actor: Mapped[uuid.UUID | None] = profile_column()
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class ReviewInvite(UUIDPrimaryKeyMixin, Base):
    """One signed, expiring, single-use review link per completed and billed appointment (no account needed)."""

    __tablename__ = "review_invites"
    __table_args__ = (
        UniqueConstraint("organization_id", "appointment_id", name="uq_review_invites_appointment"),
        tenant_fk("branch_id", "branches", "fk_review_invites_org_branch_id_branches"),
        tenant_fk(
            "appointment_id", "appointments", "fk_review_invites_org_appointment_id_appointments"
        ),
        tenant_fk("customer_id", "customers", "fk_review_invites_org_customer_id_customers"),
        tenant_fk("review_id", "reviews", "fk_review_invites_org_review_id_reviews"),
        CheckConstraint("(used_at IS NULL) = (review_id IS NULL)", name="used"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID] = uuid_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = _tz()
    review_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    created_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    created_at: Mapped[datetime] = _created_at()

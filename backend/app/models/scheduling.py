"""Phase 4 models: customers, appointments, schedules, attendance, leave and notifications.

Mirrors migration 0003 (a test compares the two). Nothing business-specific is defaulted: durations, shift
times, grace periods and leave entitlements are absent by design.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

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
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column


def profile_column(*, nullable: bool = True) -> Mapped[uuid.UUID | None]:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=nullable,
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)


def _tz(nullable: bool = True) -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True), nullable=nullable)


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Someone who books or walks in. Needs no login: user_profile_id is set only for customer-portal accounts."""

    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_customers_org_id"),
        CheckConstraint("status IN ('active','inactive','archived')", name="status"),
        Index("ix_customers_org_name", "organization_id", "full_name"),
        CheckConstraint(
            "phone_e164 IS NULL OR phone_e164 ~ '^\+[1-9][0-9]{7,14}$'", name="phone_e164"
        ),
        Index(
            "ix_customers_org_phone_e164",
            "organization_id",
            "phone_e164",
            postgresql_where=text("phone_e164 IS NOT NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    # The identity key (Stage 4): set by a database trigger when `phone` is a valid E.164 number; shared by every branch.
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    identity_conflict: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    email: Mapped[str | None] = mapped_column(String(320))
    notes: Mapped[str | None] = mapped_column(Text)
    user_profile_id: Mapped[uuid.UUID | None] = profile_column()
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID | None] = profile_column()


class Appointment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_appointments_org_id"),
        tenant_fk("branch_id", "branches", "fk_appointments_org_branch_id_branches"),
        tenant_fk("customer_id", "customers", "fk_appointments_org_customer_id_customers"),
        tenant_fk("staff_id", "staff_members", "fk_appointments_org_staff_id_staff_members"),
        tenant_fk(
            "requested_staff_id",
            "staff_members",
            "fk_appointments_org_requested_staff_id_staff_members",
        ),
        CheckConstraint(
            "status IN ('PENDING','CONFIRMED','IN_PROGRESS','COMPLETED','CANCELLED','NO_SHOW','REJECTED','EXPIRED')",
            name="status",
        ),
        CheckConstraint("source IN ('internal','customer','walk_in')", name="source"),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="times"),
        Index("ix_appointments_branch_start", "organization_id", "branch_id", "starts_at"),
        Index("ix_appointments_staff_start", "staff_id", "starts_at"),
        Index("ix_appointments_customer", "organization_id", "customer_id"),
        Index(
            "ix_appointments_pending_expiry",
            "expires_at",
            postgresql_where=text("status = 'PENDING' AND expires_at IS NOT NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    customer_id: Mapped[uuid.UUID] = uuid_column()
    staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    requested_staff_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    source: Mapped[str] = mapped_column(String(12), nullable=False, server_default="internal")
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="PENDING")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = _tz()
    needs_manual_scheduling: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    arrival_at: Mapped[datetime | None] = _tz()
    started_at: Mapped[datetime | None] = _tz()
    completed_at: Mapped[datetime | None] = _tz()
    confirmed_by: Mapped[uuid.UUID | None] = profile_column()
    confirmed_at: Mapped[datetime | None] = _tz()
    expires_at: Mapped[datetime | None] = _tz()
    cancelled_reason: Mapped[str | None] = mapped_column(Text)
    customer_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = profile_column()


class AppointmentService(UUIDPrimaryKeyMixin, Base):
    """A service on an appointment, with the duration known at booking time (NULL when unconfirmed)."""

    __tablename__ = "appointment_services"
    __table_args__ = (
        tenant_fk(
            "appointment_id",
            "appointments",
            "fk_appointment_services_org_appointment_id_appointments",
        ),
        tenant_fk("service_id", "services", "fk_appointment_services_org_service_id_services"),
        ForeignKeyConstraint(
            ["service_id", "variant_id"],
            [f"{APP_SCHEMA}.service_variants.service_id", f"{APP_SCHEMA}.service_variants.id"],
            name="fk_appointment_services_service_variant",
            ondelete="RESTRICT",
        ),
        CheckConstraint("duration_minutes IS NULL OR duration_minutes > 0", name="duration"),
        CheckConstraint("buffer_minutes >= 0", name="buffer"),
        Index("ix_appointment_services_appointment", "organization_id", "appointment_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    appointment_id: Mapped[uuid.UUID] = uuid_column()
    service_id: Mapped[uuid.UUID] = uuid_column()
    variant_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    buffer_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()


class AppointmentStatusHistory(UUIDPrimaryKeyMixin, Base):
    """Append-only trail of everything that happened to a booking."""

    __tablename__ = "appointment_status_history"
    __table_args__ = (
        tenant_fk(
            "appointment_id",
            "appointments",
            "fk_appointment_status_history_org_appointment_id_appointments",
        ),
        tenant_fk("branch_id", "branches", "fk_appointment_status_history_org_branch_id_branches"),
        CheckConstraint(
            "event_type IN ('created','confirmed','rejected','status_changed','rescheduled',"
            "'edited','assigned','change_requested')",
            name="event",
        ),
        Index(
            "ix_appointment_status_history_appointment",
            "organization_id",
            "appointment_id",
            "created_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID] = uuid_column()
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(12))
    to_status: Mapped[str | None] = mapped_column(String(12))
    from_starts_at: Mapped[datetime | None] = _tz()
    to_starts_at: Mapped[datetime | None] = _tz()
    reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = _created_at()


class AppointmentInternalNote(UUIDPrimaryKeyMixin, Base):
    """Staff-only notes, kept apart from the customer's own note so a customer-facing read can never include them."""

    __tablename__ = "appointment_internal_notes"
    __table_args__ = (
        tenant_fk(
            "appointment_id",
            "appointments",
            "fk_appointment_internal_notes_org_appointment_id_appointments",
        ),
        tenant_fk("branch_id", "branches", "fk_appointment_internal_notes_org_branch_id_branches"),
        CheckConstraint("length(btrim(body)) > 0", name="body"),
        Index(
            "ix_appointment_internal_notes_appointment",
            "organization_id",
            "appointment_id",
            "created_at",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    appointment_id: Mapped[uuid.UUID] = uuid_column()
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = _created_at()


class StaffSchedule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Recurring weekly working hours (ISO weekday 1=Monday..7=Sunday) in the branch's local time."""

    __tablename__ = "staff_schedules"
    __table_args__ = (
        UniqueConstraint("id", "branch_id", name="uq_staff_schedules_id_branch"),
        tenant_fk("staff_id", "staff_members", "fk_staff_schedules_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_staff_schedules_org_branch_id_branches"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="weekday"),
        CheckConstraint("end_time > start_time", name="times"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="dates"),
        CheckConstraint("status IN ('active','archived')", name="status"),
        Index("ix_staff_schedules_staff", "organization_id", "staff_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID | None] = profile_column()


class StaffScheduleBreak(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "staff_schedule_breaks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["schedule_id", "branch_id"],
            [f"{APP_SCHEMA}.staff_schedules.id", f"{APP_SCHEMA}.staff_schedules.branch_id"],
            name="fk_staff_schedule_breaks_schedule_branch",
            ondelete="RESTRICT",
        ),
        CheckConstraint("end_time > start_time", name="times"),
        Index("ix_staff_schedule_breaks_schedule", "schedule_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    schedule_id: Mapped[uuid.UUID] = uuid_column()
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()


class StaffScheduleOverride(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One-off change for a single date: a day off or different hours."""

    __tablename__ = "staff_schedule_overrides"
    __table_args__ = (
        tenant_fk(
            "staff_id", "staff_members", "fk_staff_schedule_overrides_org_staff_id_staff_members"
        ),
        tenant_fk("branch_id", "branches", "fk_staff_schedule_overrides_org_branch_id_branches"),
        CheckConstraint("kind IN ('day_off','custom_hours')", name="kind"),
        CheckConstraint(
            "(kind = 'day_off' AND start_time IS NULL AND end_time IS NULL) OR "
            "(kind = 'custom_hours' AND start_time IS NOT NULL AND end_time IS NOT NULL AND end_time > start_time)",
            name="times",
        ),
        CheckConstraint("status IN ('active','cancelled')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    start_time: Mapped[time | None] = mapped_column(Time)
    end_time: Mapped[time | None] = mapped_column(Time)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID | None] = profile_column()


class AttendanceRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One attendance session. Location columns exist for the postponed geofence enhancement and are NOT collected yet."""

    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_attendance_records_org_id"),
        tenant_fk("staff_id", "staff_members", "fk_attendance_records_org_staff_id_staff_members"),
        tenant_fk("branch_id", "branches", "fk_attendance_records_org_branch_id_branches"),
        CheckConstraint(
            "status IN ('PRESENT','ABSENT','LATE','HALF_DAY','ON_LEAVE','PENDING_REVIEW')",
            name="status",
        ),
        CheckConstraint("source IN ('self','manual')", name="source"),
        CheckConstraint(
            "location_status IN ('not_collected','unverified','verified','outside_geofence','exception')",
            name="location",
        ),
        CheckConstraint(
            "punched_out_at IS NULL OR (punched_in_at IS NOT NULL AND punched_out_at > punched_in_at)",
            name="punches",
        ),
        CheckConstraint(
            "status NOT IN ('PRESENT','LATE','HALF_DAY') OR punched_in_at IS NOT NULL",
            name="presence",
        ),
        Index(
            "ix_attendance_records_branch_date", "organization_id", "branch_id", "attendance_date"
        ),
        Index("ix_attendance_records_staff_date", "staff_id", "attendance_date"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    attendance_date: Mapped[date] = mapped_column(Date, nullable=False)
    punched_in_at: Mapped[datetime | None] = _tz()
    punched_out_at: Mapped[datetime | None] = _tz()
    status: Mapped[str] = mapped_column(String(14), nullable=False, server_default="PRESENT")
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="self")
    location_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="not_collected"
    )
    location_latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    location_longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    location_accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = profile_column()


class AttendanceCorrection(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "attendance_corrections"
    __table_args__ = (
        tenant_fk(
            "attendance_id",
            "attendance_records",
            "fk_attendance_corrections_org_attendance_id_attendance_records",
        ),
        tenant_fk("branch_id", "branches", "fk_attendance_corrections_org_branch_id_branches"),
        CheckConstraint("length(btrim(reason)) >= 3", name="reason"),
        Index("ix_attendance_corrections_attendance", "organization_id", "attendance_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    attendance_id: Mapped[uuid.UUID] = uuid_column()
    corrected_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    before_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    after_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = _created_at()


class LeaveType(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner-defined (nothing seeded, no entitlements or balances)."""

    __tablename__ = "leave_types"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_leave_types_org_id"),
        CheckConstraint("status IN ('active','inactive')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    requires_attachment: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="active")
    # Phase 8 (migration 0010): approved leave of an unpaid type reduces salary; paid leave does not.
    is_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class LeaveRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        tenant_fk("staff_id", "staff_members", "fk_leave_requests_org_staff_id_staff_members"),
        tenant_fk(
            "leave_type_id", "leave_types", "fk_leave_requests_org_leave_type_id_leave_types"
        ),
        CheckConstraint("end_date >= start_date", name="dates"),
        CheckConstraint(
            "status IN ('PENDING','MANAGER_APPROVED','APPROVED','REJECTED','CANCELLED')",
            name="status",
        ),
        CheckConstraint(
            "(status <> 'MANAGER_APPROVED' OR (first_decided_by IS NOT NULL AND first_decided_at IS NOT NULL)) "
            "AND (first_decided_by IS NULL OR first_decided_by <> requested_by)",
            name="first_step",
        ),
        CheckConstraint(
            "status NOT IN ('APPROVED','REJECTED') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decision",
        ),
        CheckConstraint(
            "decided_by IS NULL OR decided_by <> requested_by", name="no_self_approval"
        ),
        Index("ix_leave_requests_staff", "organization_id", "staff_id", "start_date"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    leave_type_id: Mapped[uuid.UUID] = uuid_column()
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    attachment_reference: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="PENDING")
    requested_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = _tz()
    manager_comment: Mapped[str | None] = mapped_column(Text)
    # two-step leave (migration 0035): the Manager's first approval; decided_* is the final one (HR or Admin)
    first_decided_by: Mapped[uuid.UUID | None] = profile_column()
    first_decided_at: Mapped[datetime | None] = _tz()
    first_comment: Mapped[str | None] = mapped_column(Text)


class Notification(UUIDPrimaryKeyMixin, Base):
    """In-app notification. Delivery providers (SMS, WhatsApp, email, push) are not configured; channel is 'in_app' only."""

    __tablename__ = "notifications"
    __table_args__ = (
        tenant_fk("branch_id", "branches", "fk_notifications_org_branch_id_branches"),
        CheckConstraint("channel IN ('in_app')", name="channel"),
        Index("ix_notifications_recipient", "recipient_profile_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    recipient_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    resource_type: Mapped[str | None] = mapped_column(String(40))
    resource_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    channel: Mapped[str] = mapped_column(String(10), nullable=False, server_default="in_app")
    read_at: Mapped[datetime | None] = _tz()
    created_by: Mapped[uuid.UUID | None] = profile_column()
    created_at: Mapped[datetime] = _created_at()

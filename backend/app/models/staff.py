from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column


class StaffDesignation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Owner-defined job titles (stylist, senior stylist, beautician, ...). Nothing is seeded (open question P3-08)."""

    __tablename__ = "staff_designations"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_staff_designations_org_id"),
        CheckConstraint("status IN ('active','inactive','archived')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")


class StaffMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An employee record. Optionally linked to a login (user_profile). No salary or HR documents (Phase 8)."""

    __tablename__ = "staff_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_staff_members_org_id"),
        tenant_fk(
            "designation_id",
            "staff_designations",
            "fk_staff_members_org_designation_id_staff_designations",
        ),
        CheckConstraint("status IN ('active','inactive','archived')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    designation_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    user_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=True,
    )
    phone: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(320))
    joined_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")


class StaffBranchAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "staff_branch_assignments"
    __table_args__ = (
        UniqueConstraint("staff_id", "branch_id", name="uq_staff_branch_assignments_pair"),
        tenant_fk(
            "staff_id", "staff_members", "fk_staff_branch_assignments_org_staff_id_staff_members"
        ),
        tenant_fk("branch_id", "branches", "fk_staff_branch_assignments_org_branch_id_branches"),
        CheckConstraint("status IN ('active','ended')", name="status"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = uuid_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")


class StaffServiceSkill(Base):
    """A service the staff member can perform. Removal sets is_active=false (no deletes)."""

    __tablename__ = "staff_service_skills"
    __table_args__ = (
        tenant_fk(
            "staff_id", "staff_members", "fk_staff_service_skills_org_staff_id_staff_members"
        ),
        tenant_fk("service_id", "services", "fk_staff_service_skills_org_service_id_services"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    staff_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


Index(
    "ix_staff_branch_assignments_branch",
    StaffBranchAssignment.organization_id,
    StaffBranchAssignment.branch_id,
)

# A staff member belongs to exactly one branch at a time (master prompt section 2; migration 0023).
Index(
    "uq_staff_one_active_branch",
    StaffBranchAssignment.staff_id,
    unique=True,
    postgresql_where=text("status = 'active'"),
)

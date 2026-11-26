from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin


class Permission(UUIDPrimaryKeyMixin, Base):
    """A fine-grained capability, e.g. `branch.manage`. Reference data seeded by migrations."""

    __tablename__ = "permissions"

    key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A named bundle of permissions. New roles (e.g. receptionist) are rows, not code changes."""

    __tablename__ = "roles"

    key: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300))
    # Which scopes a membership with this role may have (see membership scope trigger).
    allows_org_wide: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    allows_branch_scoped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    # Retired roles (Receptionist, Accountant) cannot be newly assigned; existing memberships keep working.
    is_assignable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # Roles a non-owner (a delegate) may grant or change: only `staff`. Everything else is Owner-only.
    grantable_by_delegate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # NULL for business roles. A technical permission add-on names the base role (staff or branch_manager) that the same
    # person must hold, active, at the same branch (migration 0014). Add-ons are never shown as business roles.
    addon_base_role: Mapped[str | None] = mapped_column(String(60))

    permissions: Mapped[list[Permission]] = relationship(secondary=f"{APP_SCHEMA}.role_permissions")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.roles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.permissions.id", ondelete="CASCADE"),
        primary_key=True,
    )


class RolePermissionSwitch(Base):
    """The Admin's per-organization switch: one permission on or off for one role (migration 0023).

    A row with enabled=false removes a permission the role bundle grants; enabled=true adds one it does not.
    Never-delegable permissions cannot be switched on and the owner role cannot be switched (database trigger)."""

    __tablename__ = "role_permission_switches"
    __table_args__ = (
        CheckConstraint("length(btrim(reason)) >= 3", name="reason"),
        Index("ix_role_permission_switches_organization_id", "organization_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.roles.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.permissions.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

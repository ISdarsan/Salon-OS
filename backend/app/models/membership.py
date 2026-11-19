from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.organization import Organization
    from app.models.role import Role
    from app.models.user_profile import UserProfile


class Membership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Grants a user a role within an organization, optionally limited to one branch.

    branch_id NULL  -> organization-wide grant
    branch_id set   -> grant limited to that branch (which must belong to the organization)
    """

    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="status"),
        # Composite FK: the branch must belong to the same organization. Skipped when branch_id is NULL.
        ForeignKeyConstraint(
            ["organization_id", "branch_id"],
            [f"{APP_SCHEMA}.branches.organization_id", f"{APP_SCHEMA}.branches.id"],
            name="fk_memberships_org_branch_branches",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_memberships_org_wide",
            "user_id",
            "organization_id",
            "role_id",
            unique=True,
            postgresql_where=text("branch_id IS NULL"),
        ),
        Index(
            "uq_memberships_branch_scoped",
            "user_id",
            "organization_id",
            "branch_id",
            "role_id",
            unique=True,
            postgresql_where=text("branch_id IS NOT NULL"),
        ),
        Index("ix_memberships_user_id", "user_id"),
        Index("ix_memberships_organization_id", "organization_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.user_profiles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.roles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    # Delegation lifecycle (migration 0009): true only while a Staff-administration delegation is suspended BECAUSE its
    # parent Manager membership is suspended. Written by a database trigger only; callers cannot set it.
    suspended_by_parent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    organization: Mapped[Organization] = relationship(back_populates="memberships")
    user: Mapped[UserProfile] = relationship(back_populates="memberships")
    role: Mapped[Role] = relationship()

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.organization import Organization


class Branch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A physical salon location. Names and codes are data, never hard-coded."""

    __tablename__ = "branches"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'inactive', 'archived')", name="status"),
        UniqueConstraint("organization_id", "branch_code", name="uq_branches_org_code"),
        # Lets other tables reference (organization_id, id) so a child row can never point at a
        # branch belonging to a different organization.
        UniqueConstraint("organization_id", "id", name="uq_branches_org_id"),
        Index("ix_branches_organization_id", "organization_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    branch_code: Mapped[str] = mapped_column(String(40), nullable=False)
    address: Mapped[str | None] = mapped_column(String(500))
    city: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")

    organization: Mapped[Organization] = relationship(back_populates="branches")

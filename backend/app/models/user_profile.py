from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.membership import Membership


class UserProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Application-side profile of a Supabase Auth identity.

    Supabase Auth owns credentials and identities; `auth_user_id` is the JWT `sub` claim. It is
    deliberately not a foreign key to auth.users so the schema stays independent of Supabase's
    managed tables.
    """

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended', 'archived')", name="status"),
    )

    auth_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")

    memberships: Mapped[list[Membership]] = relationship(back_populates="user")

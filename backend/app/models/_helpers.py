"""Small builders shared by the Phase 3 models."""

import uuid

from sqlalchemy import ForeignKey, ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA


def organization_column() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )


def uuid_column(*, nullable: bool = False, primary_key: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), nullable=nullable, primary_key=primary_key)


def tenant_fk(column: str, parent: str, name: str) -> ForeignKeyConstraint:
    """Composite foreign key (organization_id, <column>) -> <parent>(organization_id, id).

    The child row can then never point at a parent that belongs to a different organization.
    """
    return ForeignKeyConstraint(
        ["organization_id", column],
        [f"{APP_SCHEMA}.{parent}.organization_id", f"{APP_SCHEMA}.{parent}.id"],
        name=name,
        ondelete="RESTRICT",
    )

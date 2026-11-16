import uuid
from datetime import datetime

from sqlalchemy import DateTime, MetaData, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# All SalonOS tables live in a dedicated schema. It is not exposed through Supabase's Data API
# (which only exposes configured schemas, `public` by default), and Supabase's default privileges
# for `public` do not apply to it.
APP_SCHEMA = "salonos"
PRIVATE_SCHEMA = "salonos_private"

# Deterministic constraint names keep Alembic migrations stable and reviewable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=APP_SCHEMA, naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class TimestampMixin:
    """created_at / updated_at. updated_at is maintained by a database trigger."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


def alembic_include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Shared by alembic/env.py and the model-vs-migration test.

    * Only tables in our own schema are managed (never Supabase-managed schemas).
    * Partial/expression unique indexes (named ``ux_*``) are created in the migrations as raw SQL because
      Alembic cannot faithfully compare them; dedicated tests assert they exist and behave.
    """
    if type_ == "table":
        return getattr(obj, "schema", None) == APP_SCHEMA
    return not (type_ == "index" and (name or "").startswith("ux_"))

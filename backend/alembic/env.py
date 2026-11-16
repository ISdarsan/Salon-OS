"""Alembic environment.

The database URL comes from application settings (DATABASE_URL), or from
`config.attributes["database_url"]` when migrations are driven programmatically (tests).
Migrations must run as the owner role (e.g. Supabase's `postgres`), never as `salonos_app`.
"""

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool, text

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import get_settings
from app.db.base import APP_SCHEMA, Base

config = context.config

if config.config_file_name is not None and not config.attributes.get("skip_logging_config"):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata
VERSION_TABLE = "alembic_version"
# Keep Alembic's bookkeeping out of `public` (which Supabase exposes through its Data API).
VERSION_SCHEMA = "salonos_alembic"


def _database_url() -> str:
    override = config.attributes.get("database_url")
    if override:
        return str(override)
    url = get_settings().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not set; cannot run migrations.")
    return url.get_secret_value()


def _include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    # Only manage objects in our own schema; never touch Supabase-managed schemas.
    schema = getattr(obj, "schema", None)
    if type_ == "table":
        return schema == APP_SCHEMA
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_schemas=True,
        include_object=_include_object,
        version_table=VERSION_TABLE,
        version_table_schema=VERSION_SCHEMA,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {VERSION_SCHEMA}"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_schemas=True,
            include_object=_include_object,
            version_table=VERSION_TABLE,
            version_table_schema=VERSION_SCHEMA,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

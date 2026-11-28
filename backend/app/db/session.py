"""Database engine and request-scoped transactions with Row Level Security context.

How isolation is enforced for every user-facing request:

1. The API verifies the caller's JWT first (see app.core.security).
2. `Database.transaction(auth_user_id)` opens ONE transaction and, inside it,
   * `SET LOCAL ROLE <restricted role>` - the role is NOBYPASSRLS, so RLS policies apply even
     though the pooled connection logged in as the schema owner;
   * `set_config('app.auth_user_id', <verified sub>, true)` - transaction-local, so it is discarded
     automatically at COMMIT/ROLLBACK and can never leak to the next request that reuses the pooled
     connection. Policies read it through salonos_private.auth_user_id().
3. If the request is unauthenticated the setting is empty and every policy denies access.

Admin access (migrations, CLI, readiness probe) uses `admin_connection()` and is never reachable
from request handlers that act on behalf of a user.
"""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)


class Database:
    def __init__(
        self,
        url: str,
        *,
        app_role: str,
        pool_size: int = 5,
        max_overflow: int = 5,
        public_role: str = "salonos_public",
    ) -> None:
        self.app_role = app_role
        self.public_role = public_role
        self.engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=pool_size,
            max_overflow=max_overflow,
            # Required for Supabase's transaction-mode pooler (PgBouncer): no server-side prepared
            # statements. Harmless for direct connections.
            connect_args={"prepare_threshold": None},
        )

    @contextmanager
    def transaction(self, auth_user_id: uuid.UUID | None) -> Iterator[Session]:
        """One RLS-enforced transaction. Commits on success, rolls back on any exception."""
        with (
            Session(self.engine, expire_on_commit=False, autoflush=False) as session,
            session.begin(),
        ):
            self._apply_context(session, auth_user_id)
            try:
                yield session
            except SQLAlchemyError as exc:
                # Business errors (AppError) are not database errors; only the driver's failures are logged here.
                logger.error(
                    "database error; transaction rolled back",
                    extra={"error_type": type(exc).__name__},
                    exc_info=True,
                )
                raise

    def _apply_context(self, session: Session, auth_user_id: uuid.UUID | None) -> None:
        # app_role is validated as a plain identifier by Settings; it is double-quoted regardless.
        session.execute(text(f'SET LOCAL ROLE "{self.app_role}"'))
        # API timestamps are instants serialized in UTC. Without this the offset in a response would follow the
        # database server's own TimeZone setting (UTC on Supabase and CI, the machine's zone on a developer PC).
        session.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        session.execute(
            text("SELECT set_config('app.auth_user_id', :auth_user_id, true)"),
            {"auth_user_id": str(auth_user_id) if auth_user_id else ""},
        )

    @contextmanager
    def public_transaction(self) -> Iterator[Session]:
        """One transaction for an anonymous caller: the narrow `salonos_public` role, no identity.

        That role has no table privileges at all; it can only call the allow-listed `public_*` functions."""
        with (
            Session(self.engine, expire_on_commit=False, autoflush=False) as session,
            session.begin(),
        ):
            session.execute(text(f'SET LOCAL ROLE "{self.public_role}"'))
            session.execute(text("SET LOCAL TIME ZONE 'UTC'"))
            yield session

    @contextmanager
    def admin_connection(self) -> Iterator[Connection]:
        """Owner-level connection WITHOUT the restricted role. For migrations/CLI/readiness only."""
        with self.engine.connect() as connection:
            yield connection

    def check_ready(self) -> bool:
        """True when the database is reachable and the application schema is migrated."""
        try:
            with self.admin_connection() as connection:
                present = connection.execute(
                    text("SELECT to_regclass('salonos.organizations') IS NOT NULL")
                )
                return bool(present.scalar())
        except Exception:
            # Details stay in the server log; callers only learn "not ready".
            logger.exception("Database readiness check failed")
            return False

    def dispose(self) -> None:
        self.engine.dispose()


@lru_cache
def get_database() -> Database:
    settings = get_settings()
    if settings.database_url is None:
        raise ServiceUnavailableError("The database is not configured.")
    return Database(
        settings.database_url.get_secret_value(),
        app_role=settings.db_app_role,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        public_role=settings.db_public_role,
    )

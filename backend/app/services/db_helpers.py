"""Shared helpers for write services."""

from collections.abc import Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError


def run_or_conflict[T](session: Session, action: Callable[[], T], message: str) -> T:
    """Run a write inside a SAVEPOINT so a unique/check violation becomes a 409 without poisoning the request.

    Only integrity problems are translated; the database error text (constraint and table names) is never
    returned to the client.
    """
    try:
        with session.begin_nested():
            result = action()
            session.flush()
            return result
    except IntegrityError as exc:
        raise ConflictError(message) from exc

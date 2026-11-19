"""Shared helpers for the Phase 9 services (complaints, reviews, feedback settings)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError
from app.models import Branch, Customer, Service, StaffMember, UserProfile
from app.repositories.scheduling import AppointmentRepository
from app.services.audit_service import record_audit_event
from app.services.finance_common import translate


def flush(session: Session, duplicate: str | None = None) -> None:
    """Flush, turning a database refusal (our trigger messages are safe to show) into an API error."""
    try:
        session.flush()
    except DBAPIError as exc:
        state = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if duplicate is not None and state == "23505":
            raise ConflictError(duplicate) from exc
        raise translate(exc) from exc


def set_reason(session: Session, reason: str | None) -> None:
    """The reason recorded by the history trigger for the next status change in this transaction."""
    session.execute(
        text("SELECT set_config('app.reason', :r, true)"), {"r": (reason or "").strip()}
    )


def audit(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    branch_id: uuid.UUID | None = None,
    **metadata: Any,
) -> None:
    """Audit row. Metadata carries ids and states only, never complaint or review text."""
    clean = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in metadata.items()}
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        organization_id=org,
        branch_id=branch_id,
        metadata=clean,
    )


def branch_names(
    session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = session.execute(
        select(Branch.id, Branch.name).where(Branch.organization_id == org, Branch.id.in_(wanted))
    ).all()
    return {r[0]: r[1] for r in rows}


def service_names(
    session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = session.execute(
        select(Service.id, Service.name).where(
            Service.organization_id == org, Service.id.in_(wanted)
        )
    ).all()
    return {r[0]: r[1] for r in rows}


def staff_names(
    session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    """Display names through the existing directory helper (works for every role that may see staff names)."""
    wanted = {i for i in ids if i is not None}
    return AppointmentRepository(session).staff_names(org, wanted) if wanted else {}


def profile_names(session: Session, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """Names of login profiles; a profile the caller may not read simply has no name."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = session.execute(
        select(UserProfile.id, UserProfile.full_name).where(UserProfile.id.in_(wanted))
    ).all()
    return {r[0]: r[1] for r in rows if r[1]}


_NAME_QUERIES = {
    "complaint": text(
        "SELECT item_id, name FROM salonos_private.complaint_customer_names(:o, :ids)"
    ),
    "review": text("SELECT item_id, name FROM salonos_private.review_customer_names(:o, :ids)"),
}


def customer_names(
    session: Session, kind: Literal["complaint", "review"], org: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Names through a SECURITY DEFINER helper that returns a name only for rows the caller may see."""
    if not ids:
        return {}
    rows = session.execute(_NAME_QUERIES[kind], {"o": org, "ids": ids}).all()
    return {r[0]: r[1] for r in rows}


def customer_profile_id(
    session: Session, org: uuid.UUID, customer_id: uuid.UUID
) -> uuid.UUID | None:
    """The login of a customer (None for walk-ins), read through RLS-independent means only for notifications."""
    row = session.execute(
        text("SELECT salonos_private.customer_login(:o, :c)"), {"o": org, "c": customer_id}
    ).scalar()
    return uuid.UUID(str(row)) if row else None


def staff_profile_id(
    session: Session, org: uuid.UUID, staff_id: uuid.UUID | None
) -> uuid.UUID | None:
    if staff_id is None:
        return None
    return session.scalar(
        select(StaffMember.user_profile_id).where(
            StaffMember.organization_id == org, StaffMember.id == staff_id
        )
    )


def customer_exists(session: Session, org: uuid.UUID, customer_id: uuid.UUID) -> bool:
    return (
        session.scalar(
            select(Customer.id).where(Customer.organization_id == org, Customer.id == customer_id)
        )
        is not None
    )

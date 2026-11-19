"""Shared helpers for the Phase 8 services: database-refusal translation, audit, names, settings lookups."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import AppError, ConflictError, ForbiddenError, UnprocessableError
from app.models import Branch, FinanceBranchSettings, FinanceSettings, StaffMember
from app.services.audit_service import record_audit_event


def translate(exc: DBAPIError) -> AppError:
    """Turn a database refusal into an API error. Trigger messages are written by us and safe to show."""
    orig = getattr(exc, "orig", None)
    state = getattr(orig, "sqlstate", None)
    message = str(orig).splitlines()[0] if orig is not None else ""
    if "row-level security" in message or (state == "42501" and "permission denied" in message):
        return ForbiddenError("You do not have permission to do this.")
    if state == "42501":
        return ForbiddenError(message[:1].upper() + message[1:])
    if state in ("23514", "23P01"):
        return ConflictError(message[:1].upper() + message[1:])
    if state == "23505":
        return ConflictError("This already exists.")
    if state == "23503":
        return UnprocessableError("A referenced record does not exist in this organization.")
    return ConflictError("The change could not be completed.")


def flush(session: Session) -> None:
    try:
        session.flush()
    except DBAPIError as exc:
        raise translate(exc) from exc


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
    """Financial audit row (existing audit infrastructure). Amounts are recorded; no free-text salary notes."""
    clean = {k: (str(v) if isinstance(v, Decimal | uuid.UUID) else v) for k, v in metadata.items()}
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


def staff_names(session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = session.execute(
        select(StaffMember.id, StaffMember.full_name).where(
            StaffMember.organization_id == org, StaffMember.id.in_(wanted)
        )
    ).all()
    return {r[0]: r[1] for r in rows}


def branch_names(session: Session, org: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = session.execute(
        select(Branch.id, Branch.name).where(Branch.organization_id == org)
    ).all()
    return {r[0]: r[1] for r in rows}


def org_settings(session: Session, org: uuid.UUID) -> FinanceSettings:
    row = session.get(FinanceSettings, org)
    if row is None:  # created with every organization; defensive default for very old test data
        row = FinanceSettings(organization_id=org)
        row.salary_divisor = "calendar_days"
        row.manager_expense_limit = Decimal("5000.00")
        row.allow_self_approval = False
    return row


def branch_settings(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID
) -> FinanceBranchSettings | None:
    return session.get(FinanceBranchSettings, (org, branch_id))


def effective_expense_limit(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID
) -> Decimal | None:
    override = branch_settings(session, org, branch_id)
    if override is not None and override.manager_expense_limit is not None:
        return override.manager_expense_limit
    return org_settings(session, org).manager_expense_limit


def effective_processing_day(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> int | None:
    override = branch_settings(session, org, branch_id)
    if override is not None and override.payroll_processing_day is not None:
        return override.payroll_processing_day
    return org_settings(session, org).payroll_processing_day

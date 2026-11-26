import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import Perm
from app.models import Branch, BranchBusinessHours
from app.repositories.branches import BranchRepository
from app.schemas.branch import (
    BranchCreate,
    BusinessHoursDay,
    BusinessHoursRead,
    BusinessHoursWrite,
)
from app.services.audit_service import AuditAction, record_audit_event


def list_branches(
    session: Session, organization_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[Branch], int]:
    return BranchRepository(session).list_page(organization_id, limit=limit, offset=offset)


def create_branch(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, data: BranchCreate
) -> Branch:
    try:
        # SAVEPOINT: a unique violation must not abort the whole request transaction.
        with session.begin_nested():
            branch = BranchRepository(session).create(
                organization_id=organization_id,
                name=data.name,
                branch_code=data.branch_code,
                address=data.address,
                city=data.city,
                state=data.state,
                country=data.country,
            )
    except IntegrityError as exc:
        raise ConflictError("A branch with this code already exists in the organization.") from exc

    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=AuditAction.BRANCH_CREATED,
        resource_type="branch",
        resource_id=branch.id,
        organization_id=organization_id,
        branch_id=branch.id,
        metadata={"branch_code": branch.branch_code, "name": branch.name},
    )
    return branch


def _branch(session: Session, organization_id: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    branch = session.scalars(
        select(Branch).where(Branch.organization_id == organization_id, Branch.id == branch_id)
    ).first()
    if branch is None:
        raise NotFoundError()  # also what RLS shows a caller who may not see the branch
    return branch


def _hours_read(session: Session, branch: Branch) -> BusinessHoursRead:
    rows = session.scalars(
        select(BranchBusinessHours)
        .where(BranchBusinessHours.branch_id == branch.id)
        .order_by(BranchBusinessHours.weekday)
    ).all()
    return BusinessHoursRead(
        branch_id=branch.id,
        timezone=branch.timezone,
        configured=bool(rows),
        days=[
            BusinessHoursDay(
                weekday=r.weekday, is_open=r.is_open, opens_at=r.opens_at, closes_at=r.closes_at
            )
            for r in rows
        ],
    )


def get_business_hours(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, branch_id: uuid.UUID
) -> BusinessHoursRead:
    if not ctx.has_permission(Perm.BRANCH_READ, organization_id, branch_id):
        raise ForbiddenError()
    return _hours_read(session, _branch(session, organization_id, branch_id))


def set_business_hours(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    data: BusinessHoursWrite,
) -> BusinessHoursRead:
    """Set the listed weekdays (insert or update). Organization-wide `branch.manage` only, like the timezone.

    Hours are recorded configuration: no other module reads them yet, so this changes no booking or billing behaviour.
    A branch without a timezone is refused: opening times mean nothing until the branch's local time is known."""
    if not ctx.has_permission(Perm.BRANCH_MANAGE, organization_id, None):
        raise ForbiddenError()
    branch = _branch(session, organization_id, branch_id)
    if branch.timezone is None:
        raise ConflictError("Set the branch timezone before its business hours.")
    existing = {
        r.weekday: r
        for r in session.scalars(
            select(BranchBusinessHours).where(BranchBusinessHours.branch_id == branch_id)
        )
    }
    now = datetime.now(UTC)
    for day in data.days:
        row = existing.get(day.weekday)
        if row is None:
            session.add(
                BranchBusinessHours(
                    organization_id=organization_id,
                    branch_id=branch_id,
                    weekday=day.weekday,
                    is_open=day.is_open,
                    opens_at=day.opens_at,
                    closes_at=day.closes_at,
                    updated_by=ctx.profile_id,
                )
            )
        else:
            row.is_open = day.is_open
            row.opens_at = day.opens_at
            row.closes_at = day.closes_at
            row.updated_by = ctx.profile_id
            row.updated_at = now
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="branch.business_hours_set",
        resource_type="branch",
        resource_id=branch_id,
        organization_id=organization_id,
        branch_id=branch_id,
        metadata={"days": sorted(d.weekday for d in data.days)},
    )
    session.expire_all()
    return _hours_read(session, _branch(session, organization_id, branch_id))

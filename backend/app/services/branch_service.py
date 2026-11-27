import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Branch, BranchBusinessHours, BranchClosure
from app.repositories.branches import BranchRepository
from app.schemas.branch import (
    BranchCreate,
    BranchReadiness,
    BranchUpdate,
    BusinessHoursDay,
    BusinessHoursRead,
    BusinessHoursWrite,
    ClosureCreate,
    ClosureRead,
    ReadinessCheck,
)
from app.services.audit_service import AuditAction, record_audit_event
from app.services.availability import load_timezone

# Approved starting value (master prompt 3.1, DEFAULT). Admin can change a branch's time zone afterwards.
DEFAULT_BRANCH_TIMEZONE = "Asia/Kolkata"


def list_branches(
    session: Session, organization_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[Branch], int]:
    return BranchRepository(session).list_page(organization_id, limit=limit, offset=offset)


def create_branch(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, data: BranchCreate
) -> Branch:
    timezone = data.timezone or DEFAULT_BRANCH_TIMEZONE
    if load_timezone(timezone) is None:
        raise UnprocessableError(f"'{timezone}' is not a known IANA time zone.")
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
                timezone=timezone,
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
        metadata={"branch_code": branch.branch_code, "name": branch.name, "timezone": timezone},
    )
    return branch


def update_branch(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    data: BranchUpdate,
) -> Branch:
    if not ctx.has_permission(Perm.BRANCH_MANAGE, organization_id, None):
        raise ForbiddenError()
    branch = _branch(session, organization_id, branch_id)
    changes = data.model_dump(exclude_unset=True)
    if (
        "timezone" in changes
        and changes["timezone"] is not None
        and load_timezone(changes["timezone"]) is None
    ):
        raise UnprocessableError(f"'{changes['timezone']}' is not a known IANA time zone.")
    try:
        with session.begin_nested():
            for field, value in changes.items():
                setattr(branch, field, value)
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("A branch with this code or status already exists.") from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="branch.updated",
        resource_type="branch",
        resource_id=branch.id,
        organization_id=organization_id,
        branch_id=branch.id,
        metadata={"changed": sorted(changes)},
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


# ----------------------------------------------------------------------------------------- closures
def list_closures(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    *,
    include_cancelled: bool = False,
) -> list[ClosureRead]:
    if not ctx.has_permission(Perm.STAFF_READ, organization_id, branch_id):
        raise ForbiddenError()
    _branch(session, organization_id, branch_id)
    stmt = select(BranchClosure).where(
        BranchClosure.organization_id == organization_id, BranchClosure.branch_id == branch_id
    )
    if not include_cancelled:
        stmt = stmt.where(BranchClosure.status == "active")
    rows = session.scalars(stmt.order_by(BranchClosure.starts_on, BranchClosure.created_at)).all()
    return [ClosureRead.model_validate(r) for r in rows]


def create_closure(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    data: ClosureCreate,
) -> ClosureRead:
    if not ctx.has_permission(Perm.BRANCH_MANAGE, organization_id, None):
        raise ForbiddenError()
    _branch(session, organization_id, branch_id)
    row = BranchClosure(
        organization_id=organization_id,
        branch_id=branch_id,
        starts_on=data.starts_on,
        ends_on=data.ends_on,
        kind=data.kind,
        reason=data.reason.strip(),
        created_by=ctx.profile_id,
    )
    session.add(row)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="branch.closure_created",
        resource_type="branch_closure",
        resource_id=row.id,
        organization_id=organization_id,
        branch_id=branch_id,
        metadata={
            "starts_on": data.starts_on.isoformat(),
            "ends_on": data.ends_on.isoformat(),
            "kind": data.kind,
        },
    )
    return ClosureRead.model_validate(row)


def cancel_closure(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    closure_id: uuid.UUID,
) -> ClosureRead:
    if not ctx.has_permission(Perm.BRANCH_MANAGE, organization_id, None):
        raise ForbiddenError()
    row = session.scalars(
        select(BranchClosure).where(
            BranchClosure.organization_id == organization_id,
            BranchClosure.branch_id == branch_id,
            BranchClosure.id == closure_id,
        )
    ).first()
    if row is None:
        raise NotFoundError()
    if row.status == "cancelled":
        raise ConflictError("This closure is already cancelled.")
    row.status, row.cancelled_by, row.cancelled_at = "cancelled", ctx.profile_id, datetime.now(UTC)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="branch.closure_cancelled",
        resource_type="branch_closure",
        resource_id=row.id,
        organization_id=organization_id,
        branch_id=branch_id,
        metadata={"starts_on": row.starts_on.isoformat(), "ends_on": row.ends_on.isoformat()},
    )
    return ClosureRead.model_validate(row)


# ----------------------------------------------------------------------------------------- readiness
def readiness_checks(
    session: Session, organization_id: uuid.UUID, branch_id: uuid.UUID
) -> BranchReadiness:
    """A branch's readiness for public booking (master prompt 3.1). Reads only; the caller checks permission.

    Tax configuration is reported but does not block: invoicing is blocked on its own until a rate or an explicit
    exemption is set (decision D-024). Nothing is guessed."""
    branch = _branch(session, organization_id, branch_id)
    hours = session.scalars(
        select(BranchBusinessHours).where(BranchBusinessHours.branch_id == branch_id)
    ).all()
    facts = session.execute(
        text(
            "SELECT active_managers, bookable_staff, tax_configured "
            "FROM salonos_private.branch_readiness_facts(:o, :b)"
        ),
        {"o": organization_id, "b": branch_id},
    ).one_or_none()
    managers, staff, tax_ok = facts if facts is not None else (0, 0, False)
    open_days = sum(1 for h in hours if h.is_open)
    tz_ok = load_timezone(branch.timezone) is not None
    checks = [
        ReadinessCheck(
            code="timezone",
            ok=tz_ok,
            required_for_public_booking=True,
            detail=branch.timezone if tz_ok and branch.timezone else "No valid time zone is set.",
        ),
        ReadinessCheck(
            code="business_hours",
            ok=len(hours) == 7 and open_days >= 1,
            required_for_public_booking=True,
            detail=(
                f"{len(hours)} of 7 weekdays are set, {open_days} open."
                if hours
                else "No business hours are set."
            ),
        ),
        ReadinessCheck(
            code="active_manager",
            ok=managers >= 1,
            required_for_public_booking=True,
            detail=f"{managers} active branch manager(s).",
        ),
        ReadinessCheck(
            code="bookable_staff",
            ok=staff >= 1,
            required_for_public_booking=True,
            detail=f"{staff} active staff member(s) assigned here with a schedule.",
        ),
        ReadinessCheck(
            code="tax_configuration",
            ok=bool(tax_ok),
            required_for_public_booking=False,
            detail="A GST rate is configured."
            if tax_ok
            else "No GST rate is configured (invoicing stays blocked).",
        ),
    ]
    return BranchReadiness(
        branch_id=branch_id,
        ready_for_public_booking=all(c.ok for c in checks if c.required_for_public_booking),
        checks=checks,
    )


def get_readiness(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, branch_id: uuid.UUID
) -> BranchReadiness:
    if not ctx.has_permission(Perm.STAFF_READ, organization_id, branch_id):
        raise ForbiddenError()
    return readiness_checks(session, organization_id, branch_id)

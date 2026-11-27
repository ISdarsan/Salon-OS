"""Leave: configurable types, requests, approval workflow.

No entitlements, balances, accrual or carry-over exist: the owner has not decided any leave policy. Approved leave
makes the person unavailable for booking (via the availability facts); it does not rewrite attendance records.
"""

import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Branch, LeaveRequest, LeaveType, StaffBranchAssignment, StaffMember
from app.repositories.scheduling import (
    AppointmentRepository,
    LeaveRepository,
    NotificationRepository,
)
from app.schemas.scheduling import (
    LeaveDecision,
    LeaveRead,
    LeaveRequestCreate,
    LeaveTypeCreate,
    LeaveTypeUpdate,
)
from app.services.attendance_service import own_staff
from app.services.audit_service import record_audit_event
from app.services.db_helpers import run_or_conflict
from app.services.notification_service import Kind, notify


class LeaveOverlapError(ConflictError):
    code = "leave_overlap"
    message = "You already have a pending or approved leave request on those dates."


class LeaveNotDecidableError(ConflictError):
    code = "invalid_transition"
    message = "Only a pending request can be decided."


# --------------------------------------------------------------------------- types
def create_type(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: LeaveTypeCreate
) -> LeaveType:
    leave_type = LeaveType(
        id=uuid.uuid4(),
        organization_id=org,
        name=data.name,
        requires_attachment=data.requires_attachment,
        is_paid=data.is_paid,
    )
    run_or_conflict(session, lambda: session.add(leave_type), "A leave type with this name exists.")
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="leave.type_created",
        resource_type="leave_type",
        resource_id=leave_type.id,
        organization_id=org,
        metadata={"name": data.name},
    )
    return leave_type


def update_type(
    session: Session, ctx: AuthContext, org: uuid.UUID, type_id: uuid.UUID, data: LeaveTypeUpdate
) -> LeaveType:
    leave_type = LeaveRepository(session).get_type(org, type_id)
    if leave_type is None:
        raise NotFoundError()
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(leave_type, key, value)
    run_or_conflict(session, lambda: None, "A leave type with this name exists.")
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="leave.type_updated",
        resource_type="leave_type",
        resource_id=type_id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return leave_type


# --------------------------------------------------------------------------- requests
def _can(
    session: Session, ctx: AuthContext, org: uuid.UUID, staff_id: uuid.UUID, permission: str
) -> bool:
    if ctx.has_permission(permission, org, None):
        return True
    branches = session.scalars(
        select(StaffBranchAssignment.branch_id).where(
            StaffBranchAssignment.organization_id == org,
            StaffBranchAssignment.staff_id == staff_id,
            StaffBranchAssignment.status == "active",
        )
    )
    return any(ctx.has_permission(permission, org, b) for b in branches)


def booking_clashes(
    session: Session, org: uuid.UUID, staff_id: uuid.UUID, start: date, end: date
) -> int:
    """Open bookings of this person inside the leave dates (0 when the caller may not see them)."""
    value = session.execute(
        text("SELECT salonos_private.leave_booking_clashes(:o, :s, :f, :t)"),
        {"o": org, "s": staff_id, "f": start, "t": end},
    ).scalar_one()
    return int(value or 0)


def submit(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: LeaveRequestCreate
) -> LeaveRequest:
    if not ctx.has_permission_anywhere_in(Perm.LEAVE_REQUEST, org):
        raise ForbiddenError()
    staff = own_staff(session, ctx, org)
    repo = LeaveRepository(session)
    leave_type = repo.get_type(org, data.leave_type_id)
    if leave_type is None or leave_type.status != "active":
        raise UnprocessableError("That leave type does not exist or is not active.")
    if leave_type.requires_attachment and not data.attachment_reference:
        raise UnprocessableError("This leave type needs a supporting document reference.")
    if repo.overlapping_open(org, staff.id, data.start_date, data.end_date):
        raise LeaveOverlapError()
    request = LeaveRequest(
        id=uuid.uuid4(),
        organization_id=org,
        staff_id=staff.id,
        leave_type_id=leave_type.id,
        start_date=data.start_date,
        end_date=data.end_date,
        reason=data.reason,
        attachment_reference=data.attachment_reference,
        requested_by=ctx.profile_id,
    )
    session.add(request)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="leave.requested",
        resource_type="leave_request",
        resource_id=request.id,
        organization_id=org,
        metadata={"start": data.start_date.isoformat(), "end": data.end_date.isoformat()},
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=NotificationRepository(session).recipients_for_staff(
            org, staff.id, Perm.LEAVE_APPROVE
        ),
        kind=Kind.LEAVE_REQUESTED,
        title="New leave request",
        body=f"{data.start_date.isoformat()} to {data.end_date.isoformat()}",
        resource_type="leave_request",
        resource_id=request.id,
    )
    return request


def decide(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID, data: LeaveDecision
) -> LeaveRequest:
    """Two steps. The Manager (`leave.approve`) approves a PENDING request first (it becomes MANAGER_APPROVED and HR is
    told); HR or the Admin (`leave.final`) approve it finally, and only then does the person become unavailable. Either
    step may reject. When the final approval leaves open bookings inside the dates, the people who must act are alerted."""
    request = LeaveRepository(session).get(org, request_id)
    if request is None:
        raise NotFoundError()
    staff = session.get(StaffMember, request.staff_id)
    if staff is not None and staff.user_profile_id == ctx.profile_id:
        raise ForbiddenError("You cannot decide your own leave request.")
    first_step = request.status == "PENDING"
    if request.status not in ("PENDING", "MANAGER_APPROVED"):
        raise LeaveNotDecidableError()
    needed = Perm.LEAVE_APPROVE if first_step else Perm.LEAVE_FINAL
    if first_step and data.decision == "REJECTED":
        allowed = _can(session, ctx, org, request.staff_id, Perm.LEAVE_APPROVE) or _can(
            session, ctx, org, request.staff_id, Perm.LEAVE_FINAL
        )
    else:
        allowed = _can(session, ctx, org, request.staff_id, needed)
    if not allowed:
        raise ForbiddenError()
    now = datetime.now(UTC)
    if first_step and data.decision == "APPROVED":
        request.status = "MANAGER_APPROVED"
        request.first_decided_by = ctx.profile_id
        request.first_decided_at = now
        request.first_comment = data.comment
        action = "leave.manager_approved"
    else:
        request.status = data.decision
        request.decided_by = ctx.profile_id
        request.decided_at = now
        request.manager_comment = data.comment
        action = f"leave.{data.decision.lower()}"
    session.flush()
    clashes = booking_clashes(session, org, request.staff_id, request.start_date, request.end_date)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=action,
        resource_type="leave_request",
        resource_id=request.id,
        organization_id=org,
        metadata={
            "comment": data.comment,
            "staff_id": str(request.staff_id),
            "booking_clashes": clashes,
        },
    )
    notifications = NotificationRepository(session)
    if request.status == "MANAGER_APPROVED":
        notify(
            session,
            actor=ctx.profile_id,
            org=org,
            branch_id=None,
            recipients=notifications.recipients_for_staff(org, request.staff_id, Perm.LEAVE_FINAL),
            kind=Kind.LEAVE_FINAL_WAITING,
            title="Leave waiting for final approval",
            body=f"{request.start_date.isoformat()} to {request.end_date.isoformat()}; {clashes} booking(s) clash",
            resource_type="leave_request",
            resource_id=request.id,
        )
        return request
    approved = request.status == "APPROVED"
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=[staff.user_profile_id if staff else None],
        kind=Kind.LEAVE_APPROVED if approved else Kind.LEAVE_REJECTED,
        title="Leave approved" if approved else "Leave declined",
        body=data.comment,
        resource_type="leave_request",
        resource_id=request.id,
    )
    if approved and clashes:
        # the scheduling alert: bookings of this person now need another stylist or a call to the customer
        notify(
            session,
            actor=ctx.profile_id,
            org=org,
            branch_id=None,
            recipients=notifications.recipients_for_staff(
                org, request.staff_id, Perm.LEAVE_APPROVE
            ),
            kind=Kind.LEAVE_BOOKING_CLASH,
            title="Approved leave clashes with bookings",
            body=f"{clashes} open booking(s) fall inside {request.start_date.isoformat()} to {request.end_date.isoformat()}",
            resource_type="leave_request",
            resource_id=request.id,
        )
    return request


def cancel_own(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID
) -> LeaveRequest:
    request = LeaveRepository(session).get(org, request_id)
    staff = session.get(StaffMember, request.staff_id) if request else None
    if request is None or staff is None or staff.user_profile_id != ctx.profile_id:
        raise NotFoundError()
    if request.status not in ("PENDING", "MANAGER_APPROVED", "APPROVED"):
        raise LeaveNotDecidableError("Only a pending or approved request can be cancelled.")
    if request.status == "APPROVED":
        assignment = session.scalars(
            select(StaffBranchAssignment)
            .where(
                StaffBranchAssignment.organization_id == org,
                StaffBranchAssignment.staff_id == staff.id,
                StaffBranchAssignment.status == "active",
            )
            .limit(1)
        ).first()
        branch = session.get(Branch, assignment.branch_id) if assignment else None
        try:
            zone = ZoneInfo(branch.timezone) if branch and branch.timezone else UTC
        except ZoneInfoNotFoundError:
            zone = UTC
        if request.start_date <= datetime.now(zone).date():
            raise LeaveNotDecidableError(
                "Approved leave can only be cancelled before it starts at the branch."
            )
    request.status = "CANCELLED"
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="leave.cancelled",
        resource_type="leave_request",
        resource_id=request.id,
        organization_id=org,
        metadata={},
    )
    return request


def to_read(session: Session, org: uuid.UUID, rows: list[LeaveRequest]) -> list[LeaveRead]:
    names = AppointmentRepository(session).staff_names(org, [r.staff_id for r in rows])
    types = {
        t.id: t.name
        for t in session.scalars(select(LeaveType).where(LeaveType.organization_id == org))
    }
    return [
        LeaveRead(
            id=r.id,
            staff_id=r.staff_id,
            staff_name=names.get(r.staff_id),
            leave_type_id=r.leave_type_id,
            leave_type_name=types.get(r.leave_type_id),
            start_date=r.start_date,
            end_date=r.end_date,
            reason=r.reason,
            attachment_reference=r.attachment_reference,
            status=r.status,
            decided_by=r.decided_by,
            decided_at=r.decided_at,
            manager_comment=r.manager_comment,
            created_at=r.created_at,
            first_decided_by=r.first_decided_by,
            first_decided_at=r.first_decided_at,
            first_comment=r.first_comment,
            booking_clashes=(
                booking_clashes(session, org, r.staff_id, r.start_date, r.end_date)
                if r.status in ("PENDING", "MANAGER_APPROVED", "APPROVED")
                else None
            ),
        )
        for r in rows
    ]

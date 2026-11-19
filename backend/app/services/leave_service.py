"""Leave: configurable types, requests, approval workflow.

No entitlements, balances, accrual or carry-over exist: the owner has not decided any leave policy. Approved leave
makes the person unavailable for booking (via the availability facts); it does not rewrite attendance records.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import LeaveRequest, LeaveType, StaffBranchAssignment, StaffMember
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
def _can_decide(session: Session, ctx: AuthContext, org: uuid.UUID, staff_id: uuid.UUID) -> bool:
    if ctx.has_permission(Perm.LEAVE_APPROVE, org, None):
        return True
    branches = session.scalars(
        select(StaffBranchAssignment.branch_id).where(
            StaffBranchAssignment.organization_id == org,
            StaffBranchAssignment.staff_id == staff_id,
            StaffBranchAssignment.status == "active",
        )
    )
    return any(ctx.has_permission(Perm.LEAVE_APPROVE, org, b) for b in branches)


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
    request = LeaveRepository(session).get(org, request_id)
    if request is None:
        raise NotFoundError()
    staff = session.get(StaffMember, request.staff_id)
    if staff is not None and staff.user_profile_id == ctx.profile_id:
        raise ForbiddenError("You cannot decide your own leave request.")
    if not _can_decide(session, ctx, org, request.staff_id):
        raise ForbiddenError()
    if request.status != "PENDING":
        raise LeaveNotDecidableError()
    request.status = data.decision
    request.decided_by = ctx.profile_id
    request.decided_at = datetime.now(UTC)
    request.manager_comment = data.comment
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"leave.{data.decision.lower()}",
        resource_type="leave_request",
        resource_id=request.id,
        organization_id=org,
        metadata={"comment": data.comment, "staff_id": str(request.staff_id)},
    )
    approved = data.decision == "APPROVED"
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
    return request


def cancel_own(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID
) -> LeaveRequest:
    request = LeaveRepository(session).get(org, request_id)
    staff = session.get(StaffMember, request.staff_id) if request else None
    if request is None or staff is None or staff.user_profile_id != ctx.profile_id:
        raise NotFoundError()
    if request.status not in ("PENDING", "APPROVED"):
        raise LeaveNotDecidableError("Only a pending or approved request can be cancelled.")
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
        )
        for r in rows
    ]

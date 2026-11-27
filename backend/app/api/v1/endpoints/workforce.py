"""Staff schedules, attendance, leave and notifications."""

import uuid
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission_of, require_org_member
from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError
from app.core.permissions import Perm
from app.models import StaffBranchAssignment
from app.repositories.branches import BranchRepository
from app.repositories.scheduling import (
    AttendanceRepository,
    LeaveRepository,
    NotificationRepository,
)
from app.schemas.branch import BranchRead
from app.schemas.common import Page
from app.schemas.scheduling import (
    AttendanceCorrect,
    AttendanceManualCreate,
    AttendanceRead,
    BranchSettingsWrite,
    CorrectionRead,
    LeaveDecision,
    LeaveRead,
    LeaveRequestCreate,
    LeaveTypeCreate,
    LeaveTypeRead,
    LeaveTypeUpdate,
    MyStaffRead,
    NotificationRead,
    OverrideRead,
    OverrideWrite,
    PunchBody,
    ScheduleWrite,
    StaffScheduleOverview,
)
from app.services import attendance_service as att
from app.services import leave_service as leave
from app.services import schedule_service as sched
from app.services.appointment_service import require
from app.services.notification_service import mark_read

router = APIRouter(prefix="/organizations/{organization_id}", tags=["workforce"])

Member = Annotated[AuthContext, Depends(require_org_member)]
Notifiable = Annotated[AuthContext, Depends(require_any_org_permission_of(Perm.NOTIFICATION_READ))]
AttendanceUser = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.ATTENDANCE_READ, Perm.ATTENDANCE_PUNCH, Perm.ATTENDANCE_CORRECT
        )
    ),
]
LeaveUser = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.LEAVE_READ, Perm.LEAVE_REQUEST, Perm.LEAVE_APPROVE, Perm.LEAVE_FINAL
        )
    ),
]
DbSession = Annotated[Session, Depends(get_session)]


class NotificationPage(Page[NotificationRead]):
    unread: int


# --------------------------------------------------------------------------- who am I (as staff)
@router.get("/me/staff", response_model=MyStaffRead, summary="The staff record linked to my login")
def my_staff(organization_id: uuid.UUID, ctx: Member, session: DbSession) -> MyStaffRead:
    staff = att.own_staff(session, ctx, organization_id)
    branches = session.scalars(
        select(StaffBranchAssignment.branch_id).where(
            StaffBranchAssignment.organization_id == organization_id,
            StaffBranchAssignment.staff_id == staff.id,
            StaffBranchAssignment.status == "active",
        )
    ).all()
    return MyStaffRead(
        id=staff.id, name=staff.display_name or staff.full_name, branch_ids=list(branches)
    )


# --------------------------------------------------------------------------- schedules
@router.get(
    "/today",
    summary="Today view: scheduled, present, approved leave and not-marked-yet staff",
)
def today_view(
    organization_id: uuid.UUID,
    ctx: Member,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
) -> dict[str, object]:
    """Use the branch's IANA timezone and local calendar date; no record is inferred as absence."""
    if branch_id is not None:
        branch = BranchRepository(session).get_visible(branch_id)
        if branch is None:
            raise NotFoundError()
        if (
            not ctx.has_permission(Perm.SCHEDULE_READ, organization_id, branch_id)
            and not ctx.has_permission(Perm.ATTENDANCE_READ, organization_id, branch_id)
            and not ctx.has_permission(Perm.LEAVE_READ, organization_id, branch_id)
        ):
            raise ForbiddenError()
        branches = [branch]
    else:
        branches = BranchRepository(session).list_page(organization_id, limit=200, offset=0)[0]
        branches = [
            b
            for b in branches
            if ctx.has_permission(Perm.SCHEDULE_READ, organization_id, b.id)
            or ctx.has_permission(Perm.ATTENDANCE_READ, organization_id, b.id)
            or ctx.has_permission(Perm.LEAVE_READ, organization_id, b.id)
        ]

    out: list[dict[str, object]] = []
    scheduled_count = present_count = leave_count = not_marked_count = 0
    local_today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    return_timezone = "Asia/Kolkata"
    for branch in branches:
        zone = ZoneInfo(branch.timezone or "Asia/Kolkata")
        local_today = datetime.now(zone).date()
        return_timezone = branch.timezone or "Asia/Kolkata"
        schedule_weekday = local_today.isoweekday()  # 1 Monday ... 7 Sunday
        overview = sched.overview(session, organization_id, branch.id, None)
        attendance_rows, _ = AttendanceRepository(session).list_page(
            organization_id,
            staff_id=None,
            branch_id=branch.id,
            start=local_today,
            end=local_today,
            limit=200,
            offset=0,
        )
        by_staff_attendance = {row.staff_id: row for row in attendance_rows}
        for person in overview:
            on_leave = bool(
                LeaveRepository(session).overlapping_open(
                    organization_id, person.staff_id, local_today, local_today
                )
            )
            scheduled = any(
                row.weekday == schedule_weekday
                and row.status == "active"
                and (row.effective_from is None or row.effective_from <= local_today)
                and (row.effective_to is None or row.effective_to >= local_today)
                for row in person.rows
            )
            override = next(
                (
                    item
                    for item in person.overrides
                    if item.on_date == local_today and item.status == "active"
                ),
                None,
            )
            if override is not None:
                scheduled = override.kind != "day_off"
            attendance = by_staff_attendance.get(person.staff_id)
            present = bool(
                attendance
                and attendance.status in ("PRESENT", "LATE")
                and attendance.punched_out_at is None
            )
            if on_leave:
                state = "approved_leave"
            elif present:
                state = "present"
            elif scheduled:
                state = "not_marked_yet"
            else:
                continue
            if scheduled:
                scheduled_count += 1
            if present:
                present_count += 1
            if on_leave:
                leave_count += 1
            if scheduled and not present and not on_leave:
                not_marked_count += 1
            out.append(
                {
                    "branch_id": str(branch.id),
                    "branch_name": branch.name,
                    "staff_id": str(person.staff_id),
                    "name": person.name,
                    "state": state,
                    "scheduled": scheduled,
                    "present": present,
                    "approved_leave": on_leave,
                }
            )
    return {
        "date": local_today.isoformat(),
        "timezone": return_timezone,
        "counts": {
            "scheduled": scheduled_count,
            "present": present_count,
            "approved_leave": leave_count,
            "not_marked_yet": not_marked_count,
        },
        "people": out,
    }


@router.get(
    "/branches/{branch_id}/schedules",
    response_model=list[StaffScheduleOverview],
    summary="Weekly patterns and overrides at a branch (people without one are flagged, not defaulted)",
)
def branch_schedules(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Member,
    session: DbSession,
    staff_id: uuid.UUID | None = None,
) -> list[StaffScheduleOverview]:
    if not BranchRepository(session).belongs_to_organization(organization_id, branch_id):
        raise NotFoundError()
    if not ctx.has_permission(Perm.SCHEDULE_READ, organization_id, branch_id):
        # Everyone else only ever sees their own schedule.
        staff_id = att.own_staff(session, ctx, organization_id).id
    return sched.overview(session, organization_id, branch_id, staff_id)


@router.put(
    "/staff/{staff_id}/schedule",
    response_model=StaffScheduleOverview,
    summary="Replace a person's weekly pattern at one branch from a date",
)
def set_schedule(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: ScheduleWrite,
    ctx: Member,
    session: DbSession,
) -> StaffScheduleOverview:
    sched.set_weekly_schedule(session, ctx, organization_id, staff_id, body)
    return sched.overview(session, organization_id, body.branch_id, staff_id)[0]


@router.post(
    "/staff/{staff_id}/schedule-overrides",
    response_model=OverrideRead,
    status_code=status.HTTP_201_CREATED,
)
def create_override(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: OverrideWrite,
    ctx: Member,
    session: DbSession,
) -> OverrideRead:
    return OverrideRead.model_validate(
        sched.create_override(session, ctx, organization_id, staff_id, body)
    )


@router.post("/schedule-overrides/{override_id}/cancel", response_model=OverrideRead)
def cancel_override(
    organization_id: uuid.UUID, override_id: uuid.UUID, ctx: Member, session: DbSession
) -> OverrideRead:
    return OverrideRead.model_validate(
        sched.cancel_override(session, ctx, organization_id, override_id)
    )


@router.patch(
    "/branches/{branch_id}/settings",
    response_model=BranchRead,
    summary="Set the branch timezone (organization-wide branch managers only)",
)
def branch_settings(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchSettingsWrite,
    ctx: Member,
    session: DbSession,
) -> BranchRead:
    return BranchRead.model_validate(
        sched.update_branch_settings(session, ctx, organization_id, branch_id, body)
    )


# --------------------------------------------------------------------------- attendance
@router.post(
    "/attendance/punch-in", response_model=AttendanceRead, status_code=status.HTTP_201_CREATED
)
def punch_in(
    organization_id: uuid.UUID, body: PunchBody, ctx: AttendanceUser, session: DbSession
) -> AttendanceRead:
    record = att.punch_in(session, ctx, organization_id, body.branch_id, body.notes)
    return att.to_read(session, organization_id, [record])[0]


@router.post("/attendance/punch-out", response_model=AttendanceRead)
def punch_out(
    organization_id: uuid.UUID, body: PunchBody, ctx: AttendanceUser, session: DbSession
) -> AttendanceRead:
    record = att.punch_out(session, ctx, organization_id, body.branch_id, body.notes)
    return att.to_read(session, organization_id, [record])[0]


@router.get("/attendance", response_model=Page[AttendanceRead])
def list_attendance(
    organization_id: uuid.UUID,
    ctx: AttendanceUser,
    session: DbSession,
    staff_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AttendanceRead]:
    if not ctx.has_permission_anywhere_in(Perm.ATTENDANCE_READ, organization_id):
        staff_id = att.own_staff(
            session, ctx, organization_id
        ).id  # people without read rights see only themselves
    rows, total = AttendanceRepository(session).list_page(
        organization_id,
        staff_id=staff_id,
        branch_id=branch_id,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
    )
    return Page[AttendanceRead](
        items=att.to_read(session, organization_id, rows), total=total, limit=limit, offset=offset
    )


@router.get(
    "/attendance/open", response_model=AttendanceRead | None, summary="My open punch-in, if any"
)
def my_open_session(
    organization_id: uuid.UUID, ctx: AttendanceUser, session: DbSession
) -> AttendanceRead | None:
    staff = att.own_staff(session, ctx, organization_id)
    record = AttendanceRepository(session).open_session(organization_id, staff.id)
    return att.to_read(session, organization_id, [record])[0] if record else None


@router.post("/attendance", response_model=AttendanceRead, status_code=status.HTTP_201_CREATED)
def record_manually(
    organization_id: uuid.UUID,
    body: AttendanceManualCreate,
    ctx: AttendanceUser,
    session: DbSession,
) -> AttendanceRead:
    record = att.create_manual(session, ctx, organization_id, body)
    return att.to_read(session, organization_id, [record])[0]


@router.patch(
    "/attendance/{record_id}",
    response_model=AttendanceRead,
    summary="Correct a record (reason required)",
)
def correct_attendance(
    organization_id: uuid.UUID,
    record_id: uuid.UUID,
    body: AttendanceCorrect,
    ctx: AttendanceUser,
    session: DbSession,
) -> AttendanceRead:
    record = att.correct(session, ctx, organization_id, record_id, body)
    return att.to_read(session, organization_id, [record])[0]


@router.get("/attendance/{record_id}/corrections", response_model=list[CorrectionRead])
def attendance_corrections(
    organization_id: uuid.UUID, record_id: uuid.UUID, ctx: AttendanceUser, session: DbSession
) -> list[CorrectionRead]:
    record = AttendanceRepository(session).get(organization_id, record_id)
    if record is None:
        raise NotFoundError()
    require(ctx, Perm.ATTENDANCE_READ, organization_id, record.branch_id)
    return [
        CorrectionRead.model_validate(c)
        for c in AttendanceRepository(session).corrections(organization_id, record_id)
    ]


# --------------------------------------------------------------------------- leave
@router.get("/leave-types", response_model=list[LeaveTypeRead])
def list_leave_types(
    organization_id: uuid.UUID, ctx: Member, session: DbSession
) -> list[LeaveTypeRead]:
    manage = ctx.has_permission(Perm.LEAVE_MANAGE, organization_id, None)
    return [
        LeaveTypeRead.model_validate(t)
        for t in LeaveRepository(session).types(organization_id, manage)
    ]


@router.post("/leave-types", response_model=LeaveTypeRead, status_code=status.HTTP_201_CREATED)
def create_leave_type(
    organization_id: uuid.UUID, body: LeaveTypeCreate, ctx: Member, session: DbSession
) -> LeaveTypeRead:
    if not ctx.has_permission(Perm.LEAVE_MANAGE, organization_id, None):
        raise ForbiddenError()
    return LeaveTypeRead.model_validate(leave.create_type(session, ctx, organization_id, body))


@router.patch("/leave-types/{type_id}", response_model=LeaveTypeRead)
def update_leave_type(
    organization_id: uuid.UUID,
    type_id: uuid.UUID,
    body: LeaveTypeUpdate,
    ctx: Member,
    session: DbSession,
) -> LeaveTypeRead:
    if not ctx.has_permission(Perm.LEAVE_MANAGE, organization_id, None):
        raise ForbiddenError()
    return LeaveTypeRead.model_validate(
        leave.update_type(session, ctx, organization_id, type_id, body)
    )


@router.get("/leave-requests", response_model=Page[LeaveRead])
def list_leave(
    organization_id: uuid.UUID,
    ctx: LeaveUser,
    session: DbSession,
    staff_id: uuid.UUID | None = None,
    status_filter: Annotated[
        str | None,
        Query(alias="status", pattern="^(PENDING|MANAGER_APPROVED|APPROVED|REJECTED|CANCELLED)$"),
    ] = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[LeaveRead]:
    if mine or not ctx.has_permission_anywhere_in(Perm.LEAVE_READ, organization_id):
        staff_id = att.own_staff(session, ctx, organization_id).id
    rows, total = LeaveRepository(session).list_page(
        organization_id, staff_id=staff_id, status=status_filter, limit=limit, offset=offset
    )
    return Page[LeaveRead](
        items=leave.to_read(session, organization_id, rows), total=total, limit=limit, offset=offset
    )


@router.post("/leave-requests", response_model=LeaveRead, status_code=status.HTTP_201_CREATED)
def submit_leave(
    organization_id: uuid.UUID, body: LeaveRequestCreate, ctx: LeaveUser, session: DbSession
) -> LeaveRead:
    request = leave.submit(session, ctx, organization_id, body)
    return leave.to_read(session, organization_id, [request])[0]


@router.post("/leave-requests/{request_id}/decision", response_model=LeaveRead)
def decide_leave(
    organization_id: uuid.UUID,
    request_id: uuid.UUID,
    body: LeaveDecision,
    ctx: LeaveUser,
    session: DbSession,
) -> LeaveRead:
    request = leave.decide(session, ctx, organization_id, request_id, body)
    return leave.to_read(session, organization_id, [request])[0]


@router.post("/leave-requests/{request_id}/cancel", response_model=LeaveRead)
def cancel_leave(
    organization_id: uuid.UUID, request_id: uuid.UUID, ctx: LeaveUser, session: DbSession
) -> LeaveRead:
    request = leave.cancel_own(session, ctx, organization_id, request_id)
    return leave.to_read(session, organization_id, [request])[0]


# --------------------------------------------------------------------------- notifications
@router.get("/notifications", response_model=NotificationPage, summary="My notifications")
def list_notifications(
    organization_id: uuid.UUID,
    ctx: Notifiable,
    session: DbSession,
    unread: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationPage:
    rows, total, unread_count = NotificationRepository(session).list_page(
        organization_id, ctx.profile_id, unread_only=unread, limit=limit, offset=offset
    )
    return NotificationPage(
        items=[NotificationRead.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        unread=unread_count,
    )


@router.post("/notifications/{notification_id}/read", response_model=NotificationRead)
def read_notification(
    organization_id: uuid.UUID, notification_id: uuid.UUID, ctx: Notifiable, session: DbSession
) -> NotificationRead:
    row = mark_read(session, organization_id, ctx.profile_id, notification_id)
    if row is None:
        raise NotFoundError()
    return NotificationRead.model_validate(row)

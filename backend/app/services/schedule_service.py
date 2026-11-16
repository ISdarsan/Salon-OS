"""Staff working schedules, one-off overrides and branch operating settings.

Nothing is seeded or assumed: there are no default shifts, hours or breaks. A person with no schedule at a branch is
"unverified" for availability (see services.availability), never silently "available" or "unavailable".
"""

import uuid
from datetime import timedelta
from functools import partial

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Branch, StaffSchedule, StaffScheduleBreak, StaffScheduleOverride
from app.repositories.branches import BranchRepository
from app.repositories.scheduling import AppointmentRepository, ScheduleRepository
from app.schemas.scheduling import (
    BranchSettingsWrite,
    BreakRead,
    OverrideRead,
    OverrideWrite,
    ScheduleRowRead,
    ScheduleWrite,
    StaffScheduleOverview,
)
from app.services.appointment_service import require
from app.services.audit_service import record_audit_event
from app.services.availability import load_timezone
from app.services.db_helpers import run_or_conflict


def _check_branch_and_staff(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, staff_id: uuid.UUID
) -> None:
    if not BranchRepository(session).belongs_to_organization(org, branch_id):
        raise NotFoundError()
    if not AppointmentRepository(session).assigned_to_branch(org, staff_id, branch_id):
        raise UnprocessableError("That staff member is not assigned to this branch.")


def set_weekly_schedule(
    session: Session, ctx: AuthContext, org: uuid.UUID, staff_id: uuid.UUID, data: ScheduleWrite
) -> list[StaffSchedule]:
    """Replace a person's weekly pattern at one branch from `effective_from`.

    Earlier rows are end-dated the day before (history kept); rows that start on or after the new date are archived.
    An empty `days` list records "does not work at this branch from that date".
    """
    require(ctx, Perm.SCHEDULE_MANAGE, org, data.branch_id)
    _check_branch_and_staff(session, org, data.branch_id, staff_id)
    repo = ScheduleRepository(session)
    for row in repo.active_rows(org, staff_id, data.branch_id):
        if row.effective_to is not None and row.effective_to < data.effective_from:
            continue
        if row.effective_from >= data.effective_from:
            row.status = "archived"
        else:
            row.effective_to = data.effective_from - timedelta(days=1)
    session.flush()
    created: list[StaffSchedule] = []
    for day in data.days:
        row = StaffSchedule(
            id=uuid.uuid4(),
            organization_id=org,
            staff_id=staff_id,
            branch_id=data.branch_id,
            weekday=day.weekday,
            start_time=day.start_time,
            end_time=day.end_time,
            effective_from=data.effective_from,
            created_by=ctx.profile_id,
        )
        run_or_conflict(
            session, partial(session.add, row), "That schedule conflicts with an existing one."
        )
        for brk in day.breaks:
            session.execute(
                insert(StaffScheduleBreak).values(
                    id=uuid.uuid4(),
                    organization_id=org,
                    branch_id=data.branch_id,
                    schedule_id=row.id,
                    start_time=brk.start_time,
                    end_time=brk.end_time,
                )
            )
        created.append(row)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="schedule.updated",
        resource_type="staff_schedule",
        resource_id=staff_id,
        organization_id=org,
        branch_id=data.branch_id,
        metadata={"effective_from": data.effective_from.isoformat(), "days": len(data.days)},
    )
    return created


def create_override(
    session: Session, ctx: AuthContext, org: uuid.UUID, staff_id: uuid.UUID, data: OverrideWrite
) -> StaffScheduleOverride:
    require(ctx, Perm.SCHEDULE_MANAGE, org, data.branch_id)
    _check_branch_and_staff(session, org, data.branch_id, staff_id)
    row = StaffScheduleOverride(
        id=uuid.uuid4(),
        organization_id=org,
        staff_id=staff_id,
        branch_id=data.branch_id,
        on_date=data.on_date,
        kind=data.kind,
        start_time=data.start_time,
        end_time=data.end_time,
        reason=data.reason,
        created_by=ctx.profile_id,
    )
    run_or_conflict(
        session, lambda: session.add(row), "That person already has an override on that date."
    )
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="schedule.override_created",
        resource_type="staff_schedule_override",
        resource_id=row.id,
        organization_id=org,
        branch_id=data.branch_id,
        metadata={"on_date": data.on_date.isoformat(), "kind": data.kind},
    )
    return row


def cancel_override(
    session: Session, ctx: AuthContext, org: uuid.UUID, override_id: uuid.UUID
) -> StaffScheduleOverride:
    row = ScheduleRepository(session).get_override(org, override_id)
    if row is None:
        raise NotFoundError()
    require(ctx, Perm.SCHEDULE_MANAGE, org, row.branch_id)
    row.status = "cancelled"
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="schedule.override_cancelled",
        resource_type="staff_schedule_override",
        resource_id=row.id,
        organization_id=org,
        branch_id=row.branch_id,
        metadata={"on_date": row.on_date.isoformat()},
    )
    return row


def overview(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    staff_id: uuid.UUID | None,
) -> list[StaffScheduleOverview]:
    repo = ScheduleRepository(session)
    rows = repo.rows_for_branch(org, branch_id, staff_id)
    breaks = repo.breaks_for([r.id for r in rows])
    overrides = repo.overrides(org, staff_id=staff_id, branch_id=branch_id, start=None, end=None)
    members = {m.id: m for m in repo.staff_in_branch(org, branch_id)}
    if staff_id is not None:
        members = {k: v for k, v in members.items() if k == staff_id}
    ids = set(members) | {r.staff_id for r in rows}
    names = AppointmentRepository(session).staff_names(org, ids)
    out: list[StaffScheduleOverview] = []
    for sid in sorted(ids, key=lambda i: names.get(i, "")):
        own_rows = [r for r in rows if r.staff_id == sid]
        out.append(
            StaffScheduleOverview(
                staff_id=sid,
                name=names.get(sid, ""),
                schedule_configured=bool(own_rows),
                rows=[
                    ScheduleRowRead(
                        id=r.id,
                        staff_id=r.staff_id,
                        branch_id=r.branch_id,
                        weekday=r.weekday,
                        start_time=r.start_time,
                        end_time=r.end_time,
                        effective_from=r.effective_from,
                        effective_to=r.effective_to,
                        status=r.status,
                        breaks=[
                            BreakRead(start_time=b.start_time, end_time=b.end_time)
                            for b in breaks.get(r.id, [])
                        ],
                    )
                    for r in own_rows
                ],
                overrides=[OverrideRead.model_validate(o) for o in overrides if o.staff_id == sid],
            )
        )
    return out


def update_branch_settings(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    data: BranchSettingsWrite,
) -> Branch:
    """Set (or clear) the branch's IANA timezone. Only organization-wide branch managers (owners by default)."""
    if not ctx.has_permission(Perm.BRANCH_MANAGE, org, None):
        raise ForbiddenError()
    branch = session.scalars(
        select(Branch).where(Branch.organization_id == org, Branch.id == branch_id)
    ).first()
    if branch is None:
        raise NotFoundError()
    if data.timezone is not None and load_timezone(data.timezone) is None:
        raise UnprocessableError(
            "That is not a recognised IANA timezone (for example 'Asia/Kolkata')."
        )
    session.execute(update(Branch).where(Branch.id == branch_id).values(timezone=data.timezone))
    session.refresh(branch)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="branch.timezone_set",
        resource_type="branch",
        resource_id=branch_id,
        organization_id=org,
        branch_id=branch_id,
        metadata={"timezone": data.timezone},
    )
    return branch

"""Attendance: punch in/out, history and audited manager corrections.

Presence is NOT verified. Location-based punching (branch coordinates, geofence radius, GPS accuracy, suspicious
location alerts) is a postponed enhancement: no location is requested, accepted or stored here, every record has
location_status 'not_collected', and the API says presence_verified=false. The service interface already takes a
branch and a notes field, so a verification step can be inserted between "validate" and "insert" later without
changing callers.

Never invented: late-arrival thresholds, half-day rules, overtime. LATE / HALF_DAY are set only by an authorized
person through a correction.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm, RoleKey
from app.models import AttendanceCorrection, AttendanceRecord, Branch, StaffMember
from app.repositories.scheduling import AppointmentRepository, AttendanceRepository
from app.schemas.scheduling import AttendanceCorrect, AttendanceManualCreate, AttendanceRead
from app.services.appointment_service import require
from app.services.audit_service import record_audit_event
from app.services.availability import load_timezone
from app.services.db_helpers import run_or_conflict


class AlreadyPunchedInError(ConflictError):
    code = "already_punched_in"
    message = "You are already punched in. Punch out first."


class NotPunchedInError(ConflictError):
    code = "not_punched_in"
    message = "There is no open punch-in to close."


def own_staff(session: Session, ctx: AuthContext, org: uuid.UUID) -> StaffMember:
    staff = session.scalars(
        select(StaffMember).where(
            StaffMember.organization_id == org, StaffMember.user_profile_id == ctx.profile_id
        )
    ).first()
    if staff is None:
        raise NotFoundError("No staff record is linked to your account.")
    return staff


def _branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch | None:
    return session.scalars(
        select(Branch).where(Branch.organization_id == org, Branch.id == branch_id)
    ).first()


def _snapshot(record: AttendanceRecord) -> dict[str, Any]:
    def iso(value: datetime | date | None) -> str | None:
        return value.isoformat() if value else None

    return {
        "status": record.status,
        "attendance_date": iso(record.attendance_date),
        "punched_in_at": iso(record.punched_in_at),
        "punched_out_at": iso(record.punched_out_at),
        "notes": record.notes,
    }


def punch_in(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, notes: str | None
) -> AttendanceRecord:
    require(ctx, Perm.ATTENDANCE_PUNCH, org, branch_id)
    staff = own_staff(session, ctx, org)
    repo = AttendanceRepository(session)
    if repo.open_session(org, staff.id) is not None:
        raise AlreadyPunchedInError()
    if not AppointmentRepository(session).assigned_to_branch(org, staff.id, branch_id):
        raise UnprocessableError("You are not assigned to this branch.")
    branch = _branch(session, org, branch_id)
    timezone = load_timezone(branch.timezone if branch else None)
    now = datetime.now(UTC)
    record = AttendanceRecord(
        id=uuid.uuid4(),
        organization_id=org,
        staff_id=staff.id,
        branch_id=branch_id,
        attendance_date=now.astimezone(timezone).date() if timezone else now.date(),
        punched_in_at=now,
        # Without a configured branch timezone the local date is a guess: flag it for a person to review.
        status="PRESENT" if timezone else "PENDING_REVIEW",
        source="self",
        notes=notes,
        created_by=ctx.profile_id,
    )
    try:
        run_or_conflict(session, lambda: session.add(record), "You are already punched in.")
    except ConflictError as exc:
        raise AlreadyPunchedInError() from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="attendance.punched_in",
        resource_type="attendance",
        resource_id=record.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={"presence_verified": False},
    )
    return record


def punch_out(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, notes: str | None
) -> AttendanceRecord:
    require(ctx, Perm.ATTENDANCE_PUNCH, org, branch_id)
    staff = own_staff(session, ctx, org)
    record = AttendanceRepository(session).open_session(org, staff.id)
    if record is None:
        raise NotPunchedInError()
    if record.branch_id != branch_id:
        raise ConflictError("You are punched in at a different branch.")
    if record.punched_in_at is None:
        raise NotPunchedInError()
    now = datetime.now(UTC)
    record.punched_out_at = max(now, record.punched_in_at + timedelta(microseconds=1))
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="attendance.punched_out",
        resource_type="attendance",
        resource_id=record.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={"presence_verified": False},
    )
    return record


def correct(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    record_id: uuid.UUID,
    data: AttendanceCorrect,
) -> AttendanceRecord:
    record = AttendanceRepository(session).get(org, record_id)
    if record is None:
        raise NotFoundError()
    require(ctx, Perm.ATTENDANCE_CORRECT, org, record.branch_id)
    own = own_staff(session, ctx, org)
    is_admin = any(
        grant.organization_id == org and grant.branch_id is None and grant.role_key == RoleKey.OWNER
        for grant in ctx.grants
    )
    if record.staff_id == own.id and not is_admin:
        raise ForbiddenError("You cannot edit your own attendance record.")
    if record.staff_id != own.id and not is_admin:
        raise ForbiddenError("Only an Admin may edit another person's attendance.")
    if not is_admin:
        raise ForbiddenError("Only an Admin may override attendance.")
    before = _snapshot(record)
    changes = data.model_dump(exclude_unset=True, exclude={"reason", "clear_punch_out"})
    if not changes and not data.clear_punch_out:
        raise UnprocessableError("Nothing to correct.")
    for key, value in changes.items():
        setattr(record, key, value)
    if data.clear_punch_out:
        record.punched_out_at = None
    if record.source == "self":
        record.source = "manual"

    def apply() -> None:
        session.flush()

    run_or_conflict(
        session,
        apply,
        "That correction would make the record inconsistent (check times and status).",
    )
    after = _snapshot(record)
    session.execute(
        insert(AttendanceCorrection).values(
            id=uuid.uuid4(),
            organization_id=org,
            branch_id=record.branch_id,
            attendance_id=record.id,
            corrected_by=ctx.profile_id,
            reason=data.reason,
            before_state=before,
            after_state=after,
        )
    )
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="attendance.corrected",
        resource_type="attendance",
        resource_id=record.id,
        organization_id=org,
        branch_id=record.branch_id,
        metadata={"reason": data.reason, "fields": sorted(changes)},
    )
    return record


def create_manual(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: AttendanceManualCreate
) -> AttendanceRecord:
    """A manager records an absence, leave day or a missed punch for someone, with a reason."""
    require(ctx, Perm.ATTENDANCE_CORRECT, org, data.branch_id)
    own = own_staff(session, ctx, org)
    is_admin = any(
        grant.organization_id == org and grant.branch_id is None and grant.role_key == RoleKey.OWNER
        for grant in ctx.grants
    )
    if data.staff_id == own.id and not is_admin:
        raise ForbiddenError("You cannot edit your own attendance record.")
    if data.staff_id != own.id and not is_admin:
        raise ForbiddenError("Only an Admin may create another person's attendance record.")
    if not AppointmentRepository(session).assigned_to_branch(org, data.staff_id, data.branch_id):
        raise UnprocessableError("That staff member is not assigned to this branch.")
    record = AttendanceRecord(
        id=uuid.uuid4(),
        organization_id=org,
        staff_id=data.staff_id,
        branch_id=data.branch_id,
        attendance_date=data.attendance_date,
        punched_in_at=data.punched_in_at,
        punched_out_at=data.punched_out_at,
        status=data.status,
        source="manual",
        notes=data.notes,
        created_by=ctx.profile_id,
    )
    run_or_conflict(
        session,
        lambda: session.add(record),
        "That record conflicts with an open punch-in or is inconsistent.",
    )
    session.execute(
        insert(AttendanceCorrection).values(
            id=uuid.uuid4(),
            organization_id=org,
            branch_id=data.branch_id,
            attendance_id=record.id,
            corrected_by=ctx.profile_id,
            reason=data.reason,
            before_state={},
            after_state=_snapshot(record),
        )
    )
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="attendance.recorded_manually",
        resource_type="attendance",
        resource_id=record.id,
        organization_id=org,
        branch_id=data.branch_id,
        metadata={"reason": data.reason, "status": data.status},
    )
    return record


def to_read(
    session: Session, org: uuid.UUID, records: list[AttendanceRecord]
) -> list[AttendanceRead]:
    names = AppointmentRepository(session).staff_names(org, [r.staff_id for r in records])
    zones = {
        b.id: b.timezone
        for b in session.scalars(
            select(Branch).where(Branch.id.in_({r.branch_id for r in records} or {uuid.uuid4()}))
        )
    }
    return [
        AttendanceRead(
            id=r.id,
            staff_id=r.staff_id,
            staff_name=names.get(r.staff_id),
            branch_id=r.branch_id,
            attendance_date=r.attendance_date,
            punched_in_at=r.punched_in_at,
            punched_out_at=r.punched_out_at,
            status=r.status,
            source=r.source,
            location_status=r.location_status,
            notes=r.notes,
            timezone=zones.get(r.branch_id),
            presence_verified=r.location_status == "verified",
        )
        for r in records
    ]


def ensure_can_view(ctx: AuthContext, org: uuid.UUID) -> None:
    if not (
        ctx.has_permission_anywhere_in(Perm.ATTENDANCE_READ, org)
        or ctx.has_permission_anywhere_in(Perm.ATTENDANCE_PUNCH, org)
    ):
        raise ForbiddenError()

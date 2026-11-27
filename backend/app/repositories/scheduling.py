"""Data access for Phase 4. Queries run as the restricted role, so RLS decides every row."""

import uuid
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.models import (
    Appointment,
    AppointmentInternalNote,
    AppointmentService,
    AppointmentStatusHistory,
    AttendanceCorrection,
    AttendanceRecord,
    Customer,
    LeaveRequest,
    LeaveType,
    Notification,
    Service,
    ServiceVariant,
    StaffBranchAssignment,
    StaffMember,
    StaffSchedule,
    StaffScheduleBreak,
    StaffScheduleOverride,
    StaffServiceSkill,
)
from app.services.availability import Busy, LeaveSpan


class CustomerRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, org: uuid.UUID, customer_id: uuid.UUID) -> Customer | None:
        return self._s.scalars(
            select(Customer).where(Customer.organization_id == org, Customer.id == customer_id)
        ).first()

    def find_for_profile(self, org: uuid.UUID, profile_id: uuid.UUID) -> Customer | None:
        return self._s.scalars(
            select(Customer).where(
                Customer.organization_id == org, Customer.user_profile_id == profile_id
            )
        ).first()

    def search(
        self, org: uuid.UUID, q: str | None, limit: int, offset: int
    ) -> tuple[list[Customer], int]:
        base = select(Customer).where(Customer.organization_id == org, Customer.status == "active")
        if q:
            like = f"%{q.strip()}%"
            base = base.where(or_(Customer.full_name.ilike(like), Customer.phone.ilike(like)))
        total = self._s.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self._s.scalars(
            base.order_by(Customer.full_name, Customer.id).limit(limit).offset(offset)
        )
        return list(rows), total

    def get_many(self, org: uuid.UUID, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Customer]:
        wanted = list(set(ids))
        if not wanted:
            return {}
        rows = self._s.scalars(
            select(Customer).where(Customer.organization_id == org, Customer.id.in_(wanted))
        )
        return {c.id: c for c in rows}


class AppointmentRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, org: uuid.UUID, appointment_id: uuid.UUID) -> Appointment | None:
        return self._s.scalars(
            select(Appointment).where(
                Appointment.organization_id == org, Appointment.id == appointment_id
            )
        ).first()

    def list_page(
        self,
        org: uuid.UUID,
        *,
        branch_id: uuid.UUID | None,
        staff_id: uuid.UUID | None,
        statuses: Sequence[str] | None,
        starts_from: datetime | None,
        starts_before: datetime | None,
        query: str | None,
        sources: Sequence[str] | None,
        limit: int,
        offset: int,
        newest_first: bool = False,
    ) -> tuple[list[Appointment], int]:
        base = select(Appointment).where(Appointment.organization_id == org)
        if branch_id:
            base = base.where(Appointment.branch_id == branch_id)
        if staff_id:
            base = base.where(
                or_(Appointment.staff_id == staff_id, Appointment.requested_staff_id == staff_id)
            )
        if statuses:
            base = base.where(Appointment.status.in_(statuses))
        if sources:
            base = base.where(Appointment.source.in_(sources))
        if starts_from:
            base = base.where(Appointment.starts_at >= starts_from)
        if starts_before:
            base = base.where(Appointment.starts_at < starts_before)
        if query:
            like = f"%{query.strip()}%"
            matching = select(Customer.id).where(
                Customer.organization_id == org,
                or_(Customer.full_name.ilike(like), Customer.phone.ilike(like)),
            )
            base = base.where(Appointment.customer_id.in_(matching))
        total = self._s.scalar(select(func.count()).select_from(base.subquery())) or 0
        order = (
            (Appointment.starts_at.desc(), Appointment.id)
            if newest_first
            else (Appointment.starts_at, Appointment.id)
        )
        rows = self._s.scalars(base.order_by(*order).limit(limit).offset(offset))
        return list(rows), total

    def services_for(
        self, org: uuid.UUID, appointment_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[tuple[AppointmentService, str, str | None]]]:
        if not appointment_ids:
            return {}
        rows = self._s.execute(
            select(AppointmentService, Service.name, ServiceVariant.label)
            .join(
                Service,
                (Service.id == AppointmentService.service_id)
                & (Service.organization_id == AppointmentService.organization_id),
            )
            .outerjoin(ServiceVariant, ServiceVariant.id == AppointmentService.variant_id)
            .where(
                AppointmentService.organization_id == org,
                AppointmentService.appointment_id.in_(list(appointment_ids)),
                AppointmentService.is_active.is_(True),
            )
            .order_by(AppointmentService.sort_order, AppointmentService.created_at)
        ).all()
        grouped: dict[uuid.UUID, list[tuple[AppointmentService, str, str | None]]] = {}
        for line, name, label in rows:
            grouped.setdefault(line.appointment_id, []).append((line, name, label))
        return grouped

    def active_lines(self, org: uuid.UUID, appointment_id: uuid.UUID) -> list[AppointmentService]:
        return list(
            self._s.scalars(
                select(AppointmentService).where(
                    AppointmentService.organization_id == org,
                    AppointmentService.appointment_id == appointment_id,
                    AppointmentService.is_active.is_(True),
                )
            )
        )

    def history(self, org: uuid.UUID, appointment_id: uuid.UUID) -> list[AppointmentStatusHistory]:
        return list(
            self._s.scalars(
                select(AppointmentStatusHistory)
                .where(
                    AppointmentStatusHistory.organization_id == org,
                    AppointmentStatusHistory.appointment_id == appointment_id,
                )
                .order_by(AppointmentStatusHistory.created_at, AppointmentStatusHistory.id)
            )
        )

    def notes(self, org: uuid.UUID, appointment_id: uuid.UUID) -> list[AppointmentInternalNote]:
        return list(
            self._s.scalars(
                select(AppointmentInternalNote)
                .where(
                    AppointmentInternalNote.organization_id == org,
                    AppointmentInternalNote.appointment_id == appointment_id,
                )
                .order_by(AppointmentInternalNote.created_at, AppointmentInternalNote.id)
            )
        )

    # -- availability facts (definer functions expose only time ranges, see migration 0003) ----------------
    def lock_staff(self, staff_id: uuid.UUID) -> None:
        """Serialize concurrent bookings for one person until the transaction ends."""
        self._s.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"staff-booking:{staff_id}"},
        )

    def busy(
        self,
        org: uuid.UUID,
        staff_id: uuid.UUID,
        around: datetime,
        until: datetime | None,
        exclude: uuid.UUID | None,
    ) -> list[Busy]:
        rows = self._s.execute(
            text(
                "SELECT starts_at, ends_at FROM salonos_private.staff_busy_intervals(:o, :s, :f, :t, :x)"
            ),
            {
                "o": org,
                "s": staff_id,
                "f": around - timedelta(days=1),
                "t": (until or around) + timedelta(days=1),
                "x": exclude,
            },
        ).all()
        return [Busy(starts_at=r[0], ends_at=r[1]) for r in rows]

    def approved_leave(self, org: uuid.UUID, staff_id: uuid.UUID, day: date) -> list[LeaveSpan]:
        rows = self._s.execute(
            text(
                "SELECT start_date, end_date FROM salonos_private.approved_leave_spans(:o, :s, :f, :t)"
            ),
            {"o": org, "s": staff_id, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
        ).all()
        return [LeaveSpan(start_date=r[0], end_date=r[1]) for r in rows]

    # -- directory helpers ---------------------------------------------------------------------------------
    def staff_names(self, org: uuid.UUID, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        wanted = sorted({i for i in ids})
        if not wanted:
            return {}
        rows = self._s.execute(
            text("SELECT id, name FROM salonos_private.staff_public_names(:o, :ids)"),
            {"o": org, "ids": wanted},
        ).all()
        return {r[0]: r[1] for r in rows}

    def bookable_staff(
        self, org: uuid.UUID, branch_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, str, str | None]]:
        rows = self._s.execute(
            text("SELECT id, name, designation FROM salonos_private.bookable_staff(:o, :b)"),
            {"o": org, "b": branch_id},
        ).all()
        return [(r[0], r[1], r[2]) for r in rows]

    def assigned_to_branch(self, org: uuid.UUID, staff_id: uuid.UUID, branch_id: uuid.UUID) -> bool:
        return bool(
            self._s.scalar(
                text("SELECT salonos_private.staff_assigned_to_branch(:o, :s, :b)"),
                {"o": org, "s": staff_id, "b": branch_id},
            )
        )

    def skills(self, org: uuid.UUID, staff_id: uuid.UUID) -> set[uuid.UUID]:
        rows = self._s.scalars(
            select(StaffServiceSkill.service_id).where(
                StaffServiceSkill.organization_id == org,
                StaffServiceSkill.staff_id == staff_id,
                StaffServiceSkill.is_active.is_(True),
            )
        )
        return set(rows)


class ScheduleRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def active_rows(
        self, org: uuid.UUID, staff_id: uuid.UUID, branch_id: uuid.UUID
    ) -> list[StaffSchedule]:
        return list(
            self._s.scalars(
                select(StaffSchedule)
                .where(
                    StaffSchedule.organization_id == org,
                    StaffSchedule.staff_id == staff_id,
                    StaffSchedule.branch_id == branch_id,
                    StaffSchedule.status == "active",
                )
                .order_by(StaffSchedule.weekday, StaffSchedule.effective_from)
            )
        )

    def rows_for_branch(
        self, org: uuid.UUID, branch_id: uuid.UUID | None, staff_id: uuid.UUID | None
    ) -> list[StaffSchedule]:
        stmt = select(StaffSchedule).where(
            StaffSchedule.organization_id == org, StaffSchedule.status == "active"
        )
        if branch_id:
            stmt = stmt.where(StaffSchedule.branch_id == branch_id)
        if staff_id:
            stmt = stmt.where(StaffSchedule.staff_id == staff_id)
        return list(self._s.scalars(stmt.order_by(StaffSchedule.staff_id, StaffSchedule.weekday)))

    def breaks_for(
        self, schedule_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[StaffScheduleBreak]]:
        if not schedule_ids:
            return {}
        rows = self._s.scalars(
            select(StaffScheduleBreak)
            .where(
                StaffScheduleBreak.schedule_id.in_(list(schedule_ids)),
                StaffScheduleBreak.is_active.is_(True),
            )
            .order_by(StaffScheduleBreak.start_time)
        )
        grouped: dict[uuid.UUID, list[StaffScheduleBreak]] = {}
        for row in rows:
            grouped.setdefault(row.schedule_id, []).append(row)
        return grouped

    def overrides(
        self,
        org: uuid.UUID,
        *,
        staff_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        start: date | None,
        end: date | None,
    ) -> list[StaffScheduleOverride]:
        stmt = select(StaffScheduleOverride).where(
            StaffScheduleOverride.organization_id == org, StaffScheduleOverride.status == "active"
        )
        if staff_id:
            stmt = stmt.where(StaffScheduleOverride.staff_id == staff_id)
        if branch_id:
            stmt = stmt.where(StaffScheduleOverride.branch_id == branch_id)
        if start:
            stmt = stmt.where(StaffScheduleOverride.on_date >= start)
        if end:
            stmt = stmt.where(StaffScheduleOverride.on_date <= end)
        return list(self._s.scalars(stmt.order_by(StaffScheduleOverride.on_date)))

    def get_override(self, org: uuid.UUID, override_id: uuid.UUID) -> StaffScheduleOverride | None:
        return self._s.scalars(
            select(StaffScheduleOverride).where(
                StaffScheduleOverride.organization_id == org,
                StaffScheduleOverride.id == override_id,
            )
        ).first()

    def staff_in_branch(self, org: uuid.UUID, branch_id: uuid.UUID) -> list[StaffMember]:
        return list(
            self._s.scalars(
                select(StaffMember)
                .join(
                    StaffBranchAssignment,
                    (StaffBranchAssignment.staff_id == StaffMember.id)
                    & (StaffBranchAssignment.organization_id == StaffMember.organization_id),
                )
                .where(
                    StaffMember.organization_id == org,
                    StaffMember.status == "active",
                    StaffBranchAssignment.branch_id == branch_id,
                    StaffBranchAssignment.status == "active",
                )
                .order_by(StaffMember.full_name)
            )
        )


class AttendanceRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, org: uuid.UUID, record_id: uuid.UUID) -> AttendanceRecord | None:
        return self._s.scalars(
            select(AttendanceRecord).where(
                AttendanceRecord.organization_id == org, AttendanceRecord.id == record_id
            )
        ).first()

    def open_session(self, org: uuid.UUID, staff_id: uuid.UUID) -> AttendanceRecord | None:
        return self._s.scalars(
            select(AttendanceRecord).where(
                AttendanceRecord.organization_id == org,
                AttendanceRecord.staff_id == staff_id,
                AttendanceRecord.punched_in_at.is_not(None),
                AttendanceRecord.punched_out_at.is_(None),
            )
        ).first()

    def list_page(
        self,
        org: uuid.UUID,
        *,
        staff_id: uuid.UUID | None,
        branch_id: uuid.UUID | None,
        start: date | None,
        end: date | None,
        limit: int,
        offset: int,
    ) -> tuple[list[AttendanceRecord], int]:
        base = select(AttendanceRecord).where(AttendanceRecord.organization_id == org)
        if staff_id:
            base = base.where(AttendanceRecord.staff_id == staff_id)
        if branch_id:
            base = base.where(AttendanceRecord.branch_id == branch_id)
        if start:
            base = base.where(AttendanceRecord.attendance_date >= start)
        if end:
            base = base.where(AttendanceRecord.attendance_date <= end)
        total = self._s.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self._s.scalars(
            base.order_by(
                AttendanceRecord.attendance_date.desc(), AttendanceRecord.punched_in_at.desc()
            )
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total

    def corrections(self, org: uuid.UUID, record_id: uuid.UUID) -> list[AttendanceCorrection]:
        return list(
            self._s.scalars(
                select(AttendanceCorrection)
                .where(
                    AttendanceCorrection.organization_id == org,
                    AttendanceCorrection.attendance_id == record_id,
                )
                .order_by(AttendanceCorrection.created_at)
            )
        )


class LeaveRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def types(self, org: uuid.UUID, include_inactive: bool) -> list[LeaveType]:
        stmt = select(LeaveType).where(LeaveType.organization_id == org)
        if not include_inactive:
            stmt = stmt.where(LeaveType.status == "active")
        return list(self._s.scalars(stmt.order_by(LeaveType.name)))

    def get_type(self, org: uuid.UUID, type_id: uuid.UUID) -> LeaveType | None:
        return self._s.scalars(
            select(LeaveType).where(LeaveType.organization_id == org, LeaveType.id == type_id)
        ).first()

    def get(self, org: uuid.UUID, request_id: uuid.UUID) -> LeaveRequest | None:
        return self._s.scalars(
            select(LeaveRequest).where(
                LeaveRequest.organization_id == org, LeaveRequest.id == request_id
            )
        ).first()

    def overlapping_open(
        self, org: uuid.UUID, staff_id: uuid.UUID, start: date, end: date
    ) -> list[LeaveRequest]:
        return list(
            self._s.scalars(
                select(LeaveRequest).where(
                    LeaveRequest.organization_id == org,
                    LeaveRequest.staff_id == staff_id,
                    LeaveRequest.status.in_(("PENDING", "MANAGER_APPROVED", "APPROVED")),
                    LeaveRequest.start_date <= end,
                    LeaveRequest.end_date >= start,
                )
            )
        )

    def list_page(
        self,
        org: uuid.UUID,
        *,
        staff_id: uuid.UUID | None,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[LeaveRequest], int]:
        base = select(LeaveRequest).where(LeaveRequest.organization_id == org)
        if staff_id:
            base = base.where(LeaveRequest.staff_id == staff_id)
        if status:
            base = base.where(LeaveRequest.status == status)
        total = self._s.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self._s.scalars(
            base.order_by(LeaveRequest.start_date.desc(), LeaveRequest.id)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total


class NotificationRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def list_page(
        self, org: uuid.UUID, profile_id: uuid.UUID, *, unread_only: bool, limit: int, offset: int
    ) -> tuple[list[Notification], int, int]:
        base = select(Notification).where(
            Notification.organization_id == org, Notification.recipient_profile_id == profile_id
        )
        unread = (
            self._s.scalar(
                select(func.count()).select_from(
                    base.where(Notification.read_at.is_(None)).subquery()
                )
            )
            or 0
        )
        if unread_only:
            base = base.where(Notification.read_at.is_(None))
        total = self._s.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self._s.scalars(
            base.order_by(Notification.created_at.desc(), Notification.id)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total, unread

    def get(
        self, org: uuid.UUID, profile_id: uuid.UUID, notification_id: uuid.UUID
    ) -> Notification | None:
        return self._s.scalars(
            select(Notification).where(
                Notification.organization_id == org,
                Notification.recipient_profile_id == profile_id,
                Notification.id == notification_id,
            )
        ).first()

    def recipients(
        self, org: uuid.UUID, branch_id: uuid.UUID | None, permission: str
    ) -> list[uuid.UUID]:
        rows = self._s.execute(
            text("SELECT salonos_private.profiles_with_permission(:o, :b, :p)"),
            {"o": org, "b": branch_id, "p": permission},
        ).all()
        return [r[0] for r in rows]

    def recipients_for_staff(
        self, org: uuid.UUID, staff_id: uuid.UUID, permission: str
    ) -> list[uuid.UUID]:
        rows = self._s.execute(
            text("SELECT salonos_private.profiles_for_staff_permission(:o, :s, :p)"),
            {"o": org, "s": staff_id, "p": permission},
        ).all()
        return [r[0] for r in rows]


def as_dict(**values: Any) -> dict[str, Any]:
    return values

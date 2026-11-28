"""Appointments: creation, confirmation, lifecycle, rescheduling, walk-ins and availability.

Business rules live here (never in route handlers or the UI):
  * Customer-created bookings start PENDING; only holders of appointment.confirm confirm or reject them.
  * Statuses move along explicit edges only; COMPLETED / CANCELLED / NO_SHOW are final (also enforced by a
    database trigger). Every meaningful change writes an append-only history row and an audit event.
  * A stylist must be assigned to the branch, may never be double-booked, and cannot be booked during approved
    leave. Schedule-based unavailability can be knowingly overridden by someone who may assign stylists.
  * Missing information is reported, never invented: no schedule -> "unverified"; no duration -> no end time and
    the booking is flagged for manual scheduling.
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Appointment,
    AppointmentInternalNote,
    AppointmentService,
    AppointmentStatusHistory,
    Branch,
    Customer,
    Service,
    ServiceVariant,
    StaffMember,
)
from app.repositories.branches import BranchRepository
from app.repositories.scheduling import (
    AppointmentRepository,
    CustomerRepository,
    NotificationRepository,
    ScheduleRepository,
)
from app.schemas.scheduling import (
    AppointmentCreate,
    AppointmentRead,
    AppointmentServiceRead,
    AppointmentUpdate,
    AssignBody,
    AvailabilityRead,
    BookingRequestCreate,
    CandidateAvailability,
    ChangeRequestBody,
    ConfirmBody,
    CustomerBrief,
    PersonBrief,
    RescheduleBody,
    ServiceItem,
    StatusBody,
    WalkInCreate,
)
from app.services.audit_service import record_audit_event
from app.services.availability import (
    Availability,
    OverrideRow,
    ScheduleRow,
    StaffFacts,
    end_from_duration,
    evaluate,
    evaluate_hours,
    load_timezone,
    total_minutes,
)
from app.services.booking_hours import load_hours
from app.services.branch_service import readiness_checks
from app.services.customer_identity import ensure_customer
from app.services.notification_service import Kind, notify
from app.services.portal_availability import verify_requested_slot

TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"CONFIRMED", "REJECTED", "EXPIRED", "CANCELLED"},
    "CONFIRMED": {"IN_PROGRESS", "CANCELLED", "NO_SHOW"},
    "IN_PROGRESS": {"COMPLETED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
    "NO_SHOW": set(),
    "REJECTED": set(),
    "EXPIRED": set(),
}
EDITABLE = {"PENDING", "CONFIRMED"}
PENDING_HOLD = timedelta(hours=12)


def pending_expiry(created_at: datetime, starts_at: datetime) -> datetime:
    """A request holds its slot 12 hours, or until one hour before the start, whichever comes first."""
    return min(created_at + PENDING_HOLD, starts_at - timedelta(hours=1))


class AppointmentConflictError(ConflictError):
    code = "appointment_conflict"
    message = "The stylist already has an appointment at that time."


class StylistUnavailableError(ConflictError):
    code = "stylist_unavailable"
    message = "The stylist is not available at that time."


class OutsideBusinessHoursError(ConflictError):
    code = "outside_business_hours"
    message = "The branch is closed at that time."


class BranchNotReadyError(ConflictError):
    code = "branch_not_ready"
    message = "This branch cannot accept online bookings yet."


class SlotUnavailableError(ConflictError):
    code = "slot_unavailable"
    message = "That time is no longer available. Please choose another time."


class InvalidTransitionError(ConflictError):
    code = "invalid_transition"
    message = "That status change is not allowed from the current status."


def require(ctx: AuthContext, permission: str, org: uuid.UUID, branch_id: uuid.UUID | None) -> None:
    if not ctx.has_permission(permission, org, branch_id):
        raise ForbiddenError()


def _now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- loading and validation
def _branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    if not BranchRepository(session).belongs_to_organization(org, branch_id):
        raise NotFoundError()
    branch = session.get(Branch, branch_id)
    if branch is None:  # a grant without branch.read: the timezone is simply unknown to this caller
        branch = Branch(id=branch_id, organization_id=org, name="", branch_code="")
    return branch


def _load_lines(
    session: Session, org: uuid.UUID, items: Sequence[ServiceItem]
) -> list[tuple[Service, ServiceVariant | None]]:
    out: list[tuple[Service, ServiceVariant | None]] = []
    for item in items:
        service = session.scalars(
            select(Service).where(Service.organization_id == org, Service.id == item.service_id)
        ).first()
        if service is None or service.status != "active":
            raise UnprocessableError("A requested service does not exist or is not active.")
        variant: ServiceVariant | None = None
        if item.variant_id is not None:
            variant = session.scalars(
                select(ServiceVariant).where(
                    ServiceVariant.organization_id == org,
                    ServiceVariant.service_id == service.id,
                    ServiceVariant.id == item.variant_id,
                )
            ).first()
            if variant is None or variant.status != "active":
                raise UnprocessableError("A requested option does not exist or is not active.")
        out.append((service, variant))
    return out


def _line_duration(service: Service, variant: ServiceVariant | None) -> int | None:
    if variant is not None and variant.duration_minutes is not None:
        return variant.duration_minutes
    return service.duration_minutes


def duration_of(lines: Sequence[tuple[Service, ServiceVariant | None]]) -> int | None:
    return total_minutes(
        [_line_duration(s, v) for s, v in lines], [s.buffer_minutes for s, _ in lines]
    )


def _resolve_end(
    starts_at: datetime, explicit_end: datetime | None, minutes: int | None
) -> datetime | None:
    if explicit_end is not None:
        if explicit_end <= starts_at:
            raise UnprocessableError("The end time must be after the start time.")
        return explicit_end
    return end_from_duration(starts_at, minutes)


def _require_bookable(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, staff_id: uuid.UUID
) -> None:
    if not AppointmentRepository(session).assigned_to_branch(org, staff_id, branch_id):
        raise UnprocessableError("That staff member is not assigned to this branch.")


def load_facts(
    session: Session,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    branch_id: uuid.UUID,
    starts_at: datetime,
    ends_at: datetime | None,
    exclude: uuid.UUID | None = None,
) -> StaffFacts:
    schedules_repo = ScheduleRepository(session)
    appointments = AppointmentRepository(session)
    rows = schedules_repo.active_rows(org, staff_id, branch_id)
    breaks = schedules_repo.breaks_for([r.id for r in rows])
    day = starts_at.date()
    from datetime import timedelta

    return StaffFacts(
        schedules=[
            ScheduleRow(
                weekday=r.weekday,
                start_time=r.start_time,
                end_time=r.end_time,
                effective_from=r.effective_from,
                effective_to=r.effective_to,
                breaks=tuple((b.start_time, b.end_time) for b in breaks.get(r.id, [])),
            )
            for r in rows
        ],
        overrides=[
            OverrideRow(
                on_date=o.on_date,
                kind="day_off" if o.kind == "day_off" else "custom_hours",
                start_time=o.start_time,
                end_time=o.end_time,
            )
            for o in schedules_repo.overrides(
                org,
                staff_id=staff_id,
                branch_id=branch_id,
                start=day - timedelta(days=1),
                end=day + timedelta(days=1),
            )
        ],
        approved_leave=appointments.approved_leave(org, staff_id, day),
        busy=appointments.busy(org, staff_id, starts_at, ends_at, exclude),
    )


def check_hours(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch: Branch,
    starts_at: datetime,
    ends_at: datetime | None,
    *,
    override_schedule: bool = False,
    override_reason: str | None = None,
) -> list[str]:
    """Refuse a booking outside the branch's opening hours or on a closure (master prompt 3.1).

    A person who may assign stylists (Manager or Admin) can override it knowingly: `override_schedule` plus a reason of
    at least 3 characters. The override is audited. Returns the unverified reasons (hours or time zone not set)."""
    zone = load_timezone(branch.timezone)
    if zone is None:
        return []
    hours = load_hours(session, org, branch.id, starts_at.astimezone(zone).date())
    blocking, unverified = evaluate_hours(hours, starts_at, ends_at, zone)
    if not blocking:
        return unverified
    reason = (override_reason or "").strip()
    if not (
        override_schedule
        and len(reason) >= 3
        and ctx.has_permission(Perm.APPOINTMENT_ASSIGN, org, branch.id)
    ):
        raise OutsideBusinessHoursError(
            extra={
                "reasons": blocking,
                "overridable": True,
                "override_needs": "override_schedule=true, override_reason (3+ characters) and appointment.assign",
            }
        )
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="appointment.hours_override",
        resource_type="branch",
        resource_id=branch.id,
        organization_id=org,
        branch_id=branch.id,
        metadata={
            "reasons": blocking,
            "reason": reason,
            "starts_at": starts_at.isoformat(),
        },
    )
    return unverified


def check_stylist(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch: Branch,
    staff_id: uuid.UUID,
    starts_at: datetime,
    ends_at: datetime | None,
    *,
    exclude: uuid.UUID | None,
    override_schedule: bool,
) -> Availability:
    """Raise a 409 when the person cannot take the slot; otherwise return what is (not) verified."""
    _require_bookable(session, org, branch.id, staff_id)
    AppointmentRepository(session).lock_staff(staff_id)
    facts = load_facts(session, org, staff_id, branch.id, starts_at, ends_at, exclude)
    result = evaluate(facts, starts_at, ends_at, load_timezone(branch.timezone))
    if "appointment_conflict" in result.reasons:
        raise AppointmentConflictError(extra={"reasons": result.reasons})
    if result.status == "unavailable":
        may_override = (
            override_schedule
            and result.overridable
            and ctx.has_permission(Perm.APPOINTMENT_ASSIGN, org, branch.id)
        )
        if not may_override:
            raise StylistUnavailableError(
                extra={"reasons": result.reasons, "overridable": result.overridable}
            )
    return result


# --------------------------------------------------------------------------- history, audit, notifications
def _history(
    session: Session,
    ctx: AuthContext,
    appointment: Appointment,
    event: str,
    *,
    from_status: str | None = None,
    to_status: str | None = None,
    reason: str | None = None,
    from_starts_at: datetime | None = None,
    to_starts_at: datetime | None = None,
) -> None:
    session.execute(
        insert(AppointmentStatusHistory).values(
            id=uuid.uuid4(),
            organization_id=appointment.organization_id,
            branch_id=appointment.branch_id,
            appointment_id=appointment.id,
            event_type=event,
            from_status=from_status,
            to_status=to_status,
            from_starts_at=from_starts_at,
            to_starts_at=to_starts_at,
            reason=reason,
            changed_by=ctx.profile_id,
        )
    )


def _audit(
    session: Session, ctx: AuthContext, appointment: Appointment, action: str, **meta: Any
) -> None:
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=action,
        resource_type="appointment",
        resource_id=appointment.id,
        organization_id=appointment.organization_id,
        branch_id=appointment.branch_id,
        metadata={"status": appointment.status, **meta},
    )


def _participants(
    session: Session, appointment: Appointment
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    customer = session.get(Customer, appointment.customer_id)
    staff = session.get(StaffMember, appointment.staff_id) if appointment.staff_id else None
    return (
        customer.user_profile_id if customer else None,
        staff.user_profile_id if staff else None,
    )


def _notify_participants(
    session: Session, ctx: AuthContext, appointment: Appointment, kind: str, title: str, body: str
) -> None:
    customer_profile, staff_profile = _participants(session, appointment)
    notify(
        session,
        actor=ctx.profile_id,
        org=appointment.organization_id,
        branch_id=appointment.branch_id,
        recipients=[customer_profile, staff_profile],
        kind=kind,
        title=title,
        body=body,
        resource_type="appointment",
        resource_id=appointment.id,
    )


def _notify_confirmers(
    session: Session, ctx: AuthContext, appointment: Appointment, kind: str, title: str, body: str
) -> None:
    notify(
        session,
        actor=ctx.profile_id,
        org=appointment.organization_id,
        branch_id=appointment.branch_id,
        recipients=NotificationRepository(session).recipients(
            appointment.organization_id, appointment.branch_id, Perm.APPOINTMENT_CONFIRM
        ),
        kind=kind,
        title=title,
        body=body,
        resource_type="appointment",
        resource_id=appointment.id,
    )


def _add_lines(
    session: Session,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    lines: Sequence[tuple[Service, ServiceVariant | None]],
) -> None:
    for index, (service, variant) in enumerate(lines):
        session.execute(
            insert(AppointmentService).values(
                id=uuid.uuid4(),
                organization_id=org,
                appointment_id=appointment_id,
                service_id=service.id,
                variant_id=variant.id if variant else None,
                duration_minutes=_line_duration(service, variant),
                buffer_minutes=service.buffer_minutes,
                sort_order=index,
            )
        )


def _internal_note(session: Session, ctx: AuthContext, appointment: Appointment, body: str) -> None:
    session.execute(
        insert(AppointmentInternalNote).values(
            id=uuid.uuid4(),
            organization_id=appointment.organization_id,
            branch_id=appointment.branch_id,
            appointment_id=appointment.id,
            body=body,
            created_by=ctx.profile_id,
        )
    )


# --------------------------------------------------------------------------- reads
def get_visible(session: Session, org: uuid.UUID, appointment_id: uuid.UUID) -> Appointment:
    appointment = AppointmentRepository(session).get(org, appointment_id)
    if appointment is None:
        raise NotFoundError()
    return appointment


def service_state(appointment: Appointment) -> str:
    return {
        "PENDING": "awaiting_confirmation",
        "IN_PROGRESS": "in_service",
        "COMPLETED": "done",
        "CANCELLED": "closed",
        "NO_SHOW": "closed",
        "REJECTED": "closed",
        "EXPIRED": "closed",
    }.get(
        appointment.status,
        "waiting" if appointment.source == "walk_in" and appointment.arrival_at else "scheduled",
    )


def to_read(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointments: Sequence[Appointment]
) -> list[AppointmentRead]:
    repo = AppointmentRepository(session)
    customers = CustomerRepository(session).get_many(org, [a.customer_id for a in appointments])
    names = repo.staff_names(
        org,
        [i for a in appointments for i in (a.staff_id, a.requested_staff_id) if i is not None],
    )
    lines = repo.services_for(org, [a.id for a in appointments])
    if not appointments:
        return []
    timezones = {
        b.id: b.timezone
        for b in session.scalars(
            select(Branch).where(Branch.id.in_({a.branch_id for a in appointments}))
        )
    }
    out: list[AppointmentRead] = []
    for a in appointments:
        customer = customers.get(a.customer_id)
        can_see_contact = ctx.has_permission(Perm.APPOINTMENT_READ, org, a.branch_id) or (
            customer is not None and customer.user_profile_id == ctx.profile_id
        )
        out.append(
            AppointmentRead(
                id=a.id,
                branch_id=a.branch_id,
                status=a.status,
                source=a.source,
                starts_at=a.starts_at,
                ends_at=a.ends_at,
                needs_manual_scheduling=a.needs_manual_scheduling,
                arrival_at=a.arrival_at,
                started_at=a.started_at,
                completed_at=a.completed_at,
                customer=(
                    CustomerBrief(
                        id=customer.id,
                        full_name=customer.full_name,
                        phone=customer.phone if can_see_contact else None,
                    )
                    if customer
                    else None
                ),
                staff=PersonBrief(id=a.staff_id, name=names.get(a.staff_id, ""))
                if a.staff_id
                else None,
                requested_staff=(
                    PersonBrief(id=a.requested_staff_id, name=names.get(a.requested_staff_id, ""))
                    if a.requested_staff_id
                    else None
                ),
                services=[
                    AppointmentServiceRead(
                        service_id=line.service_id,
                        variant_id=line.variant_id,
                        name=name,
                        variant_label=label,
                        duration_minutes=line.duration_minutes,
                    )
                    for line, name, label in lines.get(a.id, [])
                ],
                customer_note=a.customer_note,
                cancelled_reason=a.cancelled_reason,
                service_state=service_state(a),
                timezone=timezones.get(a.branch_id),
                created_at=a.created_at,
            )
        )
    return out


# --------------------------------------------------------------------------- creation
def _new_appointment(
    org: uuid.UUID,
    ctx: AuthContext,
    *,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID,
    source: str,
    status: str,
    starts_at: datetime,
    ends_at: datetime | None,
    staff_id: uuid.UUID | None,
    requested_staff_id: uuid.UUID | None,
    customer_note: str | None,
    arrival_at: datetime | None = None,
) -> Appointment:
    confirmed = status == "CONFIRMED"
    return Appointment(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        customer_id=customer_id,
        staff_id=staff_id,
        requested_staff_id=requested_staff_id,
        source=source,
        status=status,
        starts_at=starts_at,
        ends_at=ends_at,
        needs_manual_scheduling=ends_at is None,
        arrival_at=arrival_at,
        confirmed_by=ctx.profile_id if confirmed else None,
        confirmed_at=_now() if confirmed else None,
        customer_note=customer_note,
        created_by=ctx.profile_id,
    )


def create_appointment(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: AppointmentCreate
) -> Appointment:
    require(ctx, Perm.APPOINTMENT_CREATE, org, data.branch_id)
    if data.confirm:
        require(ctx, Perm.APPOINTMENT_CONFIRM, org, data.branch_id)
    if data.staff_id is not None:
        require(ctx, Perm.APPOINTMENT_ASSIGN, org, data.branch_id)
    branch = _branch(session, org, data.branch_id)
    if CustomerRepository(session).get(org, data.customer_id) is None:
        raise UnprocessableError("The customer does not exist.")
    lines = _load_lines(session, org, data.services)
    ends_at = _resolve_end(data.starts_at, data.ends_at, duration_of(lines))
    if data.requested_staff_id is not None:
        _require_bookable(session, org, branch.id, data.requested_staff_id)
    check_hours(
        session,
        ctx,
        org,
        branch,
        data.starts_at,
        ends_at,
        override_schedule=data.override_schedule,
        override_reason=data.override_reason,
    )
    if data.staff_id is not None:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            data.staff_id,
            data.starts_at,
            ends_at,
            exclude=None,
            override_schedule=data.override_schedule,
        )
    appointment = _new_appointment(
        org,
        ctx,
        branch_id=branch.id,
        customer_id=data.customer_id,
        source="internal",
        status="CONFIRMED" if data.confirm else "PENDING",
        starts_at=data.starts_at,
        ends_at=ends_at,
        staff_id=data.staff_id,
        requested_staff_id=data.requested_staff_id,
        customer_note=data.customer_note,
    )
    session.add(appointment)
    session.flush()
    _add_lines(session, org, appointment.id, lines)
    if data.internal_note:
        _internal_note(session, ctx, appointment, data.internal_note)
    _history(session, ctx, appointment, "created", to_status=appointment.status)
    _audit(session, ctx, appointment, "appointment.created", source="internal")
    return appointment


def create_walk_in(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: WalkInCreate
) -> Appointment:
    require(ctx, Perm.APPOINTMENT_CREATE, org, data.branch_id)
    if data.staff_id is not None:
        require(ctx, Perm.APPOINTMENT_ASSIGN, org, data.branch_id)
    branch = _branch(session, org, data.branch_id)
    repo = CustomerRepository(session)
    if data.customer_id is not None:
        customer = repo.get(org, data.customer_id)
        if customer is None:
            raise UnprocessableError("The customer does not exist.")
    else:
        if data.new_customer is None:
            raise UnprocessableError("Provide a customer.")
        customer = Customer(
            id=uuid.uuid4(),
            organization_id=org,
            full_name=data.new_customer.full_name,
            phone=data.new_customer.phone,
            created_by=ctx.profile_id,
        )
        session.add(customer)
        session.flush()
    lines = _load_lines(session, org, data.services)
    arrival = data.arrival_at or _now()
    ends_at = end_from_duration(arrival, duration_of(lines))
    if data.requested_staff_id is not None:
        _require_bookable(session, org, branch.id, data.requested_staff_id)
    check_hours(
        session,
        ctx,
        org,
        branch,
        arrival,
        ends_at,
        override_schedule=data.override_schedule,
        override_reason=data.override_reason,
    )
    if data.staff_id is not None:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            data.staff_id,
            arrival,
            ends_at,
            exclude=None,
            override_schedule=data.override_schedule,
        )
    can_confirm = ctx.has_permission(Perm.APPOINTMENT_CONFIRM, org, branch.id)
    appointment = _new_appointment(
        org,
        ctx,
        branch_id=branch.id,
        customer_id=customer.id,
        source="walk_in",
        status="CONFIRMED" if can_confirm else "PENDING",
        starts_at=arrival,
        ends_at=ends_at,
        staff_id=data.staff_id,
        requested_staff_id=data.requested_staff_id,
        customer_note=data.customer_note,
        arrival_at=arrival,
    )
    session.add(appointment)
    session.flush()
    _add_lines(session, org, appointment.id, lines)
    _history(session, ctx, appointment, "created", to_status=appointment.status, reason="walk-in")
    _audit(session, ctx, appointment, "appointment.walk_in_created")
    return appointment


def create_booking_request(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: BookingRequestCreate
) -> Appointment:
    """A customer asks for a slot. Always PENDING, never assigned, never auto-confirmed."""
    require(ctx, Perm.APPOINTMENT_REQUEST, org, data.branch_id)
    branch = _branch(session, org, data.branch_id)
    if data.starts_at <= _now():
        raise UnprocessableError("A booking request must be for a future time.")
    if not readiness_checks(session, org, branch.id).ready_for_public_booking:
        raise BranchNotReadyError()
    customer = ensure_customer(session, ctx, org)
    lines = _load_lines(session, org, data.services)
    if data.requested_staff_id is not None:
        _require_bookable(session, org, branch.id, data.requested_staff_id)
    check_hours(
        session,
        ctx,
        org,
        branch,
        data.starts_at,
        end_from_duration(data.starts_at, duration_of(lines)),
    )
    # Re-check at creation time (the displayed slot may have been taken meanwhile). None = cannot be verified
    # (manual review by the salon); False = verifiably not possible.
    if (
        verify_requested_slot(session, org, branch, lines, data.starts_at, data.requested_staff_id)
        is False
    ):
        raise SlotUnavailableError()
    ends_at = end_from_duration(data.starts_at, duration_of(lines))
    appointment = _new_appointment(
        org,
        ctx,
        branch_id=branch.id,
        customer_id=customer.id,
        source="customer",
        status="PENDING",
        starts_at=data.starts_at,
        ends_at=ends_at,
        staff_id=None,
        requested_staff_id=data.requested_staff_id,
        customer_note=data.customer_note,
    )
    appointment.expires_at = pending_expiry(_now(), data.starts_at)
    session.add(appointment)
    session.flush()
    _add_lines(session, org, appointment.id, lines)
    _history(session, ctx, appointment, "created", to_status="PENDING", reason="customer request")
    _audit(session, ctx, appointment, "appointment.requested", source="customer")
    _notify_confirmers(
        session,
        ctx,
        appointment,
        Kind.BOOKING_REQUESTED,
        "New booking request",
        f"Requested for {appointment.starts_at.isoformat()}",
    )
    return appointment


# --------------------------------------------------------------------------- status changes
def _is_own_customer(session: Session, ctx: AuthContext, appointment: Appointment) -> bool:
    customer = session.get(Customer, appointment.customer_id)
    return customer is not None and customer.user_profile_id == ctx.profile_id


def _is_own_staff(session: Session, ctx: AuthContext, appointment: Appointment) -> bool:
    if appointment.staff_id is None:
        return False
    staff = session.get(StaffMember, appointment.staff_id)
    return staff is not None and staff.user_profile_id == ctx.profile_id


def _move(
    session: Session,
    ctx: AuthContext,
    appointment: Appointment,
    target: str,
    *,
    event: str,
    reason: str | None,
) -> None:
    if target not in TRANSITIONS[appointment.status]:
        raise InvalidTransitionError(
            f"An appointment that is {appointment.status} cannot become {target}."
        )
    previous = appointment.status
    appointment.status = target
    now = _now()
    if target == "CONFIRMED":
        appointment.confirmed_by, appointment.confirmed_at = ctx.profile_id, now
    elif target == "IN_PROGRESS":
        appointment.started_at = now
    elif target == "COMPLETED":
        appointment.completed_at = now
        appointment.started_at = appointment.started_at or now
    elif target in ("CANCELLED", "REJECTED", "EXPIRED"):
        appointment.cancelled_reason = (
            reason  # one column holds why a request or booking was closed
        )
    session.flush()
    _history(
        session, ctx, appointment, event, from_status=previous, to_status=target, reason=reason
    )
    _audit(session, ctx, appointment, f"appointment.{event}", from_status=previous, reason=reason)


def confirm(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID, body: ConfirmBody
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_CONFIRM, org, appointment.branch_id)
    if appointment.status != "PENDING":
        raise InvalidTransitionError("Only a pending request can be confirmed.")
    if appointment.expires_at is not None and appointment.expires_at <= _now():
        raise InvalidTransitionError("This request has expired and its slot was released.")
    branch = _branch(session, org, appointment.branch_id)
    starts_at = body.starts_at or appointment.starts_at
    lines = AppointmentRepository(session).active_lines(org, appointment.id)
    minutes = total_minutes(
        [line.duration_minutes for line in lines], [line.buffer_minutes for line in lines]
    )
    ends_at = (
        _resolve_end(starts_at, body.ends_at, minutes)
        if (body.starts_at or body.ends_at)
        else appointment.ends_at
    )
    staff_id = body.staff_id or appointment.staff_id or appointment.requested_staff_id
    if body.staff_id is not None and body.staff_id != appointment.staff_id:
        require(ctx, Perm.APPOINTMENT_ASSIGN, org, appointment.branch_id)
    check_hours(
        session,
        ctx,
        org,
        branch,
        starts_at,
        ends_at,
        override_schedule=body.override_schedule,
        override_reason=body.override_reason,
    )
    if staff_id is None or ends_at is None:
        # Stage 4: a confirmed booking always names its stylist, start and end (the database then keeps stylists from
        # being double booked). An unknown duration must be settled by the salon first.
        raise UnprocessableError(
            "Choose a stylist and make sure the end time is known before confirming."
        )
    if staff_id is not None:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            staff_id,
            starts_at,
            ends_at,
            exclude=appointment.id,
            override_schedule=body.override_schedule,
        )
    previous_start = appointment.starts_at
    appointment.starts_at, appointment.ends_at = starts_at, ends_at
    appointment.needs_manual_scheduling = ends_at is None
    appointment.staff_id = staff_id
    _move(session, ctx, appointment, "CONFIRMED", event="confirmed", reason=None)
    if previous_start != starts_at:
        _history(
            session,
            ctx,
            appointment,
            "rescheduled",
            from_starts_at=previous_start,
            to_starts_at=starts_at,
        )
    _notify_participants(
        session,
        ctx,
        appointment,
        Kind.BOOKING_CONFIRMED,
        "Booking confirmed",
        f"Confirmed for {appointment.starts_at.isoformat()}",
    )
    return appointment


def reject(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID, reason: str
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_CONFIRM, org, appointment.branch_id)
    if appointment.status != "PENDING":
        raise InvalidTransitionError("Only a pending request can be rejected.")
    _move(session, ctx, appointment, "REJECTED", event="rejected", reason=reason)
    _notify_participants(
        session, ctx, appointment, Kind.BOOKING_REJECTED, "Booking request declined", reason
    )
    return appointment


def cancel(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    reason: str | None,
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    allowed = ctx.has_permission(Perm.APPOINTMENT_CANCEL, org, appointment.branch_id)
    if not allowed:
        # A customer may withdraw their own request while it is still pending; nothing else.
        own = (
            ctx.has_permission(Perm.APPOINTMENT_REQUEST, org, appointment.branch_id)
            and appointment.status == "PENDING"
            and _is_own_customer(session, ctx, appointment)
        )
        if not own:
            raise ForbiddenError()
    _move(session, ctx, appointment, "CANCELLED", event="status_changed", reason=reason)
    _notify_participants(
        session,
        ctx,
        appointment,
        Kind.APPOINTMENT_CANCELLED,
        "Appointment cancelled",
        reason or f"Was scheduled for {appointment.starts_at.isoformat()}",
    )
    if appointment.source == "customer" and _is_own_customer(session, ctx, appointment):
        _notify_confirmers(
            session,
            ctx,
            appointment,
            Kind.APPOINTMENT_CANCELLED,
            "Booking request withdrawn",
            f"Was for {appointment.starts_at.isoformat()}",
        )
    return appointment


def change_status(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID, body: StatusBody
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    branch_id = appointment.branch_id
    if body.status == "NO_SHOW":
        require(ctx, Perm.APPOINTMENT_UPDATE, org, branch_id)
    else:
        # Staff may progress only their own appointments; front-desk roles may progress any in their branch.
        require(ctx, Perm.APPOINTMENT_PROGRESS, org, branch_id)
        if not ctx.has_permission(Perm.APPOINTMENT_UPDATE, org, branch_id) and not _is_own_staff(
            session, ctx, appointment
        ):
            raise ForbiddenError()
    _move(session, ctx, appointment, body.status, event="status_changed", reason=body.reason)
    return appointment


# --------------------------------------------------------------------------- edits
def reschedule(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    body: RescheduleBody,
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_UPDATE, org, appointment.branch_id)
    if appointment.status not in EDITABLE:
        raise InvalidTransitionError("Only pending or confirmed appointments can be rescheduled.")
    branch = _branch(session, org, appointment.branch_id)
    staff_id = body.staff_id if body.staff_id is not None else appointment.staff_id
    if staff_id != appointment.staff_id:
        require(ctx, Perm.APPOINTMENT_ASSIGN, org, appointment.branch_id)
    lines = AppointmentRepository(session).active_lines(org, appointment.id)
    minutes = total_minutes(
        [line.duration_minutes for line in lines], [line.buffer_minutes for line in lines]
    )
    ends_at = _resolve_end(body.starts_at, body.ends_at, minutes)
    check_hours(
        session,
        ctx,
        org,
        branch,
        body.starts_at,
        ends_at,
        override_schedule=body.override_schedule,
        override_reason=body.override_reason,
    )
    if staff_id is not None:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            staff_id,
            body.starts_at,
            ends_at,
            exclude=appointment.id,
            override_schedule=body.override_schedule,
        )
    previous = appointment.starts_at
    appointment.starts_at, appointment.ends_at = body.starts_at, ends_at
    appointment.needs_manual_scheduling = ends_at is None
    appointment.staff_id = staff_id
    session.flush()
    _history(
        session,
        ctx,
        appointment,
        "rescheduled",
        from_status=appointment.status,
        to_status=appointment.status,
        reason=body.reason,
        from_starts_at=previous,
        to_starts_at=body.starts_at,
    )
    _audit(session, ctx, appointment, "appointment.rescheduled", reason=body.reason)
    _notify_participants(
        session,
        ctx,
        appointment,
        Kind.APPOINTMENT_RESCHEDULED,
        "Appointment rescheduled",
        f"Now {body.starts_at.isoformat()}",
    )
    return appointment


def assign(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID, body: AssignBody
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_ASSIGN, org, appointment.branch_id)
    if appointment.status not in EDITABLE:
        raise InvalidTransitionError("Only pending or confirmed appointments can be reassigned.")
    branch = _branch(session, org, appointment.branch_id)
    if body.staff_id is not None:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            body.staff_id,
            appointment.starts_at,
            appointment.ends_at,
            exclude=appointment.id,
            override_schedule=body.override_schedule,
        )
    appointment.staff_id = body.staff_id
    session.flush()
    _history(
        session,
        ctx,
        appointment,
        "assigned",
        reason=str(body.staff_id) if body.staff_id else "unassigned",
    )
    _audit(session, ctx, appointment, "appointment.assigned", staff_id=str(body.staff_id))
    return appointment


def edit(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    body: AppointmentUpdate,
) -> Appointment:
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_UPDATE, org, appointment.branch_id)
    if appointment.status not in EDITABLE:
        raise InvalidTransitionError("Only pending or confirmed appointments can be edited.")
    branch = _branch(session, org, appointment.branch_id)
    changes = body.model_dump(exclude_unset=True)
    if "requested_staff_id" in changes and body.requested_staff_id is not None:
        _require_bookable(session, org, branch.id, body.requested_staff_id)
    if body.services is not None:
        lines = _load_lines(session, org, body.services)
        ends_at = _resolve_end(appointment.starts_at, body.ends_at, duration_of(lines))
    elif body.ends_at is not None:
        ends_at = _resolve_end(appointment.starts_at, body.ends_at, None)
    else:
        ends_at = appointment.ends_at
    if appointment.staff_id is not None and ends_at != appointment.ends_at:
        check_stylist(
            session,
            ctx,
            org,
            branch,
            appointment.staff_id,
            appointment.starts_at,
            ends_at,
            exclude=appointment.id,
            override_schedule=False,
        )
    if body.services is not None:
        session.execute(
            update(AppointmentService)
            .where(
                AppointmentService.organization_id == org,
                AppointmentService.appointment_id == appointment.id,
            )
            .values(is_active=False)
        )
        _add_lines(session, org, appointment.id, lines)
    if "requested_staff_id" in changes:
        appointment.requested_staff_id = body.requested_staff_id
    if "customer_note" in changes:
        appointment.customer_note = body.customer_note
    appointment.ends_at = ends_at
    appointment.needs_manual_scheduling = ends_at is None
    session.flush()
    _history(session, ctx, appointment, "edited", reason=", ".join(sorted(changes)))
    _audit(session, ctx, appointment, "appointment.edited", fields=sorted(changes))
    return appointment


def add_note(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID, text_body: str
) -> list[AppointmentInternalNote]:
    appointment = get_visible(session, org, appointment_id)
    if not (
        ctx.has_permission(Perm.APPOINTMENT_UPDATE, org, appointment.branch_id)
        or ctx.has_permission(Perm.APPOINTMENT_CREATE, org, appointment.branch_id)
    ):
        raise ForbiddenError()
    _internal_note(session, ctx, appointment, text_body)
    _audit(session, ctx, appointment, "appointment.note_added")
    return AppointmentRepository(session).notes(org, appointment_id)


def request_change(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    body: ChangeRequestBody,
) -> Appointment:
    """A customer asks staff to reschedule or cancel. Nothing changes until an authorized person acts."""
    appointment = get_visible(session, org, appointment_id)
    require(ctx, Perm.APPOINTMENT_REQUEST, org, appointment.branch_id)
    if not _is_own_customer(session, ctx, appointment):
        raise NotFoundError()
    if appointment.status not in EDITABLE:
        raise InvalidTransitionError("Only pending or confirmed bookings can be changed.")
    detail = body.message
    if body.preferred_starts_at:
        detail += f" (preferred: {body.preferred_starts_at.isoformat()})"
    _history(session, ctx, appointment, "change_requested", reason=f"{body.kind}: {detail}")
    _audit(session, ctx, appointment, "appointment.change_requested", kind=body.kind)
    _notify_confirmers(
        session, ctx, appointment, Kind.CHANGE_REQUESTED, f"Customer asks to {body.kind}", detail
    )
    return appointment


# --------------------------------------------------------------------------- availability
def parse_service_params(raw: Sequence[str]) -> list[ServiceItem]:
    items: list[ServiceItem] = []
    for token in raw:
        try:
            service, _, variant = token.partition(":")
            items.append(
                ServiceItem(
                    service_id=uuid.UUID(service),
                    variant_id=uuid.UUID(variant) if variant else None,
                )
            )
        except ValueError as exc:
            raise UnprocessableError(
                "services must be <service id> or <service id>:<option id>."
            ) from exc
    return items


def availability(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    *,
    starts_at: datetime,
    ends_at: datetime | None,
    service_items: Sequence[ServiceItem],
    staff_id: uuid.UUID | None,
    exclude: uuid.UUID | None,
) -> AvailabilityRead:
    if not (
        ctx.has_permission(Perm.APPOINTMENT_CREATE, org, branch_id)
        or ctx.has_permission(Perm.APPOINTMENT_CONFIRM, org, branch_id)
        or ctx.has_permission(Perm.APPOINTMENT_ASSIGN, org, branch_id)
    ):
        raise ForbiddenError()
    branch = _branch(session, org, branch_id)
    lines = _load_lines(session, org, service_items) if service_items else []
    minutes = duration_of(lines) if lines else None
    end = _resolve_end(starts_at, ends_at, minutes)
    repo = AppointmentRepository(session)
    candidates = repo.bookable_staff(org, branch_id)
    if staff_id is not None:
        candidates = [c for c in candidates if c[0] == staff_id]
        if not candidates:
            raise UnprocessableError("That staff member is not assigned to this branch.")
    wanted = {s.id for s, _ in lines}
    timezone = load_timezone(branch.timezone)
    out: list[CandidateAvailability] = []
    for sid, name, _designation in candidates:
        facts = load_facts(session, org, sid, branch_id, starts_at, end, exclude)
        result = evaluate(facts, starts_at, end, timezone)
        out.append(
            CandidateAvailability(
                staff_id=sid,
                name=name,
                status=result.status,
                reasons=result.reasons,
                requires_manual_scheduling=result.requires_manual_scheduling,
                skill_match=(wanted <= repo.skills(org, sid)) if wanted else None,
            )
        )
    return AvailabilityRead(
        branch_id=branch_id,
        starts_at=starts_at,
        ends_at=end,
        duration_minutes=minutes,
        duration_known=minutes is not None,
        timezone=branch.timezone,
        candidates=out,
    )

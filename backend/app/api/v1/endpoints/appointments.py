"""Appointments, booking requests, walk-ins, availability and the customer directory."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
    require_org_member,
)
from app.core.context import AuthContext
from app.core.errors import ForbiddenError, UnprocessableError
from app.core.permissions import Perm
from app.models import Customer
from app.repositories.scheduling import AppointmentRepository, CustomerRepository
from app.schemas.common import Page
from app.schemas.scheduling import (
    AppointmentCreate,
    AppointmentRead,
    AppointmentStatus,
    AppointmentUpdate,
    AssignBody,
    AvailabilityRead,
    BookingRequestCreate,
    ChangeRequestBody,
    ConfirmBody,
    CustomerCreate,
    CustomerRead,
    CustomerUpdate,
    HistoryRead,
    NoteCreate,
    NoteRead,
    ReasonBody,
    RejectBody,
    RescheduleBody,
    StatusBody,
    StylistRead,
    WalkInCreate,
)
from app.services import appointment_service as svc
from app.services import customer_directory_service as customer_directory
from app.services.audit_service import record_audit_event
from app.services.db_helpers import run_or_conflict

router = APIRouter(prefix="/organizations/{organization_id}", tags=["appointments"])

Member = Annotated[AuthContext, Depends(require_org_member)]
Viewer = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.APPOINTMENT_READ, Perm.APPOINTMENT_PROGRESS, Perm.APPOINTMENT_REQUEST
        )
    ),
]
FrontDesk = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.APPOINTMENT_CREATE,
            Perm.APPOINTMENT_UPDATE,
            Perm.APPOINTMENT_CONFIRM,
            Perm.APPOINTMENT_REQUEST,
        )
    ),
]
CustomerReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.APPOINTMENT_READ))]
DbSession = Annotated[Session, Depends(get_session)]
MAX_RANGE = timedelta(days=62)


def _aware(value: datetime | None, name: str) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise UnprocessableError(
            f"{name} must include a timezone offset (for example 2026-11-20T09:00:00+05:30)."
        )
    return value


def _read_one(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID
) -> AppointmentRead:
    return svc.to_read(session, ctx, org, [svc.get_visible(session, org, appointment_id)])[0]


# --------------------------------------------------------------------------- customers
@router.get("/customers", response_model=Page[CustomerRead], summary="Search customers")
def list_customers(
    organization_id: uuid.UUID,
    ctx: CustomerReader,
    session: DbSession,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[CustomerRead]:
    rows, total = CustomerRepository(session).search(organization_id, q, limit, offset)
    return Page[CustomerRead](
        items=[CustomerRead.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/customers", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
def create_customer(
    organization_id: uuid.UUID, body: CustomerCreate, ctx: FrontDesk, session: DbSession
) -> CustomerRead:
    if not ctx.has_permission_anywhere_in(Perm.APPOINTMENT_CREATE, organization_id):
        raise ForbiddenError()
    customer = Customer(
        id=uuid.uuid4(),
        organization_id=organization_id,
        full_name=body.full_name,
        phone=body.phone,
        email=body.email,
        notes=body.notes,
        created_by=ctx.profile_id,
    )
    run_or_conflict(session, lambda: session.add(customer), "That customer could not be saved.")
    customer_directory.link_to_creator_branches(session, ctx, organization_id, customer.id)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.created",
        resource_type="customer",
        resource_id=customer.id,
        organization_id=organization_id,
    )
    return CustomerRead.model_validate(customer)


@router.patch("/customers/{customer_id}", response_model=CustomerRead)
def update_customer(
    organization_id: uuid.UUID,
    customer_id: uuid.UUID,
    body: CustomerUpdate,
    ctx: FrontDesk,
    session: DbSession,
) -> CustomerRead:
    if not ctx.has_permission_anywhere_in(Perm.APPOINTMENT_UPDATE, organization_id):
        raise ForbiddenError()
    customer = CustomerRepository(session).get(organization_id, customer_id)
    if customer is None:
        from app.core.errors import NotFoundError

        raise NotFoundError()
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(customer, key, value)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.updated",
        resource_type="customer",
        resource_id=customer.id,
        organization_id=organization_id,
        metadata={"fields": sorted(changes)},
    )
    return CustomerRead.model_validate(customer)


# --------------------------------------------------------------------------- reading appointments
@router.get(
    "/appointments",
    response_model=Page[AppointmentRead],
    summary="List appointments the caller may see (staff: their own; customers: their own)",
)
def list_appointments(
    organization_id: uuid.UUID,
    ctx: Viewer,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    staff_id: uuid.UUID | None = None,
    status_filter: Annotated[list[AppointmentStatus] | None, Query(alias="status")] = None,
    source: Annotated[list[str] | None, Query()] = None,
    starts_from: Annotated[datetime | None, Query(alias="from")] = None,
    starts_before: Annotated[datetime | None, Query(alias="to")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AppointmentRead]:
    starts_from, starts_before = _aware(starts_from, "from"), _aware(starts_before, "to")
    if starts_from and starts_before and starts_before - starts_from > MAX_RANGE:
        raise UnprocessableError("Choose a date range of 62 days or less.")
    rows, total = AppointmentRepository(session).list_page(
        organization_id,
        branch_id=branch_id,
        staff_id=staff_id,
        statuses=status_filter,
        starts_from=starts_from,
        starts_before=starts_before,
        query=q,
        sources=source,
        limit=limit,
        offset=offset,
    )
    return Page[AppointmentRead](
        items=svc.to_read(session, ctx, organization_id, rows) if rows else [],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/appointments/{appointment_id}", response_model=AppointmentRead)
def get_appointment(
    organization_id: uuid.UUID, appointment_id: uuid.UUID, ctx: Viewer, session: DbSession
) -> AppointmentRead:
    return _read_one(session, ctx, organization_id, appointment_id)


@router.get("/appointments/{appointment_id}/history", response_model=list[HistoryRead])
def appointment_history(
    organization_id: uuid.UUID, appointment_id: uuid.UUID, ctx: Viewer, session: DbSession
) -> list[HistoryRead]:
    appointment = svc.get_visible(session, organization_id, appointment_id)
    svc.require(ctx, Perm.APPOINTMENT_READ, organization_id, appointment.branch_id)
    return [
        HistoryRead.model_validate(h)
        for h in AppointmentRepository(session).history(organization_id, appointment_id)
    ]


@router.get("/appointments/{appointment_id}/notes", response_model=list[NoteRead])
def list_notes(
    organization_id: uuid.UUID, appointment_id: uuid.UUID, ctx: Viewer, session: DbSession
) -> list[NoteRead]:
    appointment = svc.get_visible(session, organization_id, appointment_id)
    svc.require(ctx, Perm.APPOINTMENT_READ, organization_id, appointment.branch_id)
    return [
        NoteRead.model_validate(n)
        for n in AppointmentRepository(session).notes(organization_id, appointment_id)
    ]


# --------------------------------------------------------------------------- writing appointments
@router.post("/appointments", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
def create_appointment(
    organization_id: uuid.UUID, body: AppointmentCreate, ctx: FrontDesk, session: DbSession
) -> AppointmentRead:
    appointment = svc.create_appointment(session, ctx, organization_id, body)
    return _read_one(session, ctx, organization_id, appointment.id)


@router.post("/walk-ins", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
def create_walk_in(
    organization_id: uuid.UUID, body: WalkInCreate, ctx: FrontDesk, session: DbSession
) -> AppointmentRead:
    appointment = svc.create_walk_in(session, ctx, organization_id, body)
    return _read_one(session, ctx, organization_id, appointment.id)


@router.post(
    "/booking-requests",
    response_model=AppointmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Customer asks for an appointment (stays PENDING until staff confirm)",
)
def create_booking_request(
    organization_id: uuid.UUID, body: BookingRequestCreate, ctx: Viewer, session: DbSession
) -> AppointmentRead:
    appointment = svc.create_booking_request(session, ctx, organization_id, body)
    return _read_one(session, ctx, organization_id, appointment.id)


@router.patch("/appointments/{appointment_id}", response_model=AppointmentRead)
def edit_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: AppointmentUpdate,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.edit(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/confirm", response_model=AppointmentRead)
def confirm_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: ConfirmBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.confirm(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/reject", response_model=AppointmentRead)
def reject_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: RejectBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.reject(session, ctx, organization_id, appointment_id, body.reason)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentRead)
def cancel_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: ReasonBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.cancel(session, ctx, organization_id, appointment_id, body.reason)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/status", response_model=AppointmentRead)
def change_status(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: StatusBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.change_status(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentRead)
def reschedule_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: RescheduleBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.reschedule(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post("/appointments/{appointment_id}/assign", response_model=AppointmentRead)
def assign_appointment(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: AssignBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.assign(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


@router.post(
    "/appointments/{appointment_id}/notes",
    response_model=list[NoteRead],
    status_code=status.HTTP_201_CREATED,
)
def add_note(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: NoteCreate,
    ctx: Viewer,
    session: DbSession,
) -> list[NoteRead]:
    return [
        NoteRead.model_validate(n)
        for n in svc.add_note(session, ctx, organization_id, appointment_id, body.body)
    ]


@router.post("/appointments/{appointment_id}/change-request", response_model=AppointmentRead)
def request_change(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: ChangeRequestBody,
    ctx: Viewer,
    session: DbSession,
) -> AppointmentRead:
    svc.request_change(session, ctx, organization_id, appointment_id, body)
    return _read_one(session, ctx, organization_id, appointment_id)


# --------------------------------------------------------------------------- availability and directory
@router.get(
    "/branches/{branch_id}/availability",
    response_model=AvailabilityRead,
    summary="Which stylists can take this slot? Missing schedule or duration is reported, never assumed.",
)
def check_availability(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: FrontDesk,
    session: DbSession,
    starts_at: datetime,
    ends_at: datetime | None = None,
    services: Annotated[
        list[str] | None, Query(description="service id or service id:option id")
    ] = None,
    staff_id: uuid.UUID | None = None,
    exclude_appointment_id: uuid.UUID | None = None,
) -> AvailabilityRead:
    starts = _aware(starts_at, "starts_at") or starts_at
    return svc.availability(
        session,
        ctx,
        organization_id,
        branch_id,
        starts_at=starts,
        ends_at=_aware(ends_at, "ends_at"),
        service_items=svc.parse_service_params(services or []),
        staff_id=staff_id,
        exclude=exclude_appointment_id,
    )


@router.get(
    "/branches/{branch_id}/stylists",
    response_model=list[StylistRead],
    summary="People who can be booked at a branch (id, display name, designation only)",
)
def list_stylists(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: FrontDesk, session: DbSession
) -> list[StylistRead]:
    from app.repositories.branches import BranchRepository

    if not BranchRepository(session).belongs_to_organization(organization_id, branch_id):
        from app.core.errors import NotFoundError

        raise NotFoundError()
    return [
        StylistRead(id=i, name=n, designation=d)
        for i, n, d in AppointmentRepository(session).bookable_staff(organization_id, branch_id)
    ]

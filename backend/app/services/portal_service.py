"""Customer portal operations: identity, profile, catalogue, availability, bookings, consent and privacy requests.

Every function acts for the SIGNED-IN customer only. Ownership comes from the account (`customers.user_profile_id`),
never from an id the client sends; row-level security repeats the rule in the database.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Appointment,
    Branch,
    BranchVariantOverride,
    ConsentVersion,
    Customer,
    CustomerConsent,
    CustomerLinkRequest,
    PrivacyRequest,
    PrivacyRequestEvent,
    Service,
    ServiceCategory,
    ServiceVariant,
)
from app.repositories.branches import BranchRepository
from app.repositories.scheduling import AppointmentRepository, NotificationRepository
from app.schemas.portal import (
    ConsentDecisionBody,
    MyData,
    PortalAppointment,
    PortalAvailability,
    PortalBookingCreate,
    PortalBranch,
    PortalCatalogue,
    PortalCategory,
    PortalChangeRequest,
    PortalConsent,
    PortalService,
    PortalStylist,
    PortalVariant,
    PrivacyEventRead,
    PrivacyRequestCreate,
    PrivacyRequestRead,
    ProfileRead,
    ProfileUpdate,
    Slot,
)
from app.schemas.scheduling import BookingRequestCreate, ChangeRequestBody, ServiceItem
from app.services import appointment_service as appts
from app.services.audit_service import record_audit_event
from app.services.customer_identity import (
    ensure_customer,
    link_state,
    linked_customer,
    open_link_request,
)
from app.services.db_helpers import run_or_conflict
from app.services.notification_service import Kind, notify
from app.services.portal_availability import candidate_slots, verify_requested_slot


def _require(ctx: AuthContext, org: uuid.UUID, permission: str = Perm.APPOINTMENT_REQUEST) -> None:
    if not ctx.has_permission_anywhere_in(permission, org):
        raise ForbiddenError()


# --------------------------------------------------------------------------- enrolment and identity
def enroll(session: Session, ctx: AuthContext, slug: str) -> uuid.UUID:
    """Join a salon's customer portal. Works only where an owner enabled self-registration; otherwise a generic 404."""
    org = session.execute(text("SELECT salonos_private.portal_enroll(:s)"), {"s": slug}).scalar()
    if org is None:
        raise NotFoundError("That salon is not accepting customer sign-ups.")
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.enrolled",
        resource_type="user_profile",
        resource_id=ctx.profile_id,
        organization_id=org,
    )
    return uuid.UUID(str(org))


def me_state(session: Session, ctx: AuthContext, org: uuid.UUID) -> tuple[str, Customer | None]:
    _require(ctx, org)
    state = link_state(session, ctx, org)
    if state == "unlinked":
        rejected = session.scalars(
            select(CustomerLinkRequest.id).where(
                CustomerLinkRequest.organization_id == org,
                CustomerLinkRequest.profile_id == ctx.profile_id,
                CustomerLinkRequest.status == "rejected",
            )
        ).first()
        if rejected is None and open_link_request(session, ctx, org):
            state = "link_pending"  # persisted: this call returns normally, unlike the booking/profile calls
    return state, linked_customer(session, ctx, org)


# --------------------------------------------------------------------------- profile
def get_profile(session: Session, ctx: AuthContext, org: uuid.UUID) -> ProfileRead:
    _require(ctx, org)
    customer = ensure_customer(session, ctx, org)
    return ProfileRead(
        full_name=customer.full_name,
        phone=customer.phone,
        contact_email=customer.email,
        account_email=ctx.email,
    )


def update_profile(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: ProfileUpdate
) -> ProfileRead:
    """Name and phone only. The e-mail is the account's own and is changed through the identity provider."""
    _require(ctx, org)
    customer = ensure_customer(session, ctx, org)
    before = {
        "name_changed": customer.full_name != data.full_name,
        "phone_changed": customer.phone != data.phone,
    }
    updated = session.execute(
        text("SELECT salonos_private.portal_update_profile(:o, :n, :p)"),
        {"o": org, "n": data.full_name, "p": data.phone},
    ).scalar()
    if updated is None:
        raise NotFoundError()
    session.refresh(customer)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.profile_updated",
        resource_type="customer",
        resource_id=customer.id,
        organization_id=org,
        metadata=before,  # which fields changed, never the values
    )
    return get_profile(session, ctx, org)


# --------------------------------------------------------------------------- catalogue
def browse_branches(session: Session, org: uuid.UUID) -> list[PortalBranch]:
    rows = session.scalars(
        select(Branch)
        .where(Branch.organization_id == org, Branch.status == "active")
        .order_by(Branch.name)
    )
    return [
        PortalBranch(id=b.id, name=b.name, city=b.city, address=b.address, timezone=b.timezone)
        for b in rows
    ]


def browse_stylists(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> list[PortalStylist]:
    if not BranchRepository(session).belongs_to_organization(org, branch_id):
        raise NotFoundError()
    return [
        PortalStylist(id=i, name=n)
        for i, n, _designation in AppointmentRepository(session).bookable_staff(org, branch_id)
    ]


def browse_catalogue(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID | None
) -> PortalCatalogue:
    """Active services and options only. Unknown prices/durations stay null; member prices are never exposed."""
    services = session.scalars(
        select(Service)
        .where(Service.organization_id == org, Service.status == "active")
        .order_by(Service.name)
    ).all()
    variants = session.scalars(
        select(ServiceVariant)
        .where(
            ServiceVariant.organization_id == org,
            ServiceVariant.status == "active",
            ServiceVariant.service_id.in_([s.id for s in services] or [uuid.uuid4()]),
        )
        .order_by(ServiceVariant.sort_order)
    ).all()
    overrides: dict[uuid.UUID, BranchVariantOverride] = {}
    if branch_id is not None:
        if not BranchRepository(session).belongs_to_organization(org, branch_id):
            raise NotFoundError()
        overrides = {
            o.variant_id: o
            for o in session.scalars(
                select(BranchVariantOverride).where(
                    BranchVariantOverride.organization_id == org,
                    BranchVariantOverride.branch_id == branch_id,
                    BranchVariantOverride.status == "active",
                )
            )
        }
    out: list[PortalService] = []
    for service in services:
        shown: list[PortalVariant] = []
        for variant in (v for v in variants if v.service_id == service.id):
            override = overrides.get(variant.id)
            if override is not None and not override.is_available:
                continue
            price = (
                override.regular_price
                if override is not None and override.regular_price is not None
                else variant.regular_price
            )
            shown.append(
                PortalVariant(
                    id=variant.id,
                    label=variant.label,
                    variant_type=variant.variant_type,
                    sort_order=variant.sort_order,
                    price=None if price is None else f"{price:.2f}",
                    price_is_starting=variant.is_starting_price,
                    duration_minutes=variant.duration_minutes,
                )
            )
        if any(v.service_id == service.id for v in variants) and not shown:
            continue  # every option is unavailable at this branch
        out.append(
            PortalService(
                id=service.id,
                name=service.name,
                description=service.description,
                category_id=service.category_id,
                audience=service.audience,
                duration_minutes=service.duration_minutes,
                variants=shown,
            )
        )
    categories = session.scalars(
        select(ServiceCategory)
        .where(ServiceCategory.organization_id == org, ServiceCategory.status == "active")
        .order_by(ServiceCategory.sort_order, ServiceCategory.name)
    )
    return PortalCatalogue(
        categories=[PortalCategory(id=c.id, name=c.name) for c in categories], services=out
    )


# --------------------------------------------------------------------------- availability and booking
def _branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    branch = session.scalars(
        select(Branch).where(
            Branch.organization_id == org, Branch.id == branch_id, Branch.status == "active"
        )
    ).first()
    if branch is None:
        raise NotFoundError()
    return branch


def availability(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    day: date,
    items: list[ServiceItem],
    staff_id: uuid.UUID | None,
) -> PortalAvailability:
    _require(ctx, org)
    branch = _branch(session, org, branch_id)
    lines = appts._load_lines(session, org, items)
    result = candidate_slots(session, org, branch, lines, day, staff_id)
    return PortalAvailability(
        branch_id=branch_id,
        date=day,
        timezone=branch.timezone,
        duration_minutes=result.minutes,
        slot_minutes=result.slot_minutes,
        slots=[
            Slot(starts_at=start, stylist_ids=ids) for start, ids in sorted(result.slots.items())
        ],
        stylists=[PortalStylist(id=i, name=n) for i, n in result.stylists],
        manual_review_required=bool(result.reasons),
        reasons=result.reasons,
    )


def _portal_view(
    session: Session, org: uuid.UUID, rows: list[Appointment]
) -> list[PortalAppointment]:
    if not rows:
        return []
    repo = AppointmentRepository(session)
    names = repo.staff_names(
        org, [i for a in rows for i in (a.staff_id, a.requested_staff_id) if i]
    )
    lines = repo.services_for(org, [a.id for a in rows])
    branches = {
        b.id: b
        for b in session.scalars(select(Branch).where(Branch.id.in_({a.branch_id for a in rows})))
    }
    now = datetime.now(UTC)
    out: list[PortalAppointment] = []
    for a in rows:
        open_ = a.status in ("PENDING", "CONFIRMED")
        out.append(
            PortalAppointment(
                id=a.id,
                branch_id=a.branch_id,
                branch_name=branches[a.branch_id].name if a.branch_id in branches else None,
                status=a.status,
                starts_at=a.starts_at,
                ends_at=a.ends_at,
                timezone=branches[a.branch_id].timezone if a.branch_id in branches else None,
                services=[
                    name + (f" ({label})" if label else "")
                    for _l, name, label in lines.get(a.id, [])
                ],
                stylist_name=names.get(a.staff_id) if a.staff_id else None,
                preferred_stylist_name=names.get(a.requested_staff_id)
                if a.requested_staff_id
                else None,
                customer_note=a.customer_note,
                needs_manual_review=a.needs_manual_scheduling,
                can_withdraw=a.status == "PENDING",
                can_request_change=open_ and a.starts_at > now,
            )
        )
    return out


def create_booking(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: PortalBookingCreate
) -> PortalAppointment:
    _require(ctx, org)
    appointment = appts.create_booking_request(
        session,
        ctx,
        org,
        BookingRequestCreate(
            branch_id=data.branch_id,
            services=data.services,
            starts_at=data.starts_at,
            requested_staff_id=data.requested_staff_id,
            customer_note=data.customer_note,
        ),
    )
    view = _portal_view(session, org, [appointment])[0]
    branch = _branch(session, org, data.branch_id)
    lines = appts._load_lines(session, org, data.services)
    view.availability_verified = (
        verify_requested_slot(session, org, branch, lines, data.starts_at, data.requested_staff_id)
        is True
    )
    return view


def list_appointments(
    session: Session, ctx: AuthContext, org: uuid.UUID, scope: str, limit: int, offset: int
) -> tuple[list[PortalAppointment], int]:
    """scope: upcoming (open and in the future), history (everything else). Ownership: the account's own record."""
    _require(ctx, org)
    customer = linked_customer(session, ctx, org)
    if customer is None:
        return [], 0
    now = datetime.now(UTC)
    rows, _ = AppointmentRepository(session).list_page(
        org,
        branch_id=None,
        staff_id=None,
        statuses=None,
        starts_from=None,
        starts_before=None,
        query=None,
        sources=None,
        limit=500,
        offset=0,
        newest_first=scope == "history",
    )
    mine = [a for a in rows if a.customer_id == customer.id]
    upcoming = [
        a for a in mine if a.status in ("PENDING", "CONFIRMED", "IN_PROGRESS") and a.starts_at > now
    ]
    selected = upcoming if scope == "upcoming" else [a for a in mine if a not in upcoming]
    if scope == "upcoming":
        selected.sort(key=lambda a: a.starts_at)
    return _portal_view(session, org, selected[offset : offset + limit]), len(selected)


def get_appointment(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID
) -> PortalAppointment:
    _require(ctx, org)
    customer = linked_customer(session, ctx, org)
    appointment = AppointmentRepository(session).get(org, appointment_id)
    if appointment is None or customer is None or appointment.customer_id != customer.id:
        raise NotFoundError()  # someone else's booking is indistinguishable from a missing one
    return _portal_view(session, org, [appointment])[0]


def withdraw(
    session: Session, ctx: AuthContext, org: uuid.UUID, appointment_id: uuid.UUID
) -> PortalAppointment:
    get_appointment(session, ctx, org, appointment_id)
    appts.cancel(session, ctx, org, appointment_id, "Withdrawn by the customer")
    return get_appointment(session, ctx, org, appointment_id)


def request_change(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    data: PortalChangeRequest,
) -> PortalAppointment:
    get_appointment(session, ctx, org, appointment_id)
    appts.request_change(
        session,
        ctx,
        org,
        appointment_id,
        ChangeRequestBody(
            kind=data.kind, message=data.message, preferred_starts_at=data.preferred_starts_at
        ),
    )
    return get_appointment(session, ctx, org, appointment_id)


# --------------------------------------------------------------------------- consent
def _latest_decisions(
    session: Session, org: uuid.UUID, customer_id: uuid.UUID
) -> dict[uuid.UUID, CustomerConsent]:
    latest: dict[uuid.UUID, CustomerConsent] = {}
    for row in session.scalars(
        select(CustomerConsent)
        .where(CustomerConsent.organization_id == org, CustomerConsent.customer_id == customer_id)
        .order_by(CustomerConsent.recorded_at, CustomerConsent.id)
    ):
        latest[row.version_id] = row
    return latest


def list_consents(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[PortalConsent]:
    """Published consent texts (written by the owner) and what this customer decided. None exist until published."""
    _require(ctx, org, Perm.PRIVACY_REQUEST)
    customer = linked_customer(session, ctx, org)
    decisions = _latest_decisions(session, org, customer.id) if customer else {}
    versions = session.scalars(
        select(ConsentVersion)
        .where(ConsentVersion.organization_id == org, ConsentVersion.status == "published")
        .order_by(ConsentVersion.purpose, ConsentVersion.version)
    )
    out: list[PortalConsent] = []
    for v in versions:
        d = decisions.get(v.id)
        out.append(
            PortalConsent(
                version_id=v.id,
                purpose=v.purpose,
                version=v.version,
                title=v.title,
                body=v.body,
                my_decision=d.decision if d else None,
                decided_at=d.recorded_at if d else None,
            )
        )
    return out


def record_consent(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: ConsentDecisionBody
) -> list[PortalConsent]:
    _require(ctx, org, Perm.PRIVACY_REQUEST)
    customer = ensure_customer(session, ctx, org)
    version = session.scalars(
        select(ConsentVersion).where(
            ConsentVersion.organization_id == org,
            ConsentVersion.id == data.version_id,
            ConsentVersion.status == "published",
        )
    ).first()
    if version is None:
        raise UnprocessableError("That consent text is not published.")
    session.execute(
        insert(CustomerConsent).values(
            id=uuid.uuid4(),
            organization_id=org,
            customer_id=customer.id,
            version_id=version.id,
            decision=data.decision,
            source="portal",
            recorded_by=ctx.profile_id,
        )
    )
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"consent.{data.decision}",
        resource_type="consent_version",
        resource_id=version.id,
        organization_id=org,
        metadata={"purpose": version.purpose, "version": version.version},
    )
    return list_consents(session, ctx, org)


# --------------------------------------------------------------------------- privacy requests
def _events(
    session: Session, org: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[PrivacyEventRead]]:
    grouped: dict[uuid.UUID, list[PrivacyEventRead]] = {}
    if not ids:
        return grouped
    for e in session.scalars(
        select(PrivacyRequestEvent)
        .where(PrivacyRequestEvent.organization_id == org, PrivacyRequestEvent.request_id.in_(ids))
        .order_by(PrivacyRequestEvent.created_at, PrivacyRequestEvent.id)
    ):
        grouped.setdefault(e.request_id, []).append(PrivacyEventRead.model_validate(e))
    return grouped


def to_privacy_read(
    session: Session,
    org: uuid.UUID,
    rows: list[PrivacyRequest],
    names: dict[uuid.UUID, str] | None = None,
) -> list[PrivacyRequestRead]:
    events = _events(session, org, [r.id for r in rows])
    return [
        PrivacyRequestRead(
            id=r.id,
            kind=r.kind,
            status=r.status,
            customer_note=r.customer_note,
            decision_note=r.decision_note,
            created_at=r.created_at,
            customer_name=(names or {}).get(r.customer_id),
            events=events.get(r.id, []),
        )
        for r in rows
    ]


def add_privacy_event(
    session: Session,
    org: uuid.UUID,
    request_id: uuid.UUID,
    actor: uuid.UUID,
    from_status: str | None,
    to_status: str,
    note: str | None,
) -> None:
    session.execute(
        insert(PrivacyRequestEvent).values(
            id=uuid.uuid4(),
            organization_id=org,
            request_id=request_id,
            from_status=from_status,
            to_status=to_status,
            note=note,
            actor=actor,
        )
    )


def list_privacy_requests(
    session: Session, ctx: AuthContext, org: uuid.UUID
) -> list[PrivacyRequestRead]:
    _require(ctx, org, Perm.PRIVACY_REQUEST)
    customer = linked_customer(session, ctx, org)
    if customer is None:
        return []
    rows = session.scalars(
        select(PrivacyRequest)
        .where(PrivacyRequest.organization_id == org, PrivacyRequest.customer_id == customer.id)
        .order_by(PrivacyRequest.created_at.desc())
    ).all()
    return to_privacy_read(session, org, list(rows))


def create_privacy_request(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: PrivacyRequestCreate
) -> PrivacyRequestRead:
    """Only records the request. Nothing is deleted or exported automatically; a person reviews it (no policy exists yet)."""
    _require(ctx, org, Perm.PRIVACY_REQUEST)
    customer = ensure_customer(session, ctx, org)
    request = PrivacyRequest(
        id=uuid.uuid4(),
        organization_id=org,
        customer_id=customer.id,
        kind=data.kind,
        status="submitted",
        customer_note=data.note,
    )
    run_or_conflict(
        session, lambda: session.add(request), "You already have an open request of this kind."
    )
    add_privacy_event(session, org, request.id, ctx.profile_id, None, "submitted", data.note)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"privacy.{data.kind}_requested",
        resource_type="privacy_request",
        resource_id=request.id,
        organization_id=org,
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=NotificationRepository(session).recipients(org, None, Perm.PRIVACY_MANAGE),
        kind=Kind.PRIVACY_REQUEST,
        title="A customer submitted a privacy request",
        resource_type="privacy_request",
        resource_id=request.id,
    )
    return to_privacy_read(session, org, [request])[0]


def cancel_privacy_request(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID
) -> PrivacyRequestRead:
    _require(ctx, org, Perm.PRIVACY_REQUEST)
    customer = linked_customer(session, ctx, org)
    request = session.scalars(
        select(PrivacyRequest).where(
            PrivacyRequest.organization_id == org, PrivacyRequest.id == request_id
        )
    ).first()
    if request is None or customer is None or request.customer_id != customer.id:
        raise NotFoundError()
    if request.status != "submitted":
        raise ConflictError("Only a request that has not been picked up yet can be withdrawn.")
    request.status = "cancelled"
    session.flush()
    add_privacy_event(session, org, request.id, ctx.profile_id, "submitted", "cancelled", None)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="privacy.request_cancelled",
        resource_type="privacy_request",
        resource_id=request.id,
        organization_id=org,
    )
    return to_privacy_read(session, org, [request])[0]


def my_data(session: Session, ctx: AuthContext, org: uuid.UUID) -> MyData:
    """Everything the portal holds about the signed-in customer (their own right of access, in their own session)."""
    _require(ctx, org)
    profile = get_profile(session, ctx, org)
    appointments, _ = list_appointments(session, ctx, org, "history", 500, 0)
    upcoming, _ = list_appointments(session, ctx, org, "upcoming", 500, 0)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="privacy.data_viewed",
        resource_type="customer",
        organization_id=org,
    )
    return MyData(
        generated_at=datetime.now(UTC),
        profile=profile,
        appointments=upcoming + appointments,
        consents=list_consents(session, ctx, org),
        privacy_requests=list_privacy_requests(session, ctx, org),
    )


__all__ = ["appts"]

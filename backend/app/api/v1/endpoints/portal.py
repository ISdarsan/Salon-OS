"""Customer portal API (Phase 5): customers act only on their own records; staff administer settings, links, consent and privacy."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_auth_context,
    get_session,
    require_any_org_permission_of,
    require_org_member,
)
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.common import Page
from app.schemas.portal import (
    ConsentDecisionBody,
    ConsentVersionCreate,
    ConsentVersionRead,
    EnrollBody,
    EnrollResult,
    LinkDecision,
    LinkRequestRead,
    MyData,
    PortalAppointment,
    PortalAvailability,
    PortalBookingCreate,
    PortalBranch,
    PortalCatalogue,
    PortalChangeRequest,
    PortalConsent,
    PortalMe,
    PortalSettingsRead,
    PortalSettingsWrite,
    PortalStylist,
    PrivacyDecision,
    PrivacyRequestCreate,
    PrivacyRequestRead,
    ProfileRead,
    ProfileUpdate,
)
from app.schemas.scheduling import ServiceItem
from app.services import portal_admin_service as admin
from app.services import portal_service as svc
from app.services.appointment_service import parse_service_params

enroll_router = APIRouter(prefix="/portal", tags=["customer portal"])
router = APIRouter(prefix="/organizations/{organization_id}", tags=["customer portal"])

Ctx = Annotated[AuthContext, Depends(get_auth_context)]
Customer = Annotated[AuthContext, Depends(require_any_org_permission_of(Perm.APPOINTMENT_REQUEST))]
PrivacyUser = Annotated[AuthContext, Depends(require_any_org_permission_of(Perm.PRIVACY_REQUEST))]
Member = Annotated[AuthContext, Depends(require_org_member)]
Db = Annotated[Session, Depends(get_session)]


# --------------------------------------------------------------------------- joining
@enroll_router.post(
    "/enroll",
    response_model=EnrollResult,
    summary="Join a salon's customer portal (only where enabled)",
)
def enroll(body: EnrollBody, ctx: Ctx, session: Db) -> EnrollResult:
    return EnrollResult(organization_id=svc.enroll(session, ctx, body.organization_slug))


# --------------------------------------------------------------------------- customer: identity and profile
@router.get("/portal/me", response_model=PortalMe)
def portal_me(organization_id: uuid.UUID, ctx: Customer, session: Db) -> PortalMe:
    state, customer = svc.me_state(session, ctx, organization_id)
    return PortalMe(
        state=state, customer_name=customer.full_name if customer else None, account_email=ctx.email
    )


@router.get("/portal/profile", response_model=ProfileRead)
def get_profile(organization_id: uuid.UUID, ctx: Customer, session: Db) -> ProfileRead:
    return svc.get_profile(session, ctx, organization_id)


@router.patch("/portal/profile", response_model=ProfileRead)
def update_profile(
    organization_id: uuid.UUID, body: ProfileUpdate, ctx: Customer, session: Db
) -> ProfileRead:
    return svc.update_profile(session, ctx, organization_id, body)


# --------------------------------------------------------------------------- customer: browsing
@router.get("/portal/branches", response_model=list[PortalBranch])
def branches(organization_id: uuid.UUID, ctx: Customer, session: Db) -> list[PortalBranch]:
    return svc.browse_branches(session, organization_id)


@router.get("/portal/branches/{branch_id}/stylists", response_model=list[PortalStylist])
def stylists(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: Customer, session: Db
) -> list[PortalStylist]:
    return svc.browse_stylists(session, organization_id, branch_id)


@router.get("/portal/catalogue", response_model=PortalCatalogue)
def catalogue(
    organization_id: uuid.UUID, ctx: Customer, session: Db, branch_id: uuid.UUID | None = None
) -> PortalCatalogue:
    return svc.browse_catalogue(session, organization_id, branch_id)


@router.get("/portal/availability", response_model=PortalAvailability)
def availability(
    organization_id: uuid.UUID,
    ctx: Customer,
    session: Db,
    branch_id: uuid.UUID,
    day: Annotated[date, Query(alias="date")],
    services: Annotated[
        list[str], Query(min_length=1, description="service id or service id:option id")
    ],
    staff_id: uuid.UUID | None = None,
) -> PortalAvailability:
    items: list[ServiceItem] = parse_service_params(services)
    return svc.availability(session, ctx, organization_id, branch_id, day, items, staff_id)


# --------------------------------------------------------------------------- customer: bookings
@router.post(
    "/portal/bookings", response_model=PortalAppointment, status_code=status.HTTP_201_CREATED
)
def create_booking(
    organization_id: uuid.UUID, body: PortalBookingCreate, ctx: Customer, session: Db
) -> PortalAppointment:
    return svc.create_booking(session, ctx, organization_id, body)


@router.get("/portal/appointments", response_model=Page[PortalAppointment])
def list_appointments(
    organization_id: uuid.UUID,
    ctx: Customer,
    session: Db,
    scope: Annotated[str, Query(pattern="^(upcoming|history)$")] = "upcoming",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[PortalAppointment]:
    items, total = svc.list_appointments(session, ctx, organization_id, scope, limit, offset)
    return Page[PortalAppointment](items=items, total=total, limit=limit, offset=offset)


@router.get("/portal/appointments/{appointment_id}", response_model=PortalAppointment)
def get_appointment(
    organization_id: uuid.UUID, appointment_id: uuid.UUID, ctx: Customer, session: Db
) -> PortalAppointment:
    return svc.get_appointment(session, ctx, organization_id, appointment_id)


@router.post("/portal/appointments/{appointment_id}/withdraw", response_model=PortalAppointment)
def withdraw(
    organization_id: uuid.UUID, appointment_id: uuid.UUID, ctx: Customer, session: Db
) -> PortalAppointment:
    return svc.withdraw(session, ctx, organization_id, appointment_id)


@router.post(
    "/portal/appointments/{appointment_id}/change-requests", response_model=PortalAppointment
)
def change_request(
    organization_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: PortalChangeRequest,
    ctx: Customer,
    session: Db,
) -> PortalAppointment:
    return svc.request_change(session, ctx, organization_id, appointment_id, body)


# --------------------------------------------------------------------------- customer: consent and privacy
@router.get("/portal/consents", response_model=list[PortalConsent])
def consents(organization_id: uuid.UUID, ctx: PrivacyUser, session: Db) -> list[PortalConsent]:
    return svc.list_consents(session, ctx, organization_id)


@router.post(
    "/portal/consents", response_model=list[PortalConsent], status_code=status.HTTP_201_CREATED
)
def record_consent(
    organization_id: uuid.UUID, body: ConsentDecisionBody, ctx: PrivacyUser, session: Db
) -> list[PortalConsent]:
    return svc.record_consent(session, ctx, organization_id, body)


@router.get("/portal/privacy-requests", response_model=list[PrivacyRequestRead])
def my_privacy_requests(
    organization_id: uuid.UUID, ctx: PrivacyUser, session: Db
) -> list[PrivacyRequestRead]:
    return svc.list_privacy_requests(session, ctx, organization_id)


@router.post(
    "/portal/privacy-requests",
    response_model=PrivacyRequestRead,
    status_code=status.HTTP_201_CREATED,
)
def create_privacy_request(
    organization_id: uuid.UUID, body: PrivacyRequestCreate, ctx: PrivacyUser, session: Db
) -> PrivacyRequestRead:
    return svc.create_privacy_request(session, ctx, organization_id, body)


@router.post("/portal/privacy-requests/{request_id}/cancel", response_model=PrivacyRequestRead)
def cancel_privacy_request(
    organization_id: uuid.UUID, request_id: uuid.UUID, ctx: PrivacyUser, session: Db
) -> PrivacyRequestRead:
    return svc.cancel_privacy_request(session, ctx, organization_id, request_id)


@router.get(
    "/portal/my-data", response_model=MyData, summary="Everything held about the signed-in customer"
)
def my_data(organization_id: uuid.UUID, ctx: PrivacyUser, session: Db) -> MyData:
    return svc.my_data(session, ctx, organization_id)


# --------------------------------------------------------------------------- staff: administration
@router.get("/portal-admin/settings", response_model=PortalSettingsRead)
def get_settings(organization_id: uuid.UUID, ctx: Member, session: Db) -> PortalSettingsRead:
    return admin.get_settings(session, ctx, organization_id)


@router.put("/portal-admin/settings", response_model=PortalSettingsRead)
def put_settings(
    organization_id: uuid.UUID, body: PortalSettingsWrite, ctx: Member, session: Db
) -> PortalSettingsRead:
    return admin.put_settings(session, ctx, organization_id, body)


@router.get("/portal-admin/link-requests", response_model=list[LinkRequestRead])
def link_requests(
    organization_id: uuid.UUID,
    ctx: Member,
    session: Db,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(pending|approved|rejected)$")
    ] = None,
) -> list[LinkRequestRead]:
    return admin.list_link_requests(session, ctx, organization_id, status_filter)


@router.post(
    "/portal-admin/link-requests/{request_id}/decision", status_code=status.HTTP_204_NO_CONTENT
)
def decide_link(
    organization_id: uuid.UUID, request_id: uuid.UUID, body: LinkDecision, ctx: Member, session: Db
) -> None:
    admin.decide_link(session, ctx, organization_id, request_id, body)


@router.get("/portal-admin/consent-versions", response_model=list[ConsentVersionRead])
def list_versions(organization_id: uuid.UUID, ctx: Member, session: Db) -> list[ConsentVersionRead]:
    return [
        ConsentVersionRead.model_validate(v)
        for v in admin.list_versions(session, ctx, organization_id)
    ]


@router.post(
    "/portal-admin/consent-versions",
    response_model=ConsentVersionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_version(
    organization_id: uuid.UUID, body: ConsentVersionCreate, ctx: Member, session: Db
) -> ConsentVersionRead:
    return ConsentVersionRead.model_validate(
        admin.create_version(session, ctx, organization_id, body)
    )


@router.post(
    "/portal-admin/consent-versions/{version_id}/publish", response_model=ConsentVersionRead
)
def publish_version(
    organization_id: uuid.UUID, version_id: uuid.UUID, ctx: Member, session: Db
) -> ConsentVersionRead:
    return ConsentVersionRead.model_validate(
        admin.change_version_status(session, ctx, organization_id, version_id, "published")
    )


@router.post(
    "/portal-admin/consent-versions/{version_id}/retire", response_model=ConsentVersionRead
)
def retire_version(
    organization_id: uuid.UUID, version_id: uuid.UUID, ctx: Member, session: Db
) -> ConsentVersionRead:
    return ConsentVersionRead.model_validate(
        admin.change_version_status(session, ctx, organization_id, version_id, "retired")
    )


@router.get("/portal-admin/privacy-requests", response_model=list[PrivacyRequestRead])
def admin_privacy_requests(
    organization_id: uuid.UUID,
    ctx: Member,
    session: Db,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> list[PrivacyRequestRead]:
    return admin.list_privacy(session, ctx, organization_id, status_filter)


@router.post(
    "/portal-admin/privacy-requests/{request_id}/decision", response_model=PrivacyRequestRead
)
def decide_privacy(
    organization_id: uuid.UUID,
    request_id: uuid.UUID,
    body: PrivacyDecision,
    ctx: Member,
    session: Db,
) -> PrivacyRequestRead:
    return admin.decide_privacy(session, ctx, organization_id, request_id, body)

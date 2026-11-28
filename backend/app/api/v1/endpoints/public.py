"""Anonymous public booking API (Stage 4). No sign-in, no tenant id in the path: the salon is named by its public slug.

Every handler runs as the narrow `salonos_public` database role (no table access) and only ever returns what a booking page
needs. Unknown salons, branches, links and phone numbers all answer the same way. Disabled unless PUBLIC_BOOKING_ENABLED."""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError
from app.core.ratelimit import client_address
from app.db.session import Database, get_database
from app.schemas.public import (
    OtpIssued,
    OtpRequest,
    OtpVerified,
    OtpVerify,
    PublicAck,
    PublicBookingCreate,
    PublicBookingCreated,
    PublicBookingView,
    PublicBranch,
    PublicChangeRequest,
    PublicReviewDone,
    PublicReviewSubmit,
    PublicReviewView,
    PublicService,
    PublicSlots,
    PublicStylist,
)
from app.services import public_booking as svc
from app.services import review_link_service as review_svc
from app.services.appointment_service import parse_service_params
from app.services.notification_provider import get_provider


def require_enabled(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.public_booking_enabled:
        raise NotFoundError()


router = APIRouter(
    prefix="/public/{slug}", tags=["public booking"], dependencies=[Depends(require_enabled)]
)
links = APIRouter(
    prefix="/booking-links", tags=["public booking"], dependencies=[Depends(require_enabled)]
)

review_links = APIRouter(
    prefix="/review-links", tags=["public reviews"], dependencies=[Depends(require_enabled)]
)

Db = Annotated[Database, Depends(get_database)]
Cfg = Annotated[Settings, Depends(get_settings)]


def _address(request: Request, settings: Settings) -> str:
    return client_address(request, settings.rate_limit_trusted_proxy_hops)


def _now() -> datetime:
    return datetime.now(UTC)


@router.get(
    "/branches", response_model=list[PublicBranch], summary="Branches open for online booking"
)
def branches(slug: str, database: Db) -> list[PublicBranch]:
    with database.public_transaction() as session:
        return svc.list_branches(session, svc.resolve_org(session, slug))


@router.get(
    "/branches/{branch_id}/services",
    response_model=list[PublicService],
    summary="Bookable services (every one has a duration)",
)
def services(slug: str, branch_id: uuid.UUID, database: Db) -> list[PublicService]:
    with database.public_transaction() as session:
        return svc.list_services(session, svc.resolve_org(session, slug), branch_id)


@router.get(
    "/branches/{branch_id}/stylists",
    response_model=list[PublicStylist],
    summary="Stylists (display name only)",
)
def stylists(slug: str, branch_id: uuid.UUID, database: Db) -> list[PublicStylist]:
    with database.public_transaction() as session:
        return svc.list_stylists(session, svc.resolve_org(session, slug), branch_id)


@router.get(
    "/branches/{branch_id}/slots",
    response_model=PublicSlots,
    summary="Free start times on one day (every 15 minutes, 1 hour notice, up to 30 days)",
)
def slots(
    slug: str,
    branch_id: uuid.UUID,
    database: Db,
    on: Annotated[date, Query(alias="date")],
    service: Annotated[list[str], Query(min_length=1, max_length=5)],
    stylist_id: uuid.UUID | None = None,
) -> PublicSlots:
    items = parse_service_params(service)
    with database.public_transaction() as session:
        org = svc.resolve_org(session, slug)
        return svc.available_slots(session, org, branch_id, on, items, stylist_id, _now())


@router.post(
    "/otp/request",
    response_model=OtpIssued,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Send a verification code",
)
def request_code(
    slug: str, body: OtpRequest, request: Request, database: Db, settings: Cfg
) -> OtpIssued:
    with database.public_transaction() as session:
        svc.resolve_org(session, slug)
        issued, phone, code = svc.issue_code(
            session, settings, body.phone, _address(request, settings)
        )
    # After the commit; the answer is the same whether or not the number is known to the salon.
    get_provider(settings).send_code(phone, code)
    return issued


@router.post("/otp/verify", response_model=OtpVerified, summary="Check a verification code")
def verify_code(
    slug: str, body: OtpVerify, request: Request, database: Db, settings: Cfg
) -> OtpVerified:
    with database.public_transaction() as session:
        svc.resolve_org(session, slug)
        result = svc.check_code(
            session,
            settings,
            body.phone,
            body.verification_id,
            body.code,
            _address(request, settings),
        )
    svc.raise_for_check(result)  # after the commit, so a counted wrong attempt stays counted
    return OtpVerified(verification_id=body.verification_id)


@router.post(
    "/bookings",
    response_model=PublicBookingCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Request a booking (PENDING; it holds the slot until the salon answers or it expires)",
)
def create_booking(
    slug: str, body: PublicBookingCreate, database: Db, settings: Cfg
) -> PublicBookingCreated:
    with database.public_transaction() as session:
        org = svc.resolve_org(session, slug)
        return svc.create_request(session, settings, body, org, _now())


@links.get("/{token}", response_model=PublicBookingView, summary="View a booking from its link")
def view_link(token: str, database: Db, settings: Cfg) -> PublicBookingView:
    with database.public_transaction() as session:
        return svc.view_booking(session, settings, token, _now())


@links.post("/{token}/cancel", response_model=PublicAck, summary="Cancel a booking from its link")
def cancel_link(token: str, database: Db, settings: Cfg) -> PublicAck:
    with database.public_transaction() as session:
        svc.cancel_booking(session, settings, token, _now())
    return PublicAck()


@links.post(
    "/{token}/change-request",
    response_model=PublicAck,
    summary="Ask the salon to reschedule (nothing changes until staff answer)",
)
def change_link(token: str, body: PublicChangeRequest, database: Db, settings: Cfg) -> PublicAck:
    with database.public_transaction() as session:
        svc.request_change(session, settings, token, body.message, body.preferred_starts_at, _now())
    return PublicAck()


@review_links.get(
    "/{token}", response_model=PublicReviewView, summary="Open a review link (no account needed)"
)
def view_review_link(token: str, database: Db, settings: Cfg) -> PublicReviewView:
    with database.public_transaction() as session:
        return review_svc.public_view(session, settings, token, _now())


@review_links.post(
    "/{token}",
    response_model=PublicReviewDone,
    summary="Leave a review through a single-use link; a rating of 3 or below also opens one complaint",
)
def submit_review_link(
    token: str, body: PublicReviewSubmit, database: Db, settings: Cfg
) -> PublicReviewDone:
    with database.public_transaction() as session:
        return review_svc.public_submit(
            session, settings, token, body.rating, body.feedback, _now()
        )

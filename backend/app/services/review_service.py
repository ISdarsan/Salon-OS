"""Phase 9: customer reviews and ratings.

A review is private feedback inside SalonOS: it is never published outside the system by this module, and the external
public-review link is offered to every customer alike (`review_link`), never conditioned on a rating. Customers create,
edit once within 24 hours and withdraw their own reviews; only a moderator changes the moderation status; management
responses are separate append-only rows, so the customer's original words are always preserved.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Appointment,
    AppointmentService,
    Complaint,
    FeedbackBranchSettings,
    FeedbackSettings,
    Review,
    ReviewModerationHistory,
    ReviewResponse,
)
from app.repositories.scheduling import NotificationRepository
from app.schemas.common import Page
from app.schemas.feedback import (
    ComplaintDetail,
    ComplaintLog,
    EligibleAppointment,
    PortalReview,
    ResponseView,
    ReviewComplaintOpen,
    ReviewCreate,
    ReviewEdit,
    ReviewHistoryRead,
    ReviewLink,
    ReviewModerate,
    ReviewRead,
    ReviewResponseCreate,
    ReviewResponseRead,
)
from app.services import complaint_service
from app.services import feedback_common as common
from app.services.customer_identity import linked_customer
from app.services.feedback_common import audit, flush, set_reason
from app.services.notification_service import Kind, notify

EDIT_WINDOW = timedelta(hours=24)  # mirrors the database rule
LOW_RATING = (
    3  # a rating up to this value is flagged to management (never used to gate the public link)
)


def _require(ctx: AuthContext, org: uuid.UUID, *permissions: str) -> None:
    if not any(ctx.has_permission_anywhere_in(p, org) for p in permissions):
        raise ForbiddenError()


def _open_complaint_for(session: Session, review_id: uuid.UUID) -> None:
    """F14: a rating of 3 or below opens one complaint by itself (the database allows one per review)."""
    session.execute(text("SELECT salonos_private.auto_complaint_for_review(:r)"), {"r": review_id})


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


# ==================================================================================================== link
def review_link(session: Session, org: uuid.UUID, branch_id: uuid.UUID | None) -> ReviewLink:
    """The external public-review destination: the branch's link if set, else the organization's. Same for everyone."""
    url = None
    if branch_id is not None:
        url = session.scalar(
            select(FeedbackBranchSettings.public_review_url).where(
                FeedbackBranchSettings.organization_id == org,
                FeedbackBranchSettings.branch_id == branch_id,
            )
        )
    if not url:
        url = session.scalar(
            select(FeedbackSettings.public_review_url).where(
                FeedbackSettings.organization_id == org
            )
        )
    return ReviewLink(url=url or None, branch_id=branch_id)


# ================================================================================================ customer
def _customer_id(session: Session, ctx: AuthContext, org: uuid.UUID) -> uuid.UUID | None:
    customer = linked_customer(session, ctx, org)
    return customer.id if customer else None


def _portal_views(session: Session, org: uuid.UUID, rows: list[Review]) -> list[PortalReview]:
    if not rows:
        return []
    branches = common.branch_names(session, org, [r.branch_id for r in rows])
    services = common.service_names(session, org, [r.service_id for r in rows])
    staff = common.staff_names(session, org, [r.staff_id for r in rows])
    responses: dict[uuid.UUID, list[ResponseView]] = {}
    for resp in session.scalars(
        select(ReviewResponse)
        .where(
            ReviewResponse.organization_id == org,
            ReviewResponse.review_id.in_([r.id for r in rows]),
        )
        .order_by(ReviewResponse.created_at, ReviewResponse.id)
    ):
        responses.setdefault(resp.review_id, []).append(
            ResponseView(body=resp.body, created_at=resp.created_at)
        )
    now = datetime.now(UTC)
    views = []
    for r in rows:
        until = r.created_at + EDIT_WINDOW
        can_edit = (
            r.edit_count == 0 and r.withdrawn_at is None and r.status != "REJECTED" and now <= until
        )
        views.append(
            PortalReview(
                id=r.id,
                appointment_id=r.appointment_id,
                branch_name=branches.get(r.branch_id, ""),
                service_name=services.get(r.service_id) if r.service_id else None,
                staff_name=staff.get(r.staff_id) if r.staff_id else None,
                rating=r.rating,
                feedback=r.feedback,
                original_rating=r.original_rating,
                original_feedback=r.original_feedback,
                created_at=r.created_at,
                edited_at=r.edited_at,
                withdrawn=r.withdrawn_at is not None,
                can_edit=can_edit,
                edit_until=until if can_edit else None,
                responses=responses.get(r.id, []),
            )
        )
    return views


def eligible_appointments(
    session: Session, ctx: AuthContext, org: uuid.UUID
) -> list[EligibleAppointment]:
    """Completed appointments of the customer that have no review yet."""
    _require(ctx, org, Perm.REVIEW_SUBMIT)
    customer_id = _customer_id(session, ctx, org)
    if customer_id is None:
        return []
    reviewed = select(Review.appointment_id).where(
        Review.organization_id == org, Review.customer_id == customer_id
    )
    rows = session.scalars(
        select(Appointment)
        .where(
            Appointment.organization_id == org,
            Appointment.customer_id == customer_id,
            Appointment.status == "COMPLETED",
            Appointment.id.not_in(reviewed),
        )
        .order_by(Appointment.starts_at.desc())
        .limit(50)
    ).all()
    if not rows:
        return []
    names = common.branch_names(session, org, [a.branch_id for a in rows])
    staff = common.staff_names(session, org, [a.staff_id for a in rows])
    parts: dict[uuid.UUID, list[uuid.UUID]] = {}
    for appt_id, service_id in session.execute(
        select(AppointmentService.appointment_id, AppointmentService.service_id).where(
            AppointmentService.organization_id == org,
            AppointmentService.appointment_id.in_([a.id for a in rows]),
        )
    ):
        parts.setdefault(appt_id, []).append(service_id)
    services = common.service_names(session, org, [s for v in parts.values() for s in v])
    return [
        EligibleAppointment(
            appointment_id=a.id,
            branch_id=a.branch_id,
            branch_name=names.get(a.branch_id, ""),
            starts_at=a.starts_at,
            services=[services[s] for s in parts.get(a.id, []) if s in services],
            staff_name=staff.get(a.staff_id) if a.staff_id else None,
        )
        for a in rows
    ]


def create_review(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: ReviewCreate
) -> PortalReview:
    _require(ctx, org, Perm.REVIEW_SUBMIT)
    customer_id = _customer_id(session, ctx, org)
    appointment = (
        session.scalars(
            select(Appointment).where(
                Appointment.organization_id == org,
                Appointment.id == data.appointment_id,
                Appointment.customer_id == customer_id,
            )
        ).first()
        if customer_id
        else None
    )
    if appointment is None:
        raise NotFoundError("We could not find that appointment.")
    if appointment.status != "COMPLETED":
        raise ConflictError("Only a completed appointment can be reviewed.")
    review = Review(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=appointment.branch_id,
        customer_id=customer_id,
        appointment_id=appointment.id,
        service_id=data.service_id,
        staff_id=appointment.staff_id,
        rating=data.rating,
        feedback=data.feedback or None,
        original_rating=data.rating,
        original_feedback=data.feedback or None,
        status="PENDING",  # the customer never chooses a moderation status
        created_by=ctx.profile_id,
    )
    session.add(review)
    flush(session, duplicate="You have already reviewed this appointment.")
    audit(
        session,
        ctx,
        org,
        "review.submitted",
        "review",
        review.id,
        review.branch_id,
        rating=data.rating,
    )
    low = data.rating <= LOW_RATING
    if low:
        _open_complaint_for(session, review.id)
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=review.branch_id,
        recipients=NotificationRepository(session).recipients(
            org, review.branch_id, Perm.REVIEW_READ
        ),
        kind=Kind.REVIEW_SUBMITTED,
        title="A customer left a low rating" if low else "A customer left a review",
        resource_type="review",
        resource_id=review.id,
    )
    return _portal_views(session, org, [review])[0]


def my_reviews(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[PortalReview]:
    _require(ctx, org, Perm.REVIEW_READ_OWN)
    customer_id = _customer_id(session, ctx, org)
    if customer_id is None:
        return []
    rows = session.scalars(
        select(Review)
        .where(Review.organization_id == org, Review.customer_id == customer_id)
        .order_by(Review.created_at.desc())
        .limit(200)
    ).all()
    return _portal_views(session, org, list(rows))


def _own(session: Session, ctx: AuthContext, org: uuid.UUID, review_id: uuid.UUID) -> Review:
    _require(ctx, org, Perm.REVIEW_SUBMIT)
    customer_id = _customer_id(session, ctx, org)
    row = (
        session.scalars(
            select(Review).where(
                Review.organization_id == org,
                Review.id == review_id,
                Review.customer_id == customer_id,
            )
        ).first()
        if customer_id
        else None
    )
    if row is None:
        raise NotFoundError("Review not found.")
    return row


def edit_review(
    session: Session, ctx: AuthContext, org: uuid.UUID, review_id: uuid.UUID, data: ReviewEdit
) -> PortalReview:
    row = _own(session, ctx, org, review_id)
    if row.withdrawn_at is not None or row.status == "REJECTED":
        raise ConflictError("This review can no longer be edited.")
    if row.edit_count >= 1:
        raise ConflictError("A review can be edited only once.")
    if datetime.now(UTC) > row.created_at + EDIT_WINDOW:
        raise ConflictError("A review can be edited only within 24 hours of submitting it.")
    row.rating = data.rating
    row.feedback = data.feedback or None
    flush(session)
    session.refresh(row)  # the trigger sets edit_count and edited_at
    audit(session, ctx, org, "review.edited", "review", row.id, row.branch_id)
    if row.rating <= LOW_RATING:
        _open_complaint_for(session, row.id)  # idempotent: a review never has two complaints
    return _portal_views(session, org, [row])[0]


def withdraw_review(
    session: Session, ctx: AuthContext, org: uuid.UUID, review_id: uuid.UUID
) -> PortalReview:
    """Withdrawing hides nothing permanently: the row stays (marked withdrawn) and is never deleted."""
    row = _own(session, ctx, org, review_id)
    if row.withdrawn_at is not None:
        raise ConflictError("This review was already withdrawn.")
    row.withdrawn_at = datetime.now(UTC)  # the database stamps its own clock
    flush(session)
    session.refresh(row)
    audit(session, ctx, org, "review.withdrawn", "review", row.id, row.branch_id)
    return _portal_views(session, org, [row])[0]


# ============================================================================================ management
def _views(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    rows: list[Review],
    *,
    detail: bool,
) -> list[ReviewRead]:
    if not rows:
        return []
    ids = [r.id for r in rows]
    branches = common.branch_names(session, org, [r.branch_id for r in rows])
    services = common.service_names(session, org, [r.service_id for r in rows])
    staff = common.staff_names(session, org, [r.staff_id for r in rows])
    customers = common.customer_names(session, "review", org, ids)
    responses: dict[uuid.UUID, list[ReviewResponse]] = {}
    history: dict[uuid.UUID, list[ReviewModerationHistory]] = {}
    names: dict[uuid.UUID, str] = {}
    if detail:
        for resp in session.scalars(
            select(ReviewResponse)
            .where(ReviewResponse.organization_id == org, ReviewResponse.review_id.in_(ids))
            .order_by(ReviewResponse.created_at, ReviewResponse.id)
        ):
            responses.setdefault(resp.review_id, []).append(resp)
        for h in session.scalars(
            select(ReviewModerationHistory)
            .where(
                ReviewModerationHistory.organization_id == org,
                ReviewModerationHistory.review_id.in_(ids),
            )
            .order_by(ReviewModerationHistory.created_at, ReviewModerationHistory.id)
        ):
            history.setdefault(h.review_id, []).append(h)
        names = common.profile_names(
            session,
            [x.author_profile_id for v in responses.values() for x in v]
            + [x.actor for v in history.values() for x in v],
        )
    return [
        ReviewRead(
            id=r.id,
            branch_id=r.branch_id,
            branch_name=branches.get(r.branch_id, ""),
            customer_name=customers.get(r.id),
            appointment_id=r.appointment_id,
            service_id=r.service_id,
            service_name=services.get(r.service_id) if r.service_id else None,
            staff_id=r.staff_id,
            staff_name=staff.get(r.staff_id) if r.staff_id else None,
            rating=r.rating,
            feedback=r.feedback,
            original_rating=r.original_rating,
            original_feedback=r.original_feedback,
            status=r.status,
            low_rating=r.rating <= LOW_RATING,
            edited_at=r.edited_at,
            withdrawn_at=r.withdrawn_at,
            created_at=r.created_at,
            responses=[
                ReviewResponseRead(
                    id=x.id,
                    author_name=names.get(x.author_profile_id),
                    body=x.body,
                    created_at=x.created_at,
                )
                for x in responses.get(r.id, [])
            ],
            history=[
                ReviewHistoryRead(
                    from_status=h.from_status,
                    to_status=h.to_status,
                    actor_name=names.get(h.actor) if h.actor else None,
                    reason=h.reason,
                    created_at=h.created_at,
                )
                for h in history.get(r.id, [])
            ],
            can_moderate=ctx.has_permission(Perm.REVIEW_MODERATE, org, r.branch_id),
            can_respond=ctx.has_permission(Perm.REVIEW_RESPOND, org, r.branch_id),
        )
        for r in rows
    ]


def list_reviews(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    rating_min: int | None,
    rating_max: int | None,
    service_id: uuid.UUID | None,
    staff_id: uuid.UUID | None,
    status: str | None,
    low_only: bool,
    q: str | None,
    date_from: date | None,
    date_to: date | None,
    limit: int,
    offset: int,
) -> Page[ReviewRead]:
    """Row-level security narrows the rows: managers to their branches, staff to the published reviews about them."""
    _require(ctx, org, Perm.REVIEW_READ, Perm.REVIEW_READ_ABOUT_ME)
    stmt = select(Review).where(Review.organization_id == org)
    if branch_id:
        stmt = stmt.where(Review.branch_id == branch_id)
    if rating_min:
        stmt = stmt.where(Review.rating >= rating_min)
    if rating_max:
        stmt = stmt.where(Review.rating <= rating_max)
    if low_only:
        stmt = stmt.where(Review.rating <= LOW_RATING)
    if service_id:
        stmt = stmt.where(Review.service_id == service_id)
    if staff_id:
        stmt = stmt.where(Review.staff_id == staff_id)
    if status:
        stmt = stmt.where(Review.status == status)
    if date_from:
        stmt = stmt.where(Review.created_at >= _day_start(date_from))
    if date_to:
        stmt = stmt.where(Review.created_at < _day_start(date_to) + timedelta(days=1))
    if q and q.strip():
        stmt = stmt.where(Review.feedback.ilike(f"%{q.strip()}%"))
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(Review.created_at.desc(), Review.id).limit(limit).offset(offset)
    ).all()
    return Page(
        items=_views(session, ctx, org, list(rows), detail=False),
        total=total,
        limit=limit,
        offset=offset,
    )


def _get(session: Session, org: uuid.UUID, review_id: uuid.UUID) -> Review:
    row = session.scalars(
        select(Review).where(Review.organization_id == org, Review.id == review_id)
    ).first()
    if row is None:
        raise NotFoundError("Review not found.")
    return row


def get_review(
    session: Session, ctx: AuthContext, org: uuid.UUID, review_id: uuid.UUID
) -> ReviewRead:
    _require(ctx, org, Perm.REVIEW_READ, Perm.REVIEW_READ_ABOUT_ME)
    return _views(session, ctx, org, [_get(session, org, review_id)], detail=True)[0]


def moderate(
    session: Session, ctx: AuthContext, org: uuid.UUID, review_id: uuid.UUID, data: ReviewModerate
) -> ReviewRead:
    row = _get(session, org, review_id)
    if not ctx.has_permission(Perm.REVIEW_MODERATE, org, row.branch_id):
        raise ForbiddenError()
    if data.to_status in ("HIDDEN", "FLAGGED", "REJECTED") and not data.reason:
        raise UnprocessableError("Give a reason for hiding, flagging or rejecting a review.")
    if data.to_status == row.status:
        raise ConflictError("The review already has that status.")
    was = row.status
    set_reason(session, data.reason)
    row.status = data.to_status
    flush(session)
    audit(
        session,
        ctx,
        org,
        "review.moderated",
        "review",
        row.id,
        row.branch_id,
        from_status=was,
        to_status=data.to_status,
    )
    return _views(session, ctx, org, [row], detail=True)[0]


def respond(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    review_id: uuid.UUID,
    data: ReviewResponseCreate,
) -> ReviewRead:
    row = _get(session, org, review_id)
    if not ctx.has_permission(Perm.REVIEW_RESPOND, org, row.branch_id):
        raise ForbiddenError()
    session.add(
        ReviewResponse(
            id=uuid.uuid4(),
            organization_id=org,
            branch_id=row.branch_id,
            review_id=row.id,
            author_profile_id=ctx.profile_id,
            body=data.body,
        )
    )
    flush(session)
    audit(session, ctx, org, "review.responded", "review", row.id, row.branch_id)
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=row.branch_id,
        recipients=[common.customer_profile_id(session, org, row.customer_id)],
        kind=Kind.REVIEW_RESPONDED,
        title="The salon responded to your review",
        resource_type="review",
        resource_id=row.id,
    )
    return _views(session, ctx, org, [row], detail=True)[0]


def open_complaint(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    review_id: uuid.UUID,
    data: ReviewComplaintOpen,
) -> ComplaintDetail:
    """A person can also take a review into the complaint workflow (a low rating already opened one automatically, F14)."""
    row = _get(session, org, review_id)
    if not ctx.has_permission(Perm.REVIEW_READ, org, row.branch_id):
        raise ForbiddenError()
    existing = session.scalar(
        select(Complaint.id).where(Complaint.organization_id == org, Complaint.review_id == row.id)
    )
    if existing is not None:
        raise ConflictError("A complaint was already opened from this review.")
    return complaint_service.log_complaint(
        session,
        ctx,
        org,
        ComplaintLog(
            customer_id=row.customer_id,
            branch_id=row.branch_id,
            category_id=data.category_id,
            subject=data.subject,
            description=data.description,
            appointment_id=row.appointment_id,
            service_id=row.service_id,
            review_id=row.id,
        ),
    )

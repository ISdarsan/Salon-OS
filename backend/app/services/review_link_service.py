"""Stage 8 (master 3.8): the single-use review link, the anonymous review page, and complaint escalation.

* Staff issue ONE link per completed and billed visit (`review.invite` at the branch). It is signed and expires; asking
  again returns the same link (or extends an expired, unused one). A used link answers like an unknown one.
* The customer needs no account. The page runs as the narrow `salonos_public` role, which can only call two functions:
  one to look at the visit, one to submit. The submit stores the review, marks the link used and, for a rating of 3 or
  below, opens one complaint (the database allows one per review) and notifies the branch's complaint managers.
* Every rating gets the same public review link (never gated on the rating).
* Escalation (F15): `escalate_overdue` runs the database function with a clock that is a parameter. People can only use
  the real time; the system or a worker (no user identity) may pass any time, which is how tests control the clock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Appointment, Invoice, ReviewInvite
from app.schemas.feedback import EscalatedComplaint, EscalationResult, ReviewInviteRead
from app.schemas.public import PublicReviewDone, PublicReviewView
from app.services import public_security as sec
from app.services.feedback_common import audit, flush

INVITE_DAYS = 14  # DEFAULT: how long a review link stays valid (owner can change the rule later)


# ==================================================================================================== staff side
def issue_invite(
    session: Session,
    settings: Settings,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_id: uuid.UUID,
    now: datetime | None = None,
) -> ReviewInviteRead:
    now = now or datetime.now(UTC)
    appointment = session.scalars(
        select(Appointment).where(
            Appointment.organization_id == org, Appointment.id == appointment_id
        )
    ).first()
    if appointment is None:
        raise NotFoundError()
    if not ctx.has_permission(Perm.REVIEW_INVITE, org, appointment.branch_id):
        raise ForbiddenError()
    if appointment.status != "COMPLETED":
        raise ConflictError("A review link is only for a completed visit.")
    billed = session.scalar(
        select(Invoice.id)
        .where(
            Invoice.organization_id == org,
            Invoice.appointment_id == appointment_id,
            Invoice.status == "issued",
        )
        .limit(1)
    )
    if billed is None:
        raise ConflictError("A review link is only for a visit that has been billed.")
    existing = session.scalars(
        select(ReviewInvite)
        .where(ReviewInvite.organization_id == org, ReviewInvite.appointment_id == appointment_id)
        .with_for_update()
    ).first()
    if existing is not None:
        if existing.used_at is not None:
            raise ConflictError("This visit has already been reviewed.")
        reused = True
        if existing.expires_at <= now:  # expired and unused: a fresh window, the same single link
            existing.expires_at = now + timedelta(days=INVITE_DAYS)
            flush(session)
            audit(
                session,
                ctx,
                org,
                "review.invite_renewed",
                "review_invite",
                existing.id,
                appointment.branch_id,
            )
        invite = existing
    else:
        invite = ReviewInvite(
            organization_id=org,
            branch_id=appointment.branch_id,
            appointment_id=appointment_id,
            customer_id=appointment.customer_id,
            expires_at=now + timedelta(days=INVITE_DAYS),
            created_by=ctx.profile_id,
        )
        session.add(invite)
        flush(session)
        audit(
            session,
            ctx,
            org,
            "review.invite_issued",
            "review_invite",
            invite.id,
            appointment.branch_id,
        )
        reused = False
    return ReviewInviteRead(
        appointment_id=appointment_id,
        token=sec.sign_review_token(settings, invite.id, invite.expires_at),
        expires_at=invite.expires_at,
        reused=reused,
    )


def escalate_overdue(
    session: Session, ctx: AuthContext, org: uuid.UUID, now: datetime | None = None
) -> EscalationResult:
    """Escalate complaints with no first response or no resolution in time (24 h / 72 h by default) to the Admin."""
    if not ctx.has_permission(Perm.COMPLAINT_ESCALATION, org, None):
        raise ForbiddenError()
    rows = session.execute(
        text(
            "SELECT o_complaint, o_branch, o_level FROM salonos_private.escalate_overdue_complaints(:o, :n)"
        ),
        {"o": org, "n": now or datetime.now(UTC)},
    ).all()
    for complaint_id, branch_id, level in rows:
        audit(
            session,
            ctx,
            org,
            "complaint.escalated",
            "complaint",
            complaint_id,
            branch_id,
            level=int(level),
        )
    return EscalationResult(
        escalated=[
            EscalatedComplaint(complaint_id=c, branch_id=b, level=int(lv)) for c, b, lv in rows
        ]
    )


# ==================================================================================================== public side
def _invite_id(settings: Settings, token: str, now: datetime) -> uuid.UUID:
    try:
        return sec.read_review_token(settings, token, now)
    except sec.InvalidLinkError as error:
        raise NotFoundError() from error


def public_view(
    session: Session, settings: Settings, token: str, now: datetime
) -> PublicReviewView:
    invite = _invite_id(settings, token, now)
    row = session.execute(
        text(
            "SELECT branch_name, services, stylist_name, visit_date, expires_at, usable, review_url "
            "FROM salonos_private.public_review_view(:i)"
        ),
        {"i": invite},
    ).one_or_none()
    if row is None or not row[5]:  # unknown, used and expired answer alike
        raise NotFoundError()
    return PublicReviewView(
        branch_name=row[0],
        services=list(row[1] or []),
        stylist_name=row[2],
        visit_date=row[3],
        expires_at=row[4],
        review_url=row[6],
    )


def public_submit(
    session: Session,
    settings: Settings,
    token: str,
    rating: int,
    feedback: str | None,
    now: datetime,
) -> PublicReviewDone:
    invite = _invite_id(settings, token, now)
    row = session.execute(
        text("SELECT o_outcome, o_url FROM salonos_private.public_review_submit(:i, :r, :f)"),
        {"i": invite, "r": rating, "f": feedback},
    ).one()
    if row[0] == "bad_input":
        raise UnprocessableError("Choose a rating from 1 to 5.")
    if row[0] != "ok":  # unknown, used and expired answer alike
        raise NotFoundError()
    return PublicReviewDone(review_url=row[1])

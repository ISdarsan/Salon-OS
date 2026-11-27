"""In-app notifications.

Extensible on purpose: `notify` writes one row per recipient with channel 'in_app'. A future delivery layer
(SMS, WhatsApp, e-mail, push) would read these rows and send them; none is configured, so nothing leaves the
system, and no external message is ever sent from here.
"""

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.models import Appointment, Customer, Notification
from app.repositories.scheduling import NotificationRepository


class Kind:
    BOOKING_REQUESTED = "booking_requested"
    BOOKING_CONFIRMED = "booking_confirmed"
    BOOKING_REJECTED = "booking_rejected"
    APPOINTMENT_RESCHEDULED = "appointment_rescheduled"
    APPOINTMENT_CANCELLED = "appointment_cancelled"
    APPOINTMENT_UPCOMING = "appointment_upcoming"
    CHANGE_REQUESTED = "change_requested"
    LEAVE_REQUESTED = "leave_requested"
    LEAVE_APPROVED = "leave_approved"
    LEAVE_REJECTED = "leave_rejected"
    LEAVE_FINAL_WAITING = "leave_final_waiting"
    LEAVE_BOOKING_CLASH = "leave_booking_clash"
    LINK_REQUESTED = "link_requested"
    PRIVACY_REQUEST = "privacy_request"
    PRIVACY_DECISION = "privacy_decision"
    # Phase 9. Titles are generic: a notification never carries the text of a complaint or a review.
    COMPLAINT_SUBMITTED = "complaint_submitted"
    COMPLAINT_ASSIGNED = "complaint_assigned"
    COMPLAINT_STATUS = "complaint_status"
    COMPLAINT_INFO_REQUESTED = "complaint_info_requested"
    COMPLAINT_RESOLVED = "complaint_resolved"
    COMPLAINT_MESSAGE = "complaint_message"
    REVIEW_SUBMITTED = "review_submitted"
    REVIEW_RESPONDED = "review_responded"


def notify(
    session: Session,
    *,
    actor: uuid.UUID | None,
    org: uuid.UUID,
    branch_id: uuid.UUID | None,
    recipients: Iterable[uuid.UUID | None],
    kind: str,
    title: str,
    body: str | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | None = None,
) -> int:
    """Create one in-app notification per distinct recipient (never for the actor). Returns how many."""
    unique = {r for r in recipients if r is not None and r != actor}
    for recipient in sorted(unique, key=str):
        # Insert without RETURNING: the creator may not be allowed to read a colleague's notification back.
        session.execute(
            insert(Notification).values(
                id=uuid.uuid4(),
                organization_id=org,
                branch_id=branch_id,
                recipient_profile_id=recipient,
                kind=kind,
                title=title,
                body=body,
                resource_type=resource_type,
                resource_id=resource_id,
                created_by=actor,
            )
        )
    return len(unique)


def mark_read(
    session: Session, org: uuid.UUID, profile_id: uuid.UUID, notification_id: uuid.UUID
) -> Notification | None:
    row = NotificationRepository(session).get(org, profile_id, notification_id)
    if row is not None and row.read_at is None:
        from datetime import UTC

        row.read_at = datetime.now(UTC)
        session.flush()
    return row


def send_upcoming_reminders(
    session: Session, org: uuid.UUID, *, within_hours: int, now: datetime
) -> int:
    """Create in-app reminders for confirmed appointments starting within the given window.

    The window is an explicit argument: the business has not confirmed any reminder lead time, so there is no
    default. Safe to run repeatedly (a unique index prevents duplicates). Runs as the operator (no caller).
    """
    horizon = now + timedelta(hours=within_hours)
    appointments = session.scalars(
        select(Appointment).where(
            Appointment.organization_id == org,
            Appointment.status == "CONFIRMED",
            Appointment.starts_at >= now,
            Appointment.starts_at <= horizon,
        )
    ).all()
    created = 0
    for appointment in appointments:
        customer = session.get(Customer, appointment.customer_id)
        from app.models import StaffMember

        staff = session.get(StaffMember, appointment.staff_id) if appointment.staff_id else None
        for recipient in {
            customer.user_profile_id if customer else None,
            staff.user_profile_id if staff else None,
        }:
            if recipient is None:
                continue
            exists = session.scalar(
                select(Notification.id).where(
                    Notification.recipient_profile_id == recipient,
                    Notification.resource_id == appointment.id,
                    Notification.kind == Kind.APPOINTMENT_UPCOMING,
                )
            )
            if exists:
                continue
            created += notify(
                session,
                actor=None,
                org=org,
                branch_id=appointment.branch_id,
                recipients=[recipient],
                kind=Kind.APPOINTMENT_UPCOMING,
                title="Upcoming appointment",
                body=f"Starts at {appointment.starts_at.isoformat()}",
                resource_type="appointment",
                resource_id=appointment.id,
            )
    return created

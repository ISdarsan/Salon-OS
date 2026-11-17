"""Which customer record belongs to the signed-in account?

Rules (see docs/architecture/CUSTOMER_PORTAL_ARCHITECTURE.md):
  * An account is linked to a customer record only by a PERSON AT THE SALON approving a link request. An e-mail
    that merely matches is never enough (the e-mail on a customer record was typed by staff and the account e-mail's
    verification state is not asserted by the token), so a match only opens a request for staff to review.
  * With no matching unlinked record, a fresh record is created for the account.
  * While a request is pending the account cannot create bookings, so it can never end up with two records.
  * A customer never sees who the candidates are.
"""

import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError
from app.models import Customer, CustomerLinkRequest
from app.repositories.scheduling import CustomerRepository
from app.services.audit_service import record_audit_event
from app.services.notification_service import notify


class LinkPendingError(ConflictError):
    code = "link_pending"
    message = "The salon is still confirming which customer record is yours. You can book once that is done."


def linked_customer(session: Session, ctx: AuthContext, org: uuid.UUID) -> Customer | None:
    return CustomerRepository(session).find_for_profile(org, ctx.profile_id)


def link_state(session: Session, ctx: AuthContext, org: uuid.UUID) -> str:
    if linked_customer(session, ctx, org) is not None:
        return "linked"
    pending = session.scalars(
        select(CustomerLinkRequest.id).where(
            CustomerLinkRequest.organization_id == org,
            CustomerLinkRequest.profile_id == ctx.profile_id,
            CustomerLinkRequest.status == "pending",
        )
    ).first()
    return "link_pending" if pending else "unlinked"


def open_link_request(session: Session, ctx: AuthContext, org: uuid.UUID) -> bool:
    """Ask the database to open a pending request if unlinked records carry this account's e-mail. True = pending."""
    row = session.execute(
        text(
            "SELECT request_id, candidate_count FROM salonos_private.portal_open_link_request(:o)"
        ),
        {"o": org},
    ).first()
    if row is None or row[0] is None:
        return False
    from app.repositories.scheduling import NotificationRepository

    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.link_requested",
        resource_type="customer_link_request",
        resource_id=row[0],
        organization_id=org,
        metadata={"candidates": row[1]},
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=NotificationRepository(session).recipients(org, None, "customer.link"),
        kind="link_requested",
        title="A customer account needs to be linked",
        resource_type="customer_link_request",
        resource_id=row[0],
    )
    return True


def ensure_customer(session: Session, ctx: AuthContext, org: uuid.UUID) -> Customer:
    """The caller's customer record, created or linked only by the rules above."""
    existing = linked_customer(session, ctx, org)
    if existing is not None:
        return existing
    requests = session.scalars(
        select(CustomerLinkRequest.status).where(
            CustomerLinkRequest.organization_id == org,
            CustomerLinkRequest.profile_id == ctx.profile_id,
        )
    ).all()
    if "pending" in requests:
        raise LinkPendingError()
    if "rejected" not in requests and open_link_request(session, ctx, org):
        raise LinkPendingError()  # nothing is persisted by this call; /portal/me opens the request (it does not raise)
    customer = Customer(
        id=uuid.uuid4(),
        organization_id=org,
        full_name=(ctx.full_name or ctx.email or "Customer")[:200],
        email=ctx.email,
        user_profile_id=ctx.profile_id,
        created_by=ctx.profile_id,
    )
    session.add(customer)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.self_created",
        resource_type="customer",
        resource_id=customer.id,
        organization_id=org,
    )
    return customer

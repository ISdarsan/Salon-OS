"""Staff-side administration of the customer portal: settings, account-link review, consent texts, privacy requests.

No legal text, retention period or deletion rule exists in code or seed data. Consent wording is authored by the owner;
a deletion request is only ever REVIEWED here (approval does not delete anything: that needs an approved policy, P5-03).
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    ConsentVersion,
    Customer,
    CustomerLinkCandidate,
    CustomerLinkRequest,
    OrganizationPortalSettings,
    PrivacyRequest,
)
from app.schemas.portal import (
    ConsentVersionCreate,
    LinkCandidate,
    LinkDecision,
    LinkRequestRead,
    PortalSettingsRead,
    PortalSettingsWrite,
    PrivacyDecision,
    PrivacyRequestRead,
)
from app.services.audit_service import record_audit_event
from app.services.notification_service import Kind, notify
from app.services.portal_service import add_privacy_event, to_privacy_read


def _need(ctx: AuthContext, org: uuid.UUID, permission: str, *, org_wide: bool = True) -> None:
    allowed = (
        ctx.has_permission(permission, org, None)
        if org_wide
        else ctx.has_permission_anywhere_in(permission, org)
    )
    if not allowed:
        raise ForbiddenError()


# --------------------------------------------------------------------------- settings
def _read_settings(session: Session, org: uuid.UUID) -> PortalSettingsRead:
    row = session.get(OrganizationPortalSettings, org)
    return PortalSettingsRead(
        self_registration_enabled=bool(row and row.self_registration_enabled),
        slot_minutes=row.slot_minutes if row else None,
    )


def get_settings(session: Session, ctx: AuthContext, org: uuid.UUID) -> PortalSettingsRead:
    """Administrative read of the portal settings: portal administrators only (never customers or other members).

    The staff-side portal page needs it, so the right it already requires (`customer.link`, any scope) is accepted
    next to `organization.manage`. Customers get the booking information they need from the /portal/* routes.
    """
    if not (
        ctx.has_permission(Perm.ORGANIZATION_MANAGE, org, None)
        or ctx.has_permission_anywhere_in(Perm.CUSTOMER_LINK, org)
    ):
        raise ForbiddenError()
    return _read_settings(session, org)


def put_settings(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: PortalSettingsWrite
) -> PortalSettingsRead:
    _need(ctx, org, Perm.ORGANIZATION_MANAGE)
    row = session.get(OrganizationPortalSettings, org)
    if row is None:
        row = OrganizationPortalSettings(
            organization_id=org,
            self_registration_enabled=data.self_registration_enabled,
            slot_minutes=data.slot_minutes,
            updated_by=ctx.profile_id,
        )
        session.add(row)
    else:
        row.self_registration_enabled = data.self_registration_enabled
        row.slot_minutes = data.slot_minutes
        row.updated_by = ctx.profile_id
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="portal.settings_changed",
        resource_type="portal_settings",
        organization_id=org,
        metadata={
            "self_registration_enabled": data.self_registration_enabled,
            "slot_minutes": data.slot_minutes,
        },
    )
    return _read_settings(session, org)


# --------------------------------------------------------------------------- account linking
def list_link_requests(
    session: Session, ctx: AuthContext, org: uuid.UUID, status: str | None
) -> list[LinkRequestRead]:
    _need(ctx, org, Perm.CUSTOMER_LINK, org_wide=False)
    stmt = select(CustomerLinkRequest).where(CustomerLinkRequest.organization_id == org)
    if status:
        stmt = stmt.where(CustomerLinkRequest.status == status)
    requests = session.scalars(
        stmt.order_by(CustomerLinkRequest.created_at.desc()).limit(100)
    ).all()
    out: list[LinkRequestRead] = []
    for r in requests:
        candidates = session.scalars(
            select(Customer)
            .join(CustomerLinkCandidate, CustomerLinkCandidate.customer_id == Customer.id)
            .where(CustomerLinkCandidate.request_id == r.id)
        ).all()
        out.append(
            LinkRequestRead(
                id=r.id,
                status=r.status,
                requester_name=r.requester_name,
                requester_email=r.requester_email,
                candidate_count=r.candidate_count,
                candidates=[
                    LinkCandidate(id=c.id, full_name=c.full_name, phone=c.phone, email=c.email)
                    for c in candidates
                ],
                created_at=r.created_at,
                decision_note=r.decision_note,
            )
        )
    return out


def decide_link(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID, data: LinkDecision
) -> None:
    _need(ctx, org, Perm.CUSTOMER_LINK, org_wide=False)
    if data.approve and data.customer_id is None:
        raise UnprocessableError("Choose which customer record belongs to this account.")
    request = session.scalars(
        select(CustomerLinkRequest).where(
            CustomerLinkRequest.organization_id == org, CustomerLinkRequest.id == request_id
        )
    ).first()
    if request is None:
        raise NotFoundError()
    try:
        with session.begin_nested():
            session.execute(
                text("SELECT salonos_private.portal_decide_link(:r, :a, :c, :n)"),
                {"r": request_id, "a": data.approve, "c": data.customer_id, "n": data.note},
            )
    except (
        DBAPIError
    ) as exc:  # raised by the function's own checks; the text is ours, internals are not returned
        raise ConflictError("That link request cannot be decided that way.") from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.link_approved" if data.approve else "customer.link_rejected",
        resource_type="customer_link_request",
        resource_id=request_id,
        organization_id=org,
        metadata={"customer_id": str(data.customer_id) if data.customer_id else None},
    )
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=[request.profile_id],
        kind="link_decided",
        title="Your account link was reviewed",
        resource_type="customer_link_request",
        resource_id=request_id,
    )


# --------------------------------------------------------------------------- consent texts
def list_versions(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[ConsentVersion]:
    _need(ctx, org, Perm.PRIVACY_MANAGE)
    return list(
        session.scalars(
            select(ConsentVersion)
            .where(ConsentVersion.organization_id == org)
            .order_by(ConsentVersion.purpose, ConsentVersion.version)
        )
    )


def create_version(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: ConsentVersionCreate
) -> ConsentVersion:
    """A DRAFT written by a person. The next version number of the purpose is assigned here."""
    _need(ctx, org, Perm.PRIVACY_MANAGE)
    latest = session.scalar(
        select(func.max(ConsentVersion.version)).where(
            ConsentVersion.organization_id == org, ConsentVersion.purpose == data.purpose
        )
    )
    version = ConsentVersion(
        id=uuid.uuid4(),
        organization_id=org,
        purpose=data.purpose,
        version=(latest or 0) + 1,
        title=data.title,
        body=data.body,
        status="draft",
        created_by=ctx.profile_id,
    )
    session.add(version)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="consent.version_created",
        resource_type="consent_version",
        resource_id=version.id,
        organization_id=org,
        metadata={"purpose": data.purpose, "version": version.version},
    )
    return version


def change_version_status(
    session: Session, ctx: AuthContext, org: uuid.UUID, version_id: uuid.UUID, target: str
) -> ConsentVersion:
    _need(ctx, org, Perm.PRIVACY_MANAGE)
    version = session.scalars(
        select(ConsentVersion).where(
            ConsentVersion.organization_id == org, ConsentVersion.id == version_id
        )
    ).first()
    if version is None:
        raise NotFoundError()
    allowed = {("draft", "published"), ("published", "retired")}
    if (version.status, target) not in allowed:
        raise ConflictError("That consent text cannot change from its current status that way.")
    version.status = target
    if target == "published":
        version.published_at, version.published_by = datetime.now(UTC), ctx.profile_id
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"consent.version_{target}",
        resource_type="consent_version",
        resource_id=version.id,
        organization_id=org,
        metadata={"purpose": version.purpose, "version": version.version},
    )
    return version


# --------------------------------------------------------------------------- privacy requests
def list_privacy(
    session: Session, ctx: AuthContext, org: uuid.UUID, status: str | None
) -> list[PrivacyRequestRead]:
    _need(ctx, org, Perm.PRIVACY_READ)
    stmt = select(PrivacyRequest).where(PrivacyRequest.organization_id == org)
    if status:
        stmt = stmt.where(PrivacyRequest.status == status)
    rows = list(session.scalars(stmt.order_by(PrivacyRequest.created_at.desc()).limit(200)))
    names = {
        c.id: c.full_name
        for c in session.scalars(
            select(Customer).where(Customer.id.in_([r.customer_id for r in rows] or [uuid.uuid4()]))
        )
    }
    return to_privacy_read(session, org, rows, names)


def decide_privacy(
    session: Session, ctx: AuthContext, org: uuid.UUID, request_id: uuid.UUID, data: PrivacyDecision
) -> PrivacyRequestRead:
    _need(ctx, org, Perm.PRIVACY_MANAGE)
    request = session.scalars(
        select(PrivacyRequest).where(
            PrivacyRequest.organization_id == org, PrivacyRequest.id == request_id
        )
    ).first()
    if request is None:
        raise NotFoundError()
    previous = request.status
    allowed = {
        "submitted": {"in_review", "rejected"},
        "in_review": {"approved", "rejected"},
        "approved": {"fulfilled"},
    }
    if data.status not in allowed.get(previous, set()):
        raise ConflictError(
            f"A {previous.replace('_', ' ')} request cannot become {data.status.replace('_', ' ')}."
        )
    request.status = data.status
    if data.status in ("approved", "rejected", "fulfilled"):
        request.decided_by, request.decided_at = ctx.profile_id, datetime.now(UTC)
        request.decision_note = data.note or request.decision_note
    try:
        with session.begin_nested():
            session.flush()
    except DBAPIError as exc:
        session.refresh(request)
        raise ConflictError(f"A {previous} request cannot become {data.status}.") from exc
    add_privacy_event(session, org, request.id, ctx.profile_id, previous, data.status, data.note)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"privacy.request_{data.status}",
        resource_type="privacy_request",
        resource_id=request.id,
        organization_id=org,
        metadata={"kind": request.kind, "from": previous},
    )
    customer = session.get(Customer, request.customer_id)
    notify(
        session,
        actor=ctx.profile_id,
        org=org,
        branch_id=None,
        recipients=[customer.user_profile_id if customer else None],
        kind=Kind.PRIVACY_DECISION,
        title="Your privacy request was updated",
        resource_type="privacy_request",
        resource_id=request.id,
    )
    return to_privacy_read(
        session, org, [request], {request.customer_id: customer.full_name if customer else ""}
    )[0]

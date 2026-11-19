"""Branch-limited customer directory (D-07): minimal exact lookup across the organization, and explicit association.

The directory itself is branch-limited by row-level security (migration 0008). The ONLY cross-branch path is
`customer_lookup`: an authenticated, permissioned, audited, EXACT phone or e-mail match that returns the minimum needed
to recognise a customer (first name plus last initial, last three digits of the phone, whether they are already in the
caller's branches). It never returns notes, history or money, and the number of results is capped.
"""

import hashlib
import re
import uuid

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.core.throttle import check_lookup_allowance
from app.schemas.access import (
    CustomerAssociateRequest,
    CustomerLookupMatch,
    CustomerLookupRequest,
    CustomerLookupResult,
)
from app.services.access_service import translate
from app.services.audit_service import record_audit_event

EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _terms(phone: str | None, email: str | None) -> tuple[str, str]:
    digits = re.sub(r"\D", "", phone or "")
    mail = (email or "").strip().lower()
    if len(digits) < 6 and not EMAIL.match(mail):
        raise UnprocessableError(
            "Enter a full phone number (at least 6 digits) or an e-mail address."
        )
    return (digits if len(digits) >= 6 else ""), (mail if EMAIL.match(mail) else "")


def _digest(value: str) -> str | None:
    return hashlib.sha256(value.encode()).hexdigest() if value else None


def _run(session: Session, org: uuid.UUID, digits: str, mail: str) -> list[CustomerLookupMatch]:
    rows = session.execute(
        text(
            "SELECT customer_id, display_name, phone_tail, in_my_branches FROM salonos_private.customer_lookup(:o, :p, :e)"
        ),
        {"o": org, "p": digits, "e": mail},
    ).all()
    return [
        CustomerLookupMatch(
            customer_id=r[0], display_name=r[1], phone_tail=r[2], in_my_branches=bool(r[3])
        )
        for r in rows
    ]


def lookup(
    session: Session, ctx: AuthContext, org: uuid.UUID, data: CustomerLookupRequest
) -> CustomerLookupResult:
    if not ctx.has_permission_anywhere_in(Perm.APPOINTMENT_CREATE, org):
        raise ForbiddenError()
    check_lookup_allowance(ctx.profile_id, "customer-lookup")
    digits, mail = _terms(data.phone, data.email)
    matches = _run(session, org, digits, mail)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.lookup",
        resource_type="customer",
        organization_id=org,
        metadata={
            "phone_sha256": _digest(digits),
            "email_sha256": _digest(mail),
            "matches": len(matches),
        },
    )
    note = (
        "A customer with these details may already exist. Check before creating a duplicate."
        if matches
        else "No existing customer matches these exact details."
    )
    return CustomerLookupResult(matches=matches, note=note)


def associate(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    customer_id: uuid.UUID,
    data: CustomerAssociateRequest,
) -> CustomerLookupMatch:
    """Link a customer found by exact lookup to a branch of the caller. The caller must repeat the exact details."""
    if not ctx.has_permission(Perm.APPOINTMENT_CREATE, org, data.branch_id):
        raise ForbiddenError()
    check_lookup_allowance(ctx.profile_id, "customer-lookup")  # linking probes the same exact match
    digits, mail = _terms(data.phone, data.email)
    match = next(
        (m for m in _run(session, org, digits, mail) if m.customer_id == customer_id), None
    )
    if match is None:
        raise NotFoundError()  # the same answer whatever the reason: no way to probe by id
    try:
        session.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id, created_by) "
                "VALUES (:c, :b, :o, :p) ON CONFLICT DO NOTHING"
            ),
            {"c": customer_id, "b": data.branch_id, "o": org, "p": ctx.profile_id},
        )
        session.flush()
    except DBAPIError as exc:
        raise translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="customer.branch_linked",
        resource_type="customer",
        resource_id=customer_id,
        organization_id=org,
        branch_id=data.branch_id,
        metadata={"via": "exact_lookup"},
    )
    return match.model_copy(update={"in_my_branches": True})


def link_to_creator_branches(
    session: Session, ctx: AuthContext, org: uuid.UUID, customer_id: uuid.UUID
) -> None:
    """A customer registered by a branch user belongs to that user's branches from the start, so every Manager of those
    branches can see and serve them even before the first appointment or invoice (D-07)."""
    branches = {
        g.branch_id
        for g in ctx.grants
        if g.organization_id == org
        and g.branch_id is not None
        and Perm.APPOINTMENT_CREATE in g.permissions
    }
    for branch in branches:
        session.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id, created_by) "
                "VALUES (:c, :b, :o, :p) ON CONFLICT DO NOTHING"
            ),
            {"c": customer_id, "b": branch, "o": org, "p": ctx.profile_id},
        )

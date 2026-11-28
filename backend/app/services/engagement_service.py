"""Stage 9 (master 3.9): churn, win-back messages and marketing consent, for people (never the worker).

* Churn is a deterministic rule computed in the database (`refresh_churn`): at least 3 completed visits means at risk when
  the days since the last visit exceed 1.5 times the median gap between visits; fewer visits, after 60 days; customers
  with an upcoming booking are not at risk. The reason shown to the user is stored with the verdict.
* Marketing needs the customer's recorded consent (their latest `marketing` consent record is `granted`). The Admin queues
  win-back messages; without consent the message is stored as `suppressed` and never reaches the provider.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import ConsentVersion, Customer, CustomerConsent
from app.models.notifications import ChurnStatus
from app.schemas.engagement import (
    ChurnRead,
    ChurnRefreshResult,
    MarketingConsentRead,
    WinbackResult,
)
from app.services.audit_service import record_audit_event
from app.services.feedback_common import flush


def _consent_granted(session: Session, org: uuid.UUID, customer_id: uuid.UUID) -> bool:
    return bool(
        session.execute(
            text("SELECT salonos_private.marketing_consent_ok(:o, :c)"),
            {"o": org, "c": customer_id},
        ).scalar_one()
    )


def list_churn(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    *,
    at_risk_only: bool,
    branch_id: uuid.UUID | None,
    limit: int,
) -> list[ChurnRead]:
    if not ctx.has_permission_anywhere_in(Perm.CHURN_VIEW, org):
        raise ForbiddenError()
    query = (
        select(ChurnStatus, Customer.full_name)
        .join(
            Customer,
            (Customer.organization_id == ChurnStatus.organization_id)
            & (Customer.id == ChurnStatus.customer_id),
        )
        .where(ChurnStatus.organization_id == org)
        .order_by(ChurnStatus.days_since.desc(), ChurnStatus.customer_id)
        .limit(limit)
    )
    if at_risk_only:
        query = query.where(ChurnStatus.at_risk.is_(True))
    if branch_id is not None:
        query = query.where(ChurnStatus.last_branch_id == branch_id)
    out: list[ChurnRead] = []
    for row, name in session.execute(
        query
    ).all():  # row-level security narrows this to the branches allowed
        out.append(
            ChurnRead(
                customer_id=row.customer_id,
                customer_name=name,
                last_branch_id=row.last_branch_id,
                visits=row.visits,
                last_visit_date=row.last_visit_date,
                days_since=row.days_since,
                median_gap_days=row.median_gap_days,
                threshold_days=row.threshold_days,
                rule=row.rule,
                at_risk=row.at_risk,
                excluded_reason=row.excluded_reason,
                reason=row.reason,
                computed_at=row.computed_at,
                marketing_consent=_consent_granted(session, org, row.customer_id),
            )
        )
    return out


def refresh_churn(session: Session, ctx: AuthContext, org: uuid.UUID) -> ChurnRefreshResult:
    if not ctx.has_permission(Perm.CHURN_VIEW, org, None):
        raise ForbiddenError()
    n = session.execute(
        text("SELECT salonos_private.refresh_churn(:o, :n)"), {"o": org, "n": datetime.now(UTC)}
    ).scalar_one()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="churn.refreshed",
        resource_type="organization",
        resource_id=org,
        organization_id=org,
        metadata={"customers": int(n)},
    )
    return ChurnRefreshResult(customers=int(n))


def queue_winback(
    session: Session, ctx: AuthContext, org: uuid.UUID, customer_ids: list[uuid.UUID] | None
) -> WinbackResult:
    """Queue one marketing 'we miss you' message per at-risk customer and lapse (the key holds the last visit date)."""
    if not ctx.has_permission(Perm.MARKETING_SEND, org, None):
        raise ForbiddenError()
    # the verdicts are recomputed first: a booking made since the last refresh must exclude the customer
    session.execute(
        text("SELECT salonos_private.refresh_churn(:o, :n)"), {"o": org, "n": datetime.now(UTC)}
    )
    query = (
        select(ChurnStatus)
        .where(ChurnStatus.organization_id == org)
        .execution_options(populate_existing=True)
    )
    if customer_ids is not None:
        query = query.where(ChurnStatus.customer_id.in_(customer_ids))
    rows = list(session.scalars(query.order_by(ChurnStatus.customer_id)))
    result = {"queued": 0, "suppressed": 0, "duplicate": 0, "skipped": 0}
    if customer_ids is not None:
        result["skipped"] += len(set(customer_ids) - {r.customer_id for r in rows})
    for row in rows:
        if not row.at_risk:
            result["skipped"] += 1
            continue
        outcome = session.execute(
            text(
                "SELECT o_outcome FROM salonos_private.enqueue_notification("
                ":o, 'winback', 'marketing', 'winback', :c, NULL, "
                "jsonb_build_object('days_since', cast(:d as integer)), :k, NULL, NULL)"
            ),
            {
                "o": org,
                "c": row.customer_id,
                "d": row.days_since,
                "k": f"winback:{row.customer_id}:{row.last_visit_date.isoformat()}",
            },
        ).scalar_one()
        result[outcome if outcome in result else "duplicate"] += 1
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="marketing.winback_queued",
        resource_type="organization",
        resource_id=org,
        organization_id=org,
        metadata=dict(result),
    )
    return WinbackResult(**result)


def _marketing_version(session: Session, org: uuid.UUID) -> ConsentVersion:
    version = session.scalars(
        select(ConsentVersion)
        .where(
            ConsentVersion.organization_id == org,
            ConsentVersion.purpose == "marketing",
            ConsentVersion.status == "published",
        )
        .order_by(ConsentVersion.version.desc())
        .limit(1)
    ).first()
    if version is None:
        raise UnprocessableError(
            "Publish a consent text for the purpose 'marketing' first; the system never supplies legal wording."
        )
    return version


def marketing_consent(
    session: Session, ctx: AuthContext, org: uuid.UUID, customer_id: uuid.UUID
) -> MarketingConsentRead:
    if not ctx.has_permission(Perm.MARKETING_SEND, org, None):
        raise ForbiddenError()
    if session.get(Customer, customer_id) is None:
        raise NotFoundError()
    return MarketingConsentRead(
        customer_id=customer_id, granted=_consent_granted(session, org, customer_id)
    )


def record_marketing_consent(
    session: Session, ctx: AuthContext, org: uuid.UUID, customer_id: uuid.UUID, decision: str
) -> MarketingConsentRead:
    """The Admin records what the customer told the salon (an append-only row; a withdrawal is a new row)."""
    if not ctx.has_permission(Perm.PRIVACY_MANAGE, org, None):
        raise ForbiddenError()
    customer = session.scalars(
        select(Customer).where(Customer.organization_id == org, Customer.id == customer_id)
    ).first()
    if customer is None:
        raise NotFoundError()
    version = _marketing_version(session, org)
    session.execute(
        insert(CustomerConsent).values(
            id=uuid.uuid4(),
            organization_id=org,
            customer_id=customer_id,
            version_id=version.id,
            decision=decision,
            source="staff",
            recorded_by=ctx.profile_id,
        )
    )
    flush(session)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"consent.{decision}",
        resource_type="consent_version",
        resource_id=version.id,
        organization_id=org,
        metadata={"purpose": "marketing", "version": version.version, "source": "staff"},
    )
    return MarketingConsentRead(
        customer_id=customer_id, granted=_consent_granted(session, org, customer_id)
    )

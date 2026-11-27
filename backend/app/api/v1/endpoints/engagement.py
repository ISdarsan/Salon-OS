"""Stage 9: churn verdicts, win-back messages and marketing consent."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.engagement import (
    ChurnRead,
    ChurnRefreshResult,
    MarketingConsentBody,
    MarketingConsentRead,
    WinbackRequest,
    WinbackResult,
)
from app.services import engagement_service as engagement

router = APIRouter(prefix="/organizations/{organization_id}", tags=["churn and marketing"])
Db = Annotated[Session, Depends(get_session)]
ChurnViewer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.CHURN_VIEW))]
Marketer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.MARKETING_SEND))]
PrivacyManager = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PRIVACY_MANAGE))]


@router.get(
    "/churn",
    response_model=list[ChurnRead],
    summary="Customers at risk of churn, with the reason (rows are limited to the branches the caller may see)",
)
def list_churn(
    organization_id: uuid.UUID,
    ctx: ChurnViewer,
    session: Db,
    at_risk_only: bool = True,
    branch_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ChurnRead]:
    return engagement.list_churn(
        session, ctx, organization_id, at_risk_only=at_risk_only, branch_id=branch_id, limit=limit
    )


@router.post("/churn/refresh", response_model=ChurnRefreshResult, summary="Recompute churn (Admin)")
def refresh_churn(organization_id: uuid.UUID, ctx: ChurnViewer, session: Db) -> ChurnRefreshResult:
    return engagement.refresh_churn(session, ctx, organization_id)


@router.post(
    "/churn/queue-winback",
    response_model=WinbackResult,
    summary="Queue a marketing message for at-risk customers; only consented customers are ever sent one (Admin)",
)
def queue_winback(
    organization_id: uuid.UUID, body: WinbackRequest, ctx: Marketer, session: Db
) -> WinbackResult:
    return engagement.queue_winback(session, ctx, organization_id, body.customer_ids)


@router.get(
    "/customers/{customer_id}/marketing-consent",
    response_model=MarketingConsentRead,
    summary="Does the customer's latest record grant marketing consent? (Admin)",
)
def get_marketing_consent(
    organization_id: uuid.UUID, customer_id: uuid.UUID, ctx: Marketer, session: Db
) -> MarketingConsentRead:
    return engagement.marketing_consent(session, ctx, organization_id, customer_id)


@router.put(
    "/customers/{customer_id}/marketing-consent",
    response_model=MarketingConsentRead,
    summary="Record that the customer granted or withdrew marketing consent (Admin; append-only)",
)
def record_marketing_consent(
    organization_id: uuid.UUID,
    customer_id: uuid.UUID,
    body: MarketingConsentBody,
    ctx: PrivacyManager,
    session: Db,
) -> MarketingConsentRead:
    return engagement.record_marketing_consent(
        session, ctx, organization_id, customer_id, body.decision
    )

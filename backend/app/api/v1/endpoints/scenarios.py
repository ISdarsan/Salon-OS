"""Stage 10: scenario cases (S1 to S5). Findings are code-computed; starting a case queues its agents for the worker."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission
from app.core.context import AuthContext
from app.core.errors import NotFoundError
from app.core.permissions import Perm
from app.models import ScenarioCase
from app.schemas.scenarios import AgentKpis, CaseDetail, CaseSummary
from app.services.scenarios import engine, kpis

router = APIRouter(prefix="/organizations/{organization_id}", tags=["scenarios"])
Db = Annotated[Session, Depends(get_session)]
Reader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.AGENT_READ))]
Runner = Annotated[AuthContext, Depends(require_any_org_permission(Perm.AGENT_RUN))]


@router.get(
    "/agent-kpis",
    response_model=AgentKpis,
    summary="Demo KPIs measured from real cases, proposals, executions and model calls",
)
def agent_kpis(organization_id: uuid.UUID, ctx: Reader, session: Db) -> dict:  # type: ignore[type-arg]
    return kpis.agent_kpis(session, organization_id)


@router.get(
    "/scenario-cases",
    response_model=list[CaseSummary],
    summary="Cases detected for the branches you may see",
)
def list_cases(
    organization_id: uuid.UUID,
    ctx: Reader,
    session: Db,
    branch_id: uuid.UUID | None = None,
    scenario: str | None = Query(default=None, pattern="^S[1-5]$"),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ScenarioCase]:
    query = select(ScenarioCase).where(ScenarioCase.organization_id == organization_id)
    if branch_id is not None:
        query = query.where(ScenarioCase.branch_id == branch_id)
    if scenario is not None:
        query = query.where(ScenarioCase.scenario == scenario)
    return list(session.scalars(query.order_by(ScenarioCase.detected_at.desc()).limit(limit)))


@router.get(
    "/scenario-cases/{case_id}",
    response_model=CaseDetail,
    summary="One case with findings, per-agent progress and proposals",
)
def get_case(organization_id: uuid.UUID, case_id: uuid.UUID, ctx: Reader, session: Db) -> dict:  # type: ignore[type-arg]
    case = session.scalars(
        select(ScenarioCase).where(
            ScenarioCase.organization_id == organization_id, ScenarioCase.id == case_id
        )
    ).first()
    if case is None:
        raise NotFoundError()
    return engine.case_progress(session, organization_id, case)


@router.post(
    "/scenario-cases/{case_id}/start",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CaseSummary,
    summary="Queue the case's agents; the worker runs them in the background as you",
)
def start_case(
    organization_id: uuid.UUID, case_id: uuid.UUID, ctx: Runner, session: Db
) -> ScenarioCase:
    engine.start_case(session, ctx, organization_id, case_id)
    case = session.scalars(
        select(ScenarioCase).where(
            ScenarioCase.organization_id == organization_id, ScenarioCase.id == case_id
        )
    ).one()
    session.refresh(case)
    return case

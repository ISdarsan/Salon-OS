"""Phase 12: agent runtime foundation API.

Who may do what is decided on the server: the route guard needs the agent permission (agent.run for starting a run,
branch-scoped; agent.read / agent.approve in any scope for the lists and decisions) and the service re-checks the exact
branch of the run or proposal, then PostgreSQL row-level security narrows every row a third time. Nothing in a request
body or header can grant a role, a branch or a permission. Approving a proposal records a decision only.
"""

import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_auth_context,
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
    require_branch_permission,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.errors import UnprocessableError
from app.core.permissions import Perm
from app.models import AgentRun
from app.schemas.agent import (
    AgentInfo,
    AgentRunCreate,
    AgentRunRead,
    AgentRunSummary,
    EnablementRead,
    EnablementWrite,
    LlmCallRead,
    LlmStatus,
    ProposableAction,
    ProposalDecision,
    ProposalExecute,
    ProposalExecutionRead,
    ProposalRead,
    ProviderStatus,
    ToolCallRead,
    WarmupRead,
)
from app.schemas.common import Page
from app.services.agents import approval_service as approvals
from app.services.agents import availability as availability_service
from app.services.agents import executor
from app.services.agents import run_service as runs
from app.services.agents.availability import availability, enabled_keys, set_enabled
from app.services.agents.registry import AgentRegistry
from app.services.agents.tools import get_default_registry
from app.services.llm.gateway import get_gateway

router = APIRouter(prefix="/organizations/{organization_id}", tags=["agents"])

DbSession = Annotated[Session, Depends(get_session)]
Caller = Annotated[AuthContext, Depends(get_auth_context)]
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
IdempotencyHeader = Annotated[
    str, Header(alias="Idempotency-Key", description="Unique per run request; a retry reuses it.")
]
BranchRunner = Annotated[AuthContext, Depends(require_branch_permission(Perm.AGENT_RUN))]
ReadsOrRuns = Depends(require_any_org_permission_of(Perm.AGENT_READ, Perm.AGENT_RUN))
Approver = Depends(require_any_org_permission(Perm.AGENT_APPROVE))
RUN_STATUS = "^(pending|running|completed|failed|cancelled)$"
PROPOSAL_STATUS = "^(pending|approved|rejected)$"


def get_registry() -> AgentRegistry:
    return get_default_registry()


Registry = Annotated[AgentRegistry, Depends(get_registry)]


def _detail(session: Session, run: AgentRun) -> AgentRunRead:
    read = AgentRunRead.model_validate(run)
    read.tool_calls = [ToolCallRead.model_validate(c) for c in runs.tool_calls_of(session, run)]
    read.llm_calls = [LlmCallRead.model_validate(c) for c in runs.llm_calls_of(session, run)]
    read.proposals = [ProposalRead.model_validate(p) for p in runs.proposals_of(session, run)]
    return read


# --------------------------------------------------------------------------- registry
@router.get("/agents", response_model=list[AgentInfo], dependencies=[ReadsOrRuns])
def list_agents(
    organization_id: uuid.UUID, session: DbSession, registry: Registry
) -> list[AgentInfo]:
    enabled = enabled_keys(session, organization_id)
    killed = availability_service.kill_switch_on()
    out: list[AgentInfo] = []
    for a in registry.agents():
        state = availability(a, enabled_for_org=a.key in enabled, kill_switch=killed)
        out.append(
            AgentInfo(
                key=a.key,
                name=a.name,
                description=a.description,
                version=a.version,
                enabled=a.enabled,
                enabled_for_organization=state.enabled_for_organization,
                available=state.available,
                unavailable_reason=state.reason,
                kill_switch_active=killed,
                allowed_tools=sorted(a.allowed_tools),
                data_permissions=list(a.data_permissions),
                proposable_actions=[
                    ProposableAction(key=k, risk=v.risk, required_permission=v.required_permission)
                    for k, v in sorted(a.proposable_actions.items())
                ],
                orchestrates=sorted(a.orchestrates),
                input_schema=a.input_model.model_json_schema() if a.input_model else None,
            )
        )
    return out


@router.put(
    "/agents/{agent_key}/enablement",
    response_model=EnablementRead,
    dependencies=[Depends(require_org_permission(Perm.AGENT_CONFIGURE))],
)
def set_agent_enablement(
    organization_id: uuid.UUID,
    agent_key: str,
    body: EnablementWrite,
    ctx: Caller,
    session: DbSession,
    registry: Registry,
) -> EnablementRead:
    """Owner only. No row means disabled; every change is audited."""
    row = set_enabled(session, ctx, registry, organization_id, agent_key, body.enabled)
    return EnablementRead(agent_key=row.agent_key, enabled=row.enabled)


# --------------------------------------------------------------------------- language-model gateway (owner)
@router.get(
    "/agent-llm",
    response_model=LlmStatus,
    dependencies=[Depends(require_org_permission(Perm.AGENT_CONFIGURE))],
)
def llm_status(organization_id: uuid.UUID) -> LlmStatus:
    """Which providers are configured and reachable and which models are installed. Reveals no key or URL."""
    info = get_gateway().describe()
    return LlmStatus(
        enabled=info["enabled"],
        primary=info["primary"],
        fallbacks=info["fallbacks"],
        external_enabled=info["external_enabled"],
        customer_data_external_allowed=info["customer_data_external_allowed"],
        keep_alive=info["keep_alive"],
        kill_switch_active=availability_service.kill_switch_on(),
        providers=[ProviderStatus(**p) for p in info["providers"]],
    )


@router.post(
    "/agent-llm/warmup",
    response_model=WarmupRead,
    dependencies=[Depends(require_org_permission(Perm.AGENT_CONFIGURE))],
)
def llm_warmup(organization_id: uuid.UUID) -> WarmupRead:
    """Load the default local model on purpose and report the cold-start time. Nothing is warmed automatically."""
    out = get_gateway().warmup()
    return WarmupRead(**out)


# --------------------------------------------------------------------------- runs
@router.post(
    "/branches/{branch_id}/agent-runs",
    response_model=AgentRunRead,
    status_code=status.HTTP_201_CREATED,
)
def create_agent_run(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: AgentRunCreate,
    response: Response,
    ctx: BranchRunner,
    session: DbSession,
    registry: Registry,
    idempotency_key: IdempotencyHeader,
) -> AgentRunRead:
    if not IDEMPOTENCY_KEY.match(idempotency_key):
        raise UnprocessableError(
            "The Idempotency-Key header must be 8 to 64 letters, digits or . _ : - characters."
        )
    run, created = runs.create_run(
        session,
        ctx,
        registry,
        organization_id=organization_id,
        branch_id=branch_id,
        agent_key=body.agent_key,
        idempotency_key=idempotency_key,
        input_data=body.input,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replay"] = "true"
    return _detail(session, run)


@router.get("/agent-runs", response_model=Page[AgentRunSummary], dependencies=[ReadsOrRuns])
def list_agent_runs(
    organization_id: uuid.UUID,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status", pattern=RUN_STATUS)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AgentRunSummary]:
    items, total = runs.list_runs(
        session,
        organization_id,
        branch_id=branch_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return Page[AgentRunSummary](
        items=[AgentRunSummary.model_validate(i) for i in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/agent-runs/{run_id}", response_model=AgentRunRead, dependencies=[ReadsOrRuns])
def get_agent_run(
    organization_id: uuid.UUID, run_id: uuid.UUID, session: DbSession
) -> AgentRunRead:
    return _detail(session, runs.get_run(session, organization_id, run_id))


@router.post(
    "/agent-runs/{run_id}/execute", response_model=AgentRunRead, dependencies=[ReadsOrRuns]
)
def execute_agent_run(
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    ctx: Caller,
    session: DbSession,
    registry: Registry,
) -> AgentRunRead:
    return _detail(session, runs.execute_run(session, ctx, registry, organization_id, run_id))


@router.post("/agent-runs/{run_id}/cancel", response_model=AgentRunRead, dependencies=[ReadsOrRuns])
def cancel_agent_run(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: Caller, session: DbSession
) -> AgentRunRead:
    return _detail(session, runs.cancel_run(session, ctx, organization_id, run_id))


@router.post("/agent-runs/{run_id}/retry", response_model=AgentRunRead, dependencies=[ReadsOrRuns])
def retry_agent_run(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: Caller, session: DbSession
) -> AgentRunRead:
    return _detail(session, runs.retry_run(session, ctx, organization_id, run_id))


# --------------------------------------------------------------------------- proposals (human approval)
@router.get("/agent-proposals", response_model=Page[ProposalRead], dependencies=[ReadsOrRuns])
def list_agent_proposals(
    organization_id: uuid.UUID,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    status_filter: Annotated[str | None, Query(alias="status", pattern=PROPOSAL_STATUS)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ProposalRead]:
    items, total = approvals.list_proposals(
        session,
        organization_id,
        branch_id=branch_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return Page[ProposalRead](
        items=[ProposalRead.model_validate(i) for i in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/agent-proposals/{proposal_id}/approve", response_model=ProposalRead, dependencies=[Approver]
)
def approve_agent_proposal(
    organization_id: uuid.UUID,
    proposal_id: uuid.UUID,
    body: ProposalDecision,
    ctx: Caller,
    session: DbSession,
) -> ProposalRead:
    """Records the approval ONLY. Nothing executes the proposed action."""
    proposal = approvals.decide_proposal(
        session, ctx, organization_id, proposal_id, approve=True, note=body.note
    )
    return ProposalRead.model_validate(proposal)


@router.post(
    "/agent-proposals/{proposal_id}/reject", response_model=ProposalRead, dependencies=[Approver]
)
def reject_agent_proposal(
    organization_id: uuid.UUID,
    proposal_id: uuid.UUID,
    body: ProposalDecision,
    ctx: Caller,
    session: DbSession,
) -> ProposalRead:
    proposal = approvals.decide_proposal(
        session, ctx, organization_id, proposal_id, approve=False, note=body.note
    )
    return ProposalRead.model_validate(proposal)


@router.post(
    "/agent-proposals/{proposal_id}/execute",
    response_model=ProposalExecutionRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Approver],
)
def execute_agent_proposal(
    organization_id: uuid.UUID,
    proposal_id: uuid.UUID,
    body: ProposalExecute,
    ctx: Caller,
    session: DbSession,
    registry: Registry,
    response: Response,
) -> ProposalExecutionRead:
    """Carries out an APPROVED proposal through the existing business service, as the caller, with the caller's own
    permissions. A failed attempt is recorded and returned with 422 (its effect is rolled back); it may be retried."""
    row = executor.execute_proposal(
        session, ctx, organization_id, proposal_id, body.parameters, registry
    )
    if row.status == "failed":
        response.status_code = 422
    return ProposalExecutionRead.model_validate(row)


@router.get(
    "/agent-proposals/{proposal_id}/executions",
    response_model=list[ProposalExecutionRead],
    dependencies=[ReadsOrRuns],
)
def list_agent_proposal_executions(
    organization_id: uuid.UUID, proposal_id: uuid.UUID, session: DbSession
) -> list[ProposalExecutionRead]:
    return [
        ProposalExecutionRead.model_validate(r)
        for r in executor.executions_of(session, organization_id, proposal_id)
    ]

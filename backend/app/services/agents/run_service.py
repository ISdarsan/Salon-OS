"""Agent run lifecycle: create (idempotent), execute, cancel, retry, read.

States: pending -> running -> completed | failed | cancelled; pending -> cancelled; failed -> pending (retry, at most
MAX_ATTEMPTS executions). completed and cancelled are final. The transition table below is enforced here AND by a
database trigger, so a bug in either place cannot produce an impossible state.

Safe retries: a retry re-runs the SAME run row. Consequential effects are only ever proposals, and a proposal's
dedupe key contains the run id, so executing the same run again can never create a second copy of a proposal. Creating
a run is idempotent per (organization, requester, Idempotency-Key).

Authorization is decided on the server: the organization comes from the verified path, the branch is validated against
that organization, and the caller's rights come from `AuthContext` (resolved from verified memberships), never from
anything the client claims. PostgreSQL row-level security applies underneath all of it.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import AppError, ForbiddenError, UnprocessableError
from app.core.logging import bind_agent_run
from app.core.permissions import Perm
from app.models import AgentProposal, AgentRun, AgentToolCall, LlmUsage
from app.repositories.branches import BranchRepository
from app.services.agents import audit
from app.services.agents.availability import require_available
from app.services.agents.errors import (
    IdempotencyConflictError,
    InvalidAgentInputError,
    InvalidTransitionError,
    RetryLimitError,
    RunNotFoundError,
)
from app.services.agents.registry import AgentDefinition, AgentRegistry
from app.services.agents.runtime import (
    MAX_RESULT_BYTES,
    MAX_SUMMARY_BYTES,
    AgentRuntime,
    bounded,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
TERMINAL = frozenset({"completed", "failed", "cancelled"})
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"running", "cancelled"}),
    "running": frozenset({"completed", "failed", "cancelled"}),
    "failed": frozenset({"pending"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}


def _now() -> datetime:
    return datetime.now(UTC)


def transition(run: AgentRun, new_status: str) -> None:
    """Change the run's status or refuse. Every status change in this module goes through here."""
    if new_status not in ALLOWED_TRANSITIONS.get(run.status, frozenset()):
        raise InvalidTransitionError(f"A {run.status} run cannot become {new_status}.")
    run.status = new_status


# ---------------------------------------------------------------------------------------------- reads
def get_run(
    session: Session, organization_id: uuid.UUID, run_id: uuid.UUID, *, lock: bool = False
) -> AgentRun:
    """Fetch a run the caller can see (row-level security hides every other one: 404, never 403).

    `lock=True` takes a row lock (SELECT ... FOR UPDATE) so two requests racing to change the same run are serialized:
    the second one waits, then sees the state the first one left and is refused by the transition rules.
    """
    run = session.get(AgentRun, run_id, with_for_update=lock)
    if run is None or run.organization_id != organization_id:
        raise RunNotFoundError()
    return run


def list_runs(
    session: Session,
    organization_id: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[AgentRun], int]:
    base = select(AgentRun).where(AgentRun.organization_id == organization_id)
    if branch_id is not None:
        base = base.where(AgentRun.branch_id == branch_id)
    if status is not None:
        base = base.where(AgentRun.status == status)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.scalars(
        base.order_by(AgentRun.created_at.desc(), AgentRun.id).limit(limit).offset(offset)
    )
    return list(rows), total


def tool_calls_of(session: Session, run: AgentRun) -> list[AgentToolCall]:
    return list(
        session.scalars(
            select(AgentToolCall)
            .where(
                AgentToolCall.organization_id == run.organization_id, AgentToolCall.run_id == run.id
            )
            .order_by(AgentToolCall.attempt, AgentToolCall.seq)
        )
    )


def llm_calls_of(session: Session, run: AgentRun) -> list[LlmUsage]:
    return list(
        session.scalars(
            select(LlmUsage)
            .where(LlmUsage.organization_id == run.organization_id, LlmUsage.run_id == run.id)
            .order_by(LlmUsage.attempt, LlmUsage.seq)
        )
    )


def proposals_of(session: Session, run: AgentRun) -> list[AgentProposal]:
    return list(
        session.scalars(
            select(AgentProposal)
            .where(
                AgentProposal.organization_id == run.organization_id, AgentProposal.run_id == run.id
            )
            .order_by(AgentProposal.created_at, AgentProposal.id)
        )
    )


# ---------------------------------------------------------------------------------------------- guards
def _require_requester(ctx: AuthContext, run: AgentRun) -> None:
    if run.requested_by != ctx.profile_id or not ctx.has_permission(
        Perm.AGENT_RUN, run.organization_id, run.branch_id
    ):
        raise ForbiddenError("Only the person who started the run can do that.")


def _require_data_permissions(
    ctx: AuthContext, agent: AgentDefinition, run_org: uuid.UUID, branch: uuid.UUID
) -> None:
    """The requester must hold the agent's data permissions at the run's branch (an agent never sees more than they do)."""
    for permission in agent.data_permissions:
        if not ctx.has_permission(permission, run_org, branch):
            raise ForbiddenError("You do not have the access this agent needs in this branch.")


def validate_input(agent: AgentDefinition, data: dict[str, Any]) -> dict[str, Any]:
    """Validate against the agent's input model; returns the normalized input. Errors name fields only."""
    if agent.input_model is None:
        return data
    try:
        return agent.input_model.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        fields = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['type']}" for e in exc.errors()
        )
        raise InvalidAgentInputError(f"The agent input is not valid ({fields}).") from exc


# ---------------------------------------------------------------------------------------------- create
def create_run(
    session: Session,
    ctx: AuthContext,
    registry: AgentRegistry,
    *,
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    agent_key: str,
    idempotency_key: str,
    input_data: dict[str, Any] | None,
    parent_run_id: uuid.UUID | None = None,
) -> tuple[AgentRun, bool]:
    """Create a pending run, or return the existing one for the same Idempotency-Key. Returns (run, created)."""
    if not ctx.has_permission(Perm.AGENT_RUN, organization_id, branch_id):
        raise ForbiddenError()
    if not BranchRepository(session).belongs_to_organization(organization_id, branch_id):
        raise RunNotFoundError("Branch not found.")
    agent = require_available(session, registry, organization_id, agent_key)
    _require_data_permissions(ctx, agent, organization_id, branch_id)
    data = input_data or {}
    if len(json.dumps(data, default=str)) > MAX_SUMMARY_BYTES:
        raise UnprocessableError("The run input is too large.")
    stored_input = bounded(validate_input(agent, data))

    def existing() -> AgentRun | None:
        return session.scalars(
            select(AgentRun).where(
                AgentRun.organization_id == organization_id,
                AgentRun.requested_by == ctx.profile_id,
                AgentRun.idempotency_key == idempotency_key,
            )
        ).one_or_none()

    def replay(found: AgentRun) -> tuple[AgentRun, bool]:
        if (
            found.agent_key != agent.key
            or found.branch_id != branch_id
            or found.input != stored_input
        ):
            raise IdempotencyConflictError()
        return found, False

    found = existing()
    if found is not None:
        return replay(found)
    run = AgentRun(
        organization_id=organization_id,
        branch_id=branch_id,
        parent_run_id=parent_run_id,
        agent_key=agent.key,
        agent_version=agent.version,
        status="pending",
        requested_by=ctx.profile_id,
        idempotency_key=idempotency_key,
        input=stored_input,
        attempt=0,
    )
    try:
        with session.begin_nested():
            session.add(run)
    except IntegrityError:  # the same key arrived twice at once: the other request won
        found = existing()
        if found is None:
            raise
        return replay(found)
    audit.record(session, ctx, audit.AgentAction.RUN_CREATED, run)
    return run, True


# ---------------------------------------------------------------------------------------------- execute
def execute_run(
    session: Session,
    ctx: AuthContext,
    registry: AgentRegistry,
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
) -> AgentRun:
    """Run a pending run to completion. A failing agent is a RECORDED outcome (status failed), not an HTTP error."""
    run = get_run(session, organization_id, run_id, lock=True)
    _require_requester(ctx, run)
    if run.status != "pending":
        raise InvalidTransitionError(f"A {run.status} run cannot be started.")
    # unregistered, registry-disabled, organization-disabled or kill-switched agents never execute (checked again here)
    agent = require_available(session, registry, organization_id, run.agent_key)
    _require_data_permissions(ctx, agent, run.organization_id, run.branch_id)
    try:
        params = (
            agent.input_model.model_validate(run.input) if agent.input_model is not None else None
        )
    except ValidationError as exc:  # the stored input no longer fits the agent's model
        raise InvalidAgentInputError() from exc

    transition(run, "running")
    run.attempt += 1
    run.started_at = _now()
    session.flush()
    audit.record(session, ctx, audit.AgentAction.RUN_STARTED, run)

    began = time.monotonic()
    error_code: str | None = None
    error_message: str | None = None
    result: dict[str, Any] | None = None
    with bind_agent_run(run.id):
        try:
            raw = agent.handler(AgentRuntime(session, ctx, registry, agent, run, params=params))
            if agent.output_model is not None:
                raw = agent.output_model.model_validate(raw).model_dump(mode="json")
            result = bounded(raw, MAX_RESULT_BYTES)
        except ValidationError:
            logger.error("agent %s returned an invalid result (run %s)", run.agent_key, run.id)
            error_code, error_message = (
                "invalid_agent_output",
                "The agent produced an invalid result.",
            )
        except AppError as exc:
            error_code, error_message = exc.code, exc.message[:500]
        except Exception:
            logger.exception("agent %s run %s crashed", run.agent_key, run.id)
            error_code, error_message = "agent_error", "The agent failed unexpectedly."

    run.duration_ms = int((time.monotonic() - began) * 1000)
    run.completed_at = _now()
    if error_code is None:
        transition(run, "completed")
        run.result = result
        session.flush()
        audit.record(
            session, ctx, audit.AgentAction.RUN_COMPLETED, run, {"duration_ms": run.duration_ms}
        )
    else:
        transition(run, "failed")
        run.error_code, run.error_message = error_code, error_message
        session.flush()
        audit.record(
            session,
            ctx,
            audit.AgentAction.RUN_FAILED,
            run,
            {"duration_ms": run.duration_ms, "error_code": error_code},
        )
    return run


# ---------------------------------------------------------------------------------------------- cancel / retry
def cancel_run(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, run_id: uuid.UUID
) -> AgentRun:
    run = get_run(session, organization_id, run_id, lock=True)
    is_requester = run.requested_by == ctx.profile_id and ctx.has_permission(
        Perm.AGENT_RUN, run.organization_id, run.branch_id
    )
    if not is_requester and not ctx.has_permission(
        Perm.AGENT_APPROVE, run.organization_id, run.branch_id
    ):
        raise ForbiddenError()
    transition(run, "cancelled")
    run.completed_at = _now()
    session.flush()
    audit.record(session, ctx, audit.AgentAction.RUN_CANCELLED, run, {"by_requester": is_requester})
    return run


def retry_run(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID, run_id: uuid.UUID
) -> AgentRun:
    """Make a FAILED run pending again so it can be executed once more (same run, same proposals)."""
    run = get_run(session, organization_id, run_id, lock=True)
    _require_requester(ctx, run)
    if run.status != "failed":
        raise InvalidTransitionError(
            f"Only a failed run can be retried (this one is {run.status})."
        )
    if run.attempt >= MAX_ATTEMPTS:
        raise RetryLimitError()
    previous_error = run.error_code
    transition(run, "pending")
    run.completed_at = None
    run.duration_ms = None
    run.error_code = None
    run.error_message = None
    run.result = None
    session.flush()
    audit.record(
        session, ctx, audit.AgentAction.RUN_RETRIED, run, {"previous_error": previous_error}
    )
    return run

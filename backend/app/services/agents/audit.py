"""Audit events of the agent runtime. They go through the one audit writer (redacted, append-only table).

Metadata carries identifiers, states and error codes only: never prompts, tokens, passwords or customer details.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.models import AgentRun
from app.services.audit_service import record_audit_event


class AgentAction:
    RUN_CREATED = "agent.run.created"
    RUN_STARTED = "agent.run.started"
    RUN_COMPLETED = "agent.run.completed"
    RUN_FAILED = "agent.run.failed"
    RUN_CANCELLED = "agent.run.cancelled"
    RUN_RETRIED = "agent.run.retried"
    TOOL_DENIED = "agent.tool.denied"
    PROPOSAL_CREATED = "agent.proposal.created"
    PROPOSAL_APPROVED = "agent.proposal.approved"
    PROPOSAL_REJECTED = "agent.proposal.rejected"
    PROPOSAL_EXECUTED = "agent.proposal.executed"
    PROPOSAL_EXECUTION_FAILED = "agent.proposal.execution_failed"


def record(
    session: Session,
    ctx: AuthContext,
    action: str,
    run: AgentRun,
    extra: dict[str, Any] | None = None,
    *,
    resource_type: str = "agent_run",
    resource_id: uuid.UUID | None = None,
) -> None:
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id or run.id,
        organization_id=run.organization_id,
        branch_id=run.branch_id,
        metadata={
            "agent": run.agent_key,
            "agent_version": run.agent_version,
            "run_id": str(run.id),
            "status": run.status,
            "attempt": run.attempt,
            **(extra or {}),
        },
    )

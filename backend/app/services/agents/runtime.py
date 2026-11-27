"""What an agent handler can do while a run executes: call allowlisted tools and PROPOSE actions.

Everything here is decided on the server from the verified `AuthContext` and the run's own organization/branch. An agent
can never widen its reach: a tool needs (1) to be registered, (2) to be on this agent's allowlist, and (3) its
required permission held by the human who started the run, at the run's branch. Every attempt (allowed, denied or
failed) is appended to `agent_tool_calls` and denials are also written to the audit log.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import AppError
from app.core.redaction import redact
from app.models import AgentProposal, AgentRun, AgentToolCall
from app.services.agents import audit
from app.services.agents.errors import (
    InvalidAgentInputError,
    ProposalDeniedError,
    ToolDeniedError,
    ToolFailedError,
)
from app.services.agents.llm_call import RuntimeLLM
from app.services.agents.registry import AgentDefinition, AgentRegistry, ToolInvocation

logger = logging.getLogger(__name__)

MAX_SUMMARY_BYTES = 4000
P = TypeVar("P", bound=BaseModel)
MAX_RESULT_BYTES = 400_000  # a business agent's structured result is larger than a tool summary


def bounded(value: Any, limit: int = MAX_SUMMARY_BYTES) -> dict[str, Any]:
    """Redacted, size-limited copy that is safe to persist (never a token, password or oversized blob)."""
    cleaned = redact(value if isinstance(value, dict) else {"value": value})
    if len(json.dumps(cleaned, default=str)) > limit:
        return {"truncated": True}
    return dict(cleaned)


class AgentRuntime:
    def __init__(
        self,
        session: Session,
        ctx: AuthContext,
        registry: AgentRegistry,
        agent: AgentDefinition,
        run: AgentRun,
        params: BaseModel | None = None,
    ) -> None:
        self.params = params  # the validated input model (None when the agent declares none)
        self._session, self._ctx, self._registry, self._agent, self._run = (
            session,
            ctx,
            registry,
            agent,
            run,
        )
        self._seq = 0
        self.llm = RuntimeLLM(session, run, agent.key)  # the ONLY route to a language model

    def typed_params(self, model: type[P]) -> P:
        """The validated input as the agent's own model (a mismatch is a programming error and fails the run)."""
        if not isinstance(self.params, model):
            raise InvalidAgentInputError()
        return self.params

    @property
    def agent_key(self) -> str:
        return self._agent.key

    @property
    def organization_id(self) -> uuid.UUID:
        return self._run.organization_id

    @property
    def branch_id(self) -> uuid.UUID:
        return self._run.branch_id

    @property
    def run_id(self) -> uuid.UUID:
        return self._run.id

    @property
    def attempt(self) -> int:
        return self._run.attempt

    @property
    def input(self) -> Mapping[str, Any]:
        return self._run.input

    # ------------------------------------------------------------------ tools
    def _record(
        self,
        tool_key: str,
        outcome: str,
        arguments: Mapping[str, Any],
        summary: Mapping[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        self._seq += 1
        # A savepoint keeps a failing insert from poisoning the request transaction.
        with self._session.begin_nested():
            self._session.add(
                AgentToolCall(
                    organization_id=self._run.organization_id,
                    branch_id=self._run.branch_id,
                    run_id=self._run.id,
                    attempt=self._run.attempt,
                    seq=self._seq,
                    tool_key=tool_key[:80],
                    outcome=outcome,
                    arguments=bounded(dict(arguments)),
                    result_summary=bounded(dict(summary)) if summary is not None else None,
                    error_code=error_code,
                )
            )

    def _deny(self, tool_key: str, arguments: Mapping[str, Any], reason: str) -> ToolDeniedError:
        self._record(tool_key, "denied", arguments, error_code=reason)
        audit.record(
            self._session,
            self._ctx,
            audit.AgentAction.TOOL_DENIED,
            self._run,
            {"tool": tool_key[:80], "reason": reason},
        )
        return ToolDeniedError()

    def call_tool(
        self, tool_key: str, arguments: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        args = dict(arguments or {})
        tool = self._registry.tool(tool_key)
        if tool is None:
            raise self._deny(tool_key, args, "unknown_tool")
        if tool_key not in self._agent.allowed_tools:
            raise self._deny(tool_key, args, "not_in_allowlist")
        if not self._ctx.has_permission(
            tool.required_permission, self._run.organization_id, self._run.branch_id
        ):
            raise self._deny(tool_key, args, "permission")
        try:
            # A savepoint per tool call: if the tool fails (even with a database error) only ITS work is rolled back,
            # the request transaction stays usable and the failure can still be recorded on the run.
            with self._session.begin_nested():
                result = tool.handler(
                    ToolInvocation(
                        session=self._session,
                        ctx=self._ctx,
                        organization_id=self._run.organization_id,
                        branch_id=self._run.branch_id,
                        arguments=args,
                    )
                )
        except Exception as exc:
            code = exc.code if isinstance(exc, AppError) else "tool_error"
            logger.exception("agent tool %s failed", tool_key)
            self._record(tool_key, "failed", args, error_code=code)
            raise ToolFailedError() from exc
        self._record(tool_key, "succeeded", args, summary=result)
        return result

    # ------------------------------------------------------------------ orchestration
    def invoke_agent(self, agent_key: str, input_data: Mapping[str, Any]) -> dict[str, Any]:
        """Start and run ONE registered sub-agent as a child run (orchestrators only; one level deep).

        The child is an ordinary run: it needs the same enablement, kill-switch, permission and data-permission checks
        as a run started by a person, executes with the SAME requester identity and branch, and has its own tool
        calls, proposals and audit trail. A refusal is returned as `skipped` (with a reason code), never raised, so
        the orchestrator can report partial results honestly.
        """
        from app.services.agents import run_service  # local import: run_service imports this module

        label = f"agent.{agent_key}"[:80]
        if agent_key not in self._agent.orchestrates or self._run.parent_run_id is not None:
            raise self._deny(label, dict(input_data), "not_orchestrated")
        child_key = hashlib.sha256(
            f"{self._run.id}:{self._run.attempt}:{agent_key}".encode()
        ).hexdigest()[:40]
        try:
            with self._session.begin_nested():
                child, _created = run_service.create_run(
                    self._session,
                    self._ctx,
                    self._registry,
                    organization_id=self._run.organization_id,
                    branch_id=self._run.branch_id,
                    agent_key=agent_key,
                    idempotency_key=child_key,
                    input_data=dict(input_data),
                    parent_run_id=self._run.id,
                )
        except AppError as exc:
            self._record(label, "denied", input_data, error_code=exc.code)
            return {"agent": agent_key, "status": "skipped", "reason": exc.code, "result": None}
        try:
            executed = run_service.execute_run(
                self._session, self._ctx, self._registry, self._run.organization_id, child.id
            )
        except AppError as exc:
            self._record(label, "failed", input_data, error_code=exc.code)
            return {"agent": agent_key, "status": "skipped", "reason": exc.code, "result": None}
        ok = executed.status == "completed"
        self._record(
            label,
            "succeeded" if ok else "failed",
            input_data,
            summary={"child_run_id": str(executed.id), "status": executed.status},
            error_code=None if ok else executed.error_code,
        )
        return {
            "agent": agent_key,
            "status": executed.status,
            "reason": executed.error_code,
            "run_id": str(executed.id),
            "result": executed.result,
        }

    # ------------------------------------------------------------------ proposals
    def propose(
        self,
        action_key: str,
        summary: str,
        payload: Mapping[str, Any] | None = None,
        *,
        dedupe_key: str | None = None,
    ) -> AgentProposal:
        """Record an action for a human to approve. Idempotent per run: a retry returns the same proposal.

        Nothing is executed. The approver must hold `agent.approve` (and the action's own permission, if the agent
        definition names one) at this branch and must not be the person who started the run.
        """
        spec = self._agent.action(action_key)
        if spec is None:
            raise ProposalDeniedError()
        body = bounded(dict(payload or {}))
        key = (
            dedupe_key
            or hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[
                :32
            ]
        )
        full_key = f"{self._run.id}:{action_key}:{key}"[:200]
        existing = self._find(full_key)
        if existing is not None:
            return existing
        proposal = AgentProposal(
            organization_id=self._run.organization_id,
            branch_id=self._run.branch_id,
            run_id=self._run.id,
            agent_key=self._agent.key,
            action_key=action_key,
            summary=str(redact(summary))[:300],
            payload=body,
            required_permission=spec.required_permission,
            risk=spec.risk,  # from the agent definition in code: the agent cannot choose or lower it
            dedupe_key=full_key,
            requested_by=self._ctx.profile_id,
        )
        try:
            with self._session.begin_nested():
                self._session.add(proposal)
        except IntegrityError:  # a concurrent retry created it first
            found = self._find(full_key)
            if found is None:
                raise
            return found
        audit.record(
            self._session,
            self._ctx,
            audit.AgentAction.PROPOSAL_CREATED,
            self._run,
            {"proposal_id": str(proposal.id), "action": action_key},
            resource_type="agent_proposal",
            resource_id=proposal.id,
        )
        return proposal

    def _find(self, dedupe_key: str) -> AgentProposal | None:
        return self._session.scalars(
            select(AgentProposal).where(
                AgentProposal.organization_id == self._run.organization_id,
                AgentProposal.dedupe_key == dedupe_key,
            )
        ).one_or_none()

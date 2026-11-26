"""Agent runtime errors. All are safe to show to a client (no internals)."""

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableError,
)


class AgentNotFoundError(NotFoundError):
    code = "agent_not_found"
    message = "That agent is not registered."


class AgentDisabledError(ConflictError):
    code = "agent_disabled"
    message = "That agent is disabled."


class RunNotFoundError(NotFoundError):
    code = "agent_run_not_found"
    message = "Agent run not found."


class ProposalNotFoundError(NotFoundError):
    code = "agent_proposal_not_found"
    message = "Agent proposal not found."


class InvalidTransitionError(ConflictError):
    code = "invalid_run_transition"
    message = "The run cannot move to that state from its current state."


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"
    message = "That Idempotency-Key was already used for a different request."


class RetryLimitError(ConflictError):
    code = "retry_limit_reached"
    message = "The run has reached its retry limit."


class ToolDeniedError(ForbiddenError):
    """The agent may not use this tool (unknown, not allowlisted, or the caller lacks the permission)."""

    code = "tool_denied"
    message = "The agent is not allowed to use that tool."


class ToolFailedError(UnprocessableError):
    code = "tool_failed"
    message = "The tool failed."


class ProposalDeniedError(ForbiddenError):
    code = "proposal_denied"
    message = "The agent may not propose that action."


class ProposalDecisionError(ForbiddenError):
    code = "proposal_decision_denied"
    message = "You may not decide this proposal."


class ProposalAlreadyDecidedError(ConflictError):
    code = "proposal_already_decided"
    message = "The proposal has already been decided."


class GlobalKillSwitchError(ServiceUnavailableError):
    code = "agents_globally_disabled"
    message = "Agents are switched off for the whole system."


class RunNotCompletedError(ConflictError):
    code = "run_not_completed"
    message = "A proposal can be decided only when the run that made it has completed."


class InvalidAgentInputError(UnprocessableError):
    code = "invalid_agent_input"
    message = "The agent input is not valid."


class InvalidAgentOutputError(Exception):
    """An agent produced a result that does not match its declared output model (the run fails, nothing is returned)."""


class NoAgentCompletedError(UnprocessableError):
    """The orchestrator could not get a result from any agent, so it must not report success."""

    code = "no_agent_completed"
    message = "None of the agents needed for this goal could complete."


class ProposalNotApprovedError(ConflictError):
    code = "agent_proposal_not_approved"
    message = "Only an approved proposal can be executed."


class ProposalExpiredError(ConflictError):
    code = "agent_proposal_expired"
    message = "This approval has expired. Ask for a new approval."


class ProposalAlreadyExecutedError(ConflictError):
    code = "agent_proposal_already_executed"
    message = "This proposal was already executed."


class ProposalNotExecutableError(UnprocessableError):
    code = "agent_proposal_not_executable"
    message = "No executor is registered for this action."


class ProposalExecutionFailedError(UnprocessableError):
    code = "agent_proposal_execution_failed"
    message = "The action could not be carried out. Nothing was changed."

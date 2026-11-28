"""API shapes for the agent runtime. Requests carry NO role, branch-permission or identity claims: the server derives them."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProposableAction(BaseModel):
    key: str
    risk: str
    required_permission: str | None


class AgentInfo(BaseModel):
    key: str
    name: str
    description: str
    version: str
    enabled: bool  # the registry flag
    enabled_for_organization: bool  # the owner's opt-in (no row = false)
    available: bool  # enabled everywhere it must be, and the kill switch is off
    unavailable_reason: str | None
    kill_switch_active: bool
    allowed_tools: list[str]
    data_permissions: list[str]
    proposable_actions: list[ProposableAction]
    orchestrates: list[str]
    input_schema: dict[str, Any] | None


class EnablementWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class EnablementRead(BaseModel):
    agent_key: str
    enabled: bool


class AgentRunCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid"
    )  # an unexpected field (e.g. a claimed role) is rejected, not ignored

    agent_key: str = Field(min_length=1, max_length=60)
    input: dict[str, Any] = Field(default_factory=dict)


class ToolCallRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempt: int
    seq: int
    tool_key: str
    outcome: str
    arguments: dict[str, Any]
    result_summary: dict[str, Any] | None
    error_code: str | None
    created_at: datetime


class LlmCallRead(BaseModel):
    """Metering of one language-model attempt: counts and timings only (no prompt, no answer)."""

    model_config = ConfigDict(from_attributes=True)

    attempt: int
    seq: int
    purpose: str
    provider: str
    model: str
    tier: str
    external: bool
    outcome: str
    error_code: str | None
    prompt_tokens: int
    completion_tokens: int
    ttft_ms: int | None
    total_ms: int
    load_ms: int | None
    fallback_from: str | None
    cost_micro_usd: int | None
    note: str | None
    created_at: datetime


class ProviderStatus(BaseModel):
    provider: str
    external: bool
    configured: bool
    reachable: bool
    models: list[str]


class LlmStatus(BaseModel):
    """Owner-facing gateway status. Never contains a key, a URL or a prompt."""

    enabled: bool
    primary: str
    fallbacks: list[str]
    external_enabled: bool
    customer_data_external_allowed: bool
    keep_alive: str
    kill_switch_active: bool
    providers: list[ProviderStatus]


class WarmupRead(BaseModel):
    provider: str
    model: str
    tier: str
    load_ms: int | None
    total_ms: int


class ProposalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    branch_id: uuid.UUID
    run_id: uuid.UUID
    agent_key: str
    action_key: str
    summary: str
    payload: dict[str, Any]
    required_permission: str | None
    risk: str
    status: str
    requested_by: uuid.UUID
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime


class ProposalExecute(BaseModel):
    """The parameters a person supplies to carry out an approved proposal (validated per action)."""

    model_config = ConfigDict(extra="forbid")

    parameters: dict[str, Any] = Field(default_factory=dict)


class ProposalExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    proposal_id: uuid.UUID
    branch_id: uuid.UUID
    action_key: str
    attempt: int
    status: str
    payload_hash: str
    executed_by: uuid.UUID
    result_type: str | None
    result_id: uuid.UUID | None
    error_code: str | None
    created_at: datetime


class AgentRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    branch_id: uuid.UUID
    parent_run_id: uuid.UUID | None
    agent_key: str
    agent_version: str
    status: str
    requested_by: uuid.UUID
    attempt: int
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    error_code: str | None
    error_message: str | None
    created_at: datetime


class AgentRunRead(AgentRunSummary):
    input: dict[str, Any]
    result: dict[str, Any] | None
    tool_calls: list[ToolCallRead] = Field(default_factory=list)
    llm_calls: list[LlmCallRead] = Field(default_factory=list)
    proposals: list[ProposalRead] = Field(default_factory=list)


class ProposalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)

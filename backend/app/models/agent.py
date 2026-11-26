"""Phase 12 models: agent runs, the tool-call trail and approval proposals. Mirrors migration 0016 (a test compares the two).

The agent REGISTRY (which agent types exist, their version, enabled flag and tool allowlist) lives in code
(app/services/agents/registry.py); these tables only record what happened. Every row is scoped to one organization and
one branch through composite foreign keys. The lifecycle of a run and of a proposal is enforced by database triggers
(see the migration), `agent_tool_calls` is append-only, and approving a proposal only records a human decision.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import APP_SCHEMA, Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._helpers import organization_column, tenant_fk, uuid_column
from app.models.scheduling import profile_column

RUN_STATES = ("pending", "running", "completed", "failed", "cancelled")
TOOL_OUTCOMES = ("succeeded", "denied", "failed")
PROPOSAL_STATES = ("pending", "approved", "rejected")
LLM_OUTCOMES = (
    "succeeded",
    "invalid_output",
    "timeout",
    "unreachable",
    "rate_limited",
    "error",
    "skipped",
)
LLM_PURPOSES = ("plan", "reason", "synthesis", "warmup")
LLM_TIERS = ("default", "quality")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


class AgentRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_agent_runs_org_id"),
        UniqueConstraint("organization_id", "branch_id", "id", name="uq_agent_runs_org_branch_id"),
        UniqueConstraint(
            "organization_id", "requested_by", "idempotency_key", name="uq_agent_runs_requester_key"
        ),
        tenant_fk("branch_id", "branches", "fk_agent_runs_org_branch_id_branches"),
        ForeignKeyConstraint(
            ["organization_id", "branch_id", "parent_run_id"],
            [
                f"{APP_SCHEMA}.agent_runs.organization_id",
                f"{APP_SCHEMA}.agent_runs.branch_id",
                f"{APP_SCHEMA}.agent_runs.id",
            ],
            name="fk_agent_runs_org_branch_parent_run_id_agent_runs",
            ondelete="RESTRICT",
        ),
        Index("ix_agent_runs_parent_run_id", "parent_run_id"),
        CheckConstraint("status IN " + _in(RUN_STATES), name="status"),
        CheckConstraint("attempt BETWEEN 0 AND 5", name="attempt"),
        CheckConstraint("status <> 'running' OR started_at IS NOT NULL", name="running_started"),
        CheckConstraint(
            "(status IN ('completed', 'failed', 'cancelled')) = (completed_at IS NOT NULL)",
            name="completed_at",
        ),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration"),
        CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="failed_error"),
        CheckConstraint("length(idempotency_key) BETWEEN 8 AND 64", name="idempotency_key"),
        Index(
            "ix_agent_runs_organization_id_branch_id_created_at",
            "organization_id",
            "branch_id",
            "created_at",
        ),
        Index("ix_agent_runs_requested_by", "requested_by"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    parent_run_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    agent_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="pending")
    requested_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # Redacted and size-limited by the service; never a password, token or secret.
    input: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(String(500))
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class AgentToolCall(UUIDPrimaryKeyMixin, Base):
    """Append-only: the application role can only SELECT and INSERT, and triggers refuse UPDATE/DELETE/TRUNCATE."""

    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "branch_id", "run_id"],
            [
                f"{APP_SCHEMA}.agent_runs.organization_id",
                f"{APP_SCHEMA}.agent_runs.branch_id",
                f"{APP_SCHEMA}.agent_runs.id",
            ],
            name="fk_agent_tool_calls_org_branch_run_agent_runs",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("run_id", "attempt", "seq", name="uq_agent_tool_calls_attempt_seq"),
        CheckConstraint("outcome IN " + _in(TOOL_OUTCOMES), name="outcome"),
        CheckConstraint("seq >= 1 AND attempt >= 1", name="seq"),
        Index("ix_agent_tool_calls_organization_id_run_id", "organization_id", "run_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_key: Mapped[str] = mapped_column(String(80), nullable=False)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class AgentProposal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An action an agent PROPOSES. Approval records a human decision and executes nothing."""

    __tablename__ = "agent_proposals"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_agent_proposals_org_id"),
        UniqueConstraint("organization_id", "dedupe_key", name="uq_agent_proposals_dedupe"),
        ForeignKeyConstraint(
            ["organization_id", "branch_id", "run_id"],
            [
                f"{APP_SCHEMA}.agent_runs.organization_id",
                f"{APP_SCHEMA}.agent_runs.branch_id",
                f"{APP_SCHEMA}.agent_runs.id",
            ],
            name="fk_agent_proposals_org_branch_run_agent_runs",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN " + _in(PROPOSAL_STATES), name="status"),
        CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL AND decided_at IS NULL)", name="decision"
        ),
        CheckConstraint(
            "risk = 'advisory' OR decided_by IS NULL OR decided_by <> requested_by",
            name="self_decision",
        ),
        CheckConstraint("risk IN ('advisory', 'consequential')", name="risk"),
        CheckConstraint("length(btrim(summary)) > 0", name="summary"),
        Index(
            "ix_agent_proposals_organization_id_branch_id_status",
            "organization_id",
            "branch_id",
            "status",
        ),
        Index("ix_agent_proposals_run_id", "run_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    action_key: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    required_permission: Mapped[str | None] = mapped_column(String(80))
    risk: Mapped[str] = mapped_column(String(14), nullable=False, server_default="consequential")
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="pending")
    requested_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    decided_by: Mapped[uuid.UUID | None] = profile_column()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(500))


class AgentOrganizationSetting(TimestampMixin, Base):
    """Per-organization opt-in. NO ROW means the agent is DISABLED for that organization."""

    __tablename__ = "agent_organization_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(f"{APP_SCHEMA}.organizations.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    agent_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    updated_by: Mapped[uuid.UUID | None] = profile_column()


class LlmUsage(UUIDPrimaryKeyMixin, Base):
    """Append-only metering of each language-model call (migration 0018). Stores NO prompt and NO answer text."""

    __tablename__ = "llm_usage"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "branch_id", "run_id"],
            [
                f"{APP_SCHEMA}.agent_runs.organization_id",
                f"{APP_SCHEMA}.agent_runs.branch_id",
                f"{APP_SCHEMA}.agent_runs.id",
            ],
            name="fk_llm_usage_org_branch_run_agent_runs",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("run_id", "attempt", "seq", name="uq_llm_usage_attempt_seq"),
        CheckConstraint("outcome IN " + _in(LLM_OUTCOMES), name="outcome"),
        CheckConstraint("purpose IN " + _in(LLM_PURPOSES), name="purpose"),
        CheckConstraint("tier IN " + _in(LLM_TIERS), name="tier"),
        CheckConstraint("seq >= 1 AND attempt >= 1", name="seq"),
        CheckConstraint(
            "prompt_tokens >= 0 AND completion_tokens >= 0 AND total_ms >= 0 "
            "AND (ttft_ms IS NULL OR ttft_ms >= 0) AND (load_ms IS NULL OR load_ms >= 0) "
            "AND (cost_micro_usd IS NULL OR cost_micro_usd >= 0)",
            name="counts",
        ),
        Index("ix_llm_usage_organization_id_created_at", "organization_id", "created_at"),
        Index("ix_llm_usage_run_id", "run_id"),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    run_id: Mapped[uuid.UUID] = uuid_column()
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_key: Mapped[str] = mapped_column(String(60), nullable=False)
    purpose: Mapped[str] = mapped_column(String(12), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    tier: Mapped[str] = mapped_column(String(10), nullable=False)
    external: Mapped[bool] = mapped_column(Boolean, nullable=False)
    outcome: Mapped[str] = mapped_column(String(14), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(60))
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    ttft_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    load_ms: Mapped[int | None] = mapped_column(Integer)
    fallback_from: Mapped[str | None] = mapped_column(String(20))
    cost_micro_usd: Mapped[int | None] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class AgentProposalExecution(UUIDPrimaryKeyMixin, Base):
    """Append-only record of one attempt to carry out an approved proposal (migration 0019).

    At most one `succeeded` row per proposal (partial unique index). Failed attempts stay visible and may be retried.
    """

    __tablename__ = "agent_proposal_executions"
    __table_args__ = (
        UniqueConstraint("proposal_id", "attempt", name="uq_agent_proposal_executions_attempt"),
        Index(
            "uq_agent_proposal_executions_one_success",
            "proposal_id",
            unique=True,
            postgresql_where=text("status = 'succeeded'"),
        ),
        Index(
            "ix_agent_proposal_executions_organization_id_branch_id", "organization_id", "branch_id"
        ),
        CheckConstraint("status IN ('succeeded', 'failed')", name="status"),
        CheckConstraint("attempt >= 1", name="attempt"),
        ForeignKeyConstraint(
            ["organization_id", "proposal_id"],
            [f"{APP_SCHEMA}.agent_proposals.organization_id", f"{APP_SCHEMA}.agent_proposals.id"],
            name="fk_agent_proposal_executions_org_proposal",
            ondelete="RESTRICT",
        ),
    )

    organization_id: Mapped[uuid.UUID] = organization_column()
    branch_id: Mapped[uuid.UUID] = uuid_column()
    proposal_id: Mapped[uuid.UUID] = uuid_column()
    action_key: Mapped[str] = mapped_column(String(80), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    payload_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    executed_by: Mapped[uuid.UUID] = profile_column(nullable=False)  # type: ignore[assignment]
    result_type: Mapped[str | None] = mapped_column(String(40))
    result_id: Mapped[uuid.UUID | None] = uuid_column(nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

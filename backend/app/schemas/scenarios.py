"""Stage 10 schemas: scenario cases, their per-agent steps and proposals."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ChildRun(BaseModel):
    agent_key: str
    status: str
    run_id: uuid.UUID
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_code: str | None = None
    case_reasoning: dict[str, Any] | None = (
        None  # the model's ranking, explanation and drafts (code decided the facts)
    )


class StepRead(BaseModel):
    position: int
    agent_key: str
    reason: str
    status: str
    run_id: uuid.UUID | None
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str | None
    children: list[ChildRun]


class CaseProposal(BaseModel):
    id: uuid.UUID
    action_key: str
    summary: str
    status: str
    agent_key: str


class CaseSummary(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    scenario: str
    title: str
    status: str
    detected_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentKpis(BaseModel):
    """Measured from the database for the branches the caller may see (a rate with nothing behind it is null)."""

    cases: dict[str, Any]
    proposals: dict[str, Any]
    timing: dict[str, Any]
    routing: dict[str, Any]
    safety: dict[str, Any]
    model: dict[str, Any]


class CaseDetail(CaseSummary):
    findings: dict[str, Any]  # computed by code before any agent ran
    steps: list[StepRead]
    proposals: list[CaseProposal]
    oversight: dict[str, Any] | None = (
        None  # the Orchestrator's routing, conflicts, escalations and trace
    )

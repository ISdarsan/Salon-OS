"""Shared building blocks for the business agents: evidence, freshness, confidence and graceful tool failure.

Rules every agent follows (see PHASE12_DESIGN.md):
  * only registered, allowlisted, permission-checked tools are used (via `AgentRuntime.call_tool`)
  * a tool that is denied or fails becomes a stated LIMITATION; it never becomes an invented number
  * nothing is guessed: a missing threshold, lead time or schedule is reported as missing
  * output is bounded (top-N lists) so a run result stays small
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.agents.errors import ToolDeniedError, ToolFailedError
from app.services.agents.runtime import AgentRuntime

Confidence = Literal["high", "medium", "low", "insufficient_data"]
MAX_ITEMS = 25


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Freshness(Strict):
    """When the data was read and what period it covers: an answer is only as current as this."""

    data_read_at: datetime
    window_start: datetime | None = None
    window_end: datetime | None = None
    note: str | None = None


class Limitation(Strict):
    code: str
    message: str


class ValidationIssue(Strict):
    """Something the model said that the code did not accept (and what was done about it)."""

    code: str
    ref: str | None = None
    detail: str = ""


class ItemAnalysis(Strict):
    """The model's judgement of one code-computed candidate, after validation against the facts."""

    priority: Literal["high", "medium", "low"]
    note: str
    uncertainty: str = ""
    confidence: Confidence
    propose: bool = False
    source: Literal["model", "code"] = (
        "model"  # "code" = the model's text was rejected or missing; baseline shown
    )
    draft: str | None = None


class ReasoningMeta(Strict):
    """Proof of how this result was produced: whether a model was called, which one, how long it took."""

    mode: Literal["llm", "skipped_no_candidates"]
    provider: str | None = None
    model: str | None = None
    tier: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    ttft_ms: int | None = None
    total_ms: int = 0
    load_ms: int | None = None
    calls: int = 0
    fallback_used: bool = False
    tool_plan: list[str] | None = None
    summary_source: Literal["model", "code"] = "code"
    candidates_reasoned: int = 0
    candidates_total: int = 0
    issues: list[ValidationIssue] = Field(default_factory=list)


class AgentReport(Strict):
    """Fields every business agent returns."""

    agent: str
    branch_id: str
    summary: str
    limitations: list[Limitation] = Field(default_factory=list)
    freshness: Freshness
    status: Literal["ok", "partial", "no_data"] = "ok"
    # How this result was produced (a model call, or none because there was nothing to judge). Never absent.
    reasoning: ReasoningMeta = Field(
        default_factory=lambda: ReasoningMeta(mode="skipped_no_candidates")
    )
    # Scenario cases only: the model's ranking, explanation and drafts for the case (see case_reasoning.py)
    case_reasoning: dict[str, Any] | None = None


def now() -> datetime:
    return datetime.now(UTC)


def dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def tool_or_limitation(
    rt: AgentRuntime,
    tool_key: str,
    arguments: dict[str, Any],
    limitations: list[Limitation],
) -> dict[str, Any] | None:
    """Call a tool; a denial or failure is recorded as a limitation and the agent carries on with what it has."""
    try:
        return rt.call_tool(tool_key, arguments)
    except ToolDeniedError:
        limitations.append(
            Limitation(
                code="tool_denied",
                message=f"{tool_key} was not available to you at this branch, so that part is missing.",
            )
        )
    except ToolFailedError:
        limitations.append(
            Limitation(
                code="tool_failed",
                message=f"{tool_key} failed; that part of the analysis is missing.",
            )
        )
    return None


def limit_items(items: list[Any], cap: int = MAX_ITEMS) -> tuple[list[Any], bool]:
    return items[:cap], len(items) > cap

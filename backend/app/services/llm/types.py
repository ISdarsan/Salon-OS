"""Request/response shapes shared by the gateway and every provider adapter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

Tier = Literal["default", "quality"]
# What the prompt contains. External (hosted) providers only ever receive "none" unless the owner's privacy decision
# explicitly allows more: "personal" = staff/employee data, "customer" = anything about a customer.
Sensitivity = Literal["none", "personal", "customer"]
Purpose = Literal["plan", "reason", "synthesis", "warmup"]
Outcome = Literal[
    "succeeded", "invalid_output", "timeout", "unreachable", "rate_limited", "error", "skipped"
]


@dataclass(frozen=True)
class LLMRequest:
    agent_key: str
    purpose: Purpose
    system: str
    user: str
    schema: dict[str, Any]  # a fully inlined JSON schema (see schema.inline_schema)
    max_output_tokens: int = 400
    tier: Tier = "default"
    sensitivity: Sensitivity = "none"
    temperature: float = 0.0


@dataclass(frozen=True)
class ProviderResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    ttft_ms: int | None
    total_ms: int
    load_ms: int | None = None


@dataclass(frozen=True)
class Attempt:
    """One provider call (including failed ones): this is what is metered and audited."""

    provider: str
    model: str
    tier: Tier
    purpose: Purpose
    external: bool
    outcome: Outcome
    error_code: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    ttft_ms: int | None = None
    total_ms: int = 0
    load_ms: int | None = None
    fallback_from: str | None = None
    cost_micro_usd: int | None = None
    note: str | None = None  # e.g. quality tier downgraded because of low RAM


@dataclass(frozen=True)
class GatewayResult:
    parsed: BaseModel
    provider: str
    model: str
    tier: Tier
    attempts: list[Attempt] = field(default_factory=list)
    final: ProviderResult | None = None


ChunkCallback = Callable[[str], None]

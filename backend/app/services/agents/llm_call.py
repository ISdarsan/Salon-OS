"""`rt.llm`: how an agent reaches a language model.

An agent never sees a provider, a URL or a key. It hands this object a system prompt, a user message (built from
code-fetched, permission-scoped facts) and a pydantic model for the answer; the gateway does routing, privacy,
limits, retries, fallback and validation. Every provider attempt, including failed ones, is metered into
`llm_usage` (counts and timings only: no prompt, no answer) under the run that made it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models import AgentRun, LlmUsage
from app.services.llm.errors import LLMInvalidOutputError, LLMUnavailableError
from app.services.llm.gateway import get_gateway
from app.services.llm.schema import inline_schema
from app.services.llm.types import Attempt, LLMRequest, Purpose, Sensitivity, Tier

logger = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)


@dataclass(frozen=True)
class LLMOutcome[T: BaseModel]:
    parsed: T
    provider: str
    model: str
    tier: str
    prompt_tokens: int
    completion_tokens: int
    ttft_ms: int | None
    total_ms: int
    load_ms: int | None
    attempts: int
    fallback_used: bool


class RuntimeLLM:
    def __init__(self, session: Session, run: AgentRun, agent_key: str) -> None:
        self._session = session
        self._run = run
        self._agent_key = agent_key
        self._seq = 0

    def complete(
        self,
        *,
        purpose: Purpose,
        system: str,
        user: str,
        model: type[M],
        tier: Tier = "default",
        sensitivity: Sensitivity = "none",
        max_output_tokens: int = 400,
    ) -> LLMOutcome[M]:
        request = LLMRequest(
            agent_key=self._agent_key,
            purpose=purpose,
            system=system,
            user=user,
            schema=inline_schema(model),
            max_output_tokens=max_output_tokens,
            tier=tier,
            sensitivity=sensitivity,
        )
        try:
            result = get_gateway().complete(request, model)
        except (LLMUnavailableError, LLMInvalidOutputError) as exc:
            self._meter(exc.attempts)  # a failed call is still a call: it is metered
            raise
        self._meter(result.attempts)
        final = result.final
        assert final is not None  # noqa: S101 - a successful result always carries the provider answer
        parsed = result.parsed
        assert isinstance(parsed, model)  # noqa: S101
        return LLMOutcome(
            parsed=parsed,
            provider=result.provider,
            model=result.model,
            tier=result.tier,
            prompt_tokens=sum(a.prompt_tokens for a in result.attempts),
            completion_tokens=sum(a.completion_tokens for a in result.attempts),
            ttft_ms=final.ttft_ms,
            total_ms=sum(a.total_ms for a in result.attempts),
            load_ms=final.load_ms,
            attempts=len(result.attempts),
            fallback_used=any(a.fallback_from for a in result.attempts),
        )

    def _meter(self, attempts: list[Attempt]) -> None:
        for a in attempts:
            self._seq += 1
            try:
                with self._session.begin_nested():
                    self._session.add(
                        LlmUsage(
                            organization_id=self._run.organization_id,
                            branch_id=self._run.branch_id,
                            run_id=self._run.id,
                            attempt=self._run.attempt,
                            seq=self._seq,
                            agent_key=self._agent_key[:60],
                            purpose=a.purpose,
                            provider=a.provider[:20],
                            model=(a.model or "-")[:120],
                            tier=a.tier,
                            external=a.external,
                            outcome=a.outcome,
                            error_code=a.error_code,
                            prompt_tokens=a.prompt_tokens,
                            completion_tokens=a.completion_tokens,
                            ttft_ms=a.ttft_ms,
                            total_ms=a.total_ms,
                            load_ms=a.load_ms,
                            fallback_from=a.fallback_from,
                            cost_micro_usd=a.cost_micro_usd,
                            note=(a.note or None) and a.note[:200],
                        )
                    )
            except Exception:  # metering must never take a run down; the failure itself is logged
                logger.exception("could not record llm usage for run %s", self._run.id)

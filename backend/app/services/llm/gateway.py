"""The LLM gateway: the ONLY way agent code reaches a model.

Every call goes through the same controls, so no agent can skip them:
  * kill switch and `llm_enabled` are checked before anything is sent
  * routing: provider and tier per agent, ordered fallbacks, discovered (not assumed) local models
  * privacy: a hosted provider never receives a prompt unless external use is enabled, and never one that contains
    customer/personal data unless the owner's privacy decision allows it (default: not allowed)
  * concurrency: local models one call at a time, hosted providers a small bounded number
  * RAM guard for the opt-in quality tier (and a single resident local model)
  * a total timeout per call, bounded retries for transient failures, fallback to the next provider
  * structured output: the answer must parse into the caller's pydantic model; one repair attempt, then failure
  * every attempt (including failed ones) is returned for metering; prompts and answers are never stored here
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.services.llm import sysinfo
from app.services.llm.errors import (
    LLMBlockedError,
    LLMDisabledError,
    LLMInvalidOutputError,
    LLMUnavailableError,
    ProviderError,
)
from app.services.llm.providers.base import LLMProvider
from app.services.llm.providers.gemini import GeminiProvider
from app.services.llm.providers.ollama import OllamaProvider
from app.services.llm.providers.openai_compat import LMStudioProvider
from app.services.llm.schema import inline_schema
from app.services.llm.types import (
    Attempt,
    ChunkCallback,
    GatewayResult,
    LLMRequest,
    Outcome,
    ProviderResult,
    Tier,
)

logger = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)

_OUTCOME_OF_CODE: dict[str, Outcome] = {
    "provider_timeout": "timeout",
    "provider_unreachable": "unreachable",
    "rate_limited": "rate_limited",
}


class LLMGateway:
    def __init__(
        self,
        settings: Settings,
        providers: dict[str, LLMProvider],
        *,
        sleep: Callable[[float], None] = time.sleep,
        free_ram: Callable[[], float | None] = sysinfo.free_ram_gb,
        kill_switch: Callable[[], bool] | None = None,
    ) -> None:
        self._s = settings
        self._providers = providers
        self._sleep = sleep
        self._free_ram = free_ram
        self._kill_switch = kill_switch
        self._slots = {
            False: threading.BoundedSemaphore(settings.llm_local_concurrency),
            True: threading.BoundedSemaphore(settings.llm_hosted_concurrency),
        }

    # ------------------------------------------------------------------ routing
    def _killed(self) -> bool:
        if self._kill_switch is not None:
            return self._kill_switch()
        from app.services.agents import availability  # late: the kill switch has one definition

        return availability.kill_switch_on()

    def _order(self, request: LLMRequest) -> tuple[list[str], list[str]]:
        """(provider names to try, names skipped by policy)."""
        route = self._s.llm_agent_routes.get(request.agent_key, {})
        names = [route.get("provider") or self._s.llm_primary_provider]
        names += [n.strip() for n in self._s.llm_fallback_providers.split(",") if n.strip()]
        ordered: list[str] = []
        skipped: list[str] = []
        for name in dict.fromkeys(names):
            provider = self._providers.get(name)
            if provider is None or not provider.is_configured():
                continue
            if provider.external and not self._external_allowed(request):
                skipped.append(name)
                continue
            ordered.append(name)
        return ordered, skipped

    def _external_allowed(self, request: LLMRequest) -> bool:
        if not self._s.llm_external_enabled:
            return False
        return request.sensitivity == "none" or self._s.llm_allow_customer_data_external

    def _tier(self, request: LLMRequest) -> Tier:
        forced = self._s.llm_agent_routes.get(request.agent_key, {}).get("tier")
        return "quality" if forced == "quality" else request.tier

    # ------------------------------------------------------------------ public API
    def complete(
        self,
        request: LLMRequest,
        model: type[M],
        *,
        on_chunk: ChunkCallback | None = None,
    ) -> GatewayResult:
        """One validated model answer, or an AppError. Never returns unvalidated text."""
        if not self._s.llm_enabled:
            raise LLMDisabledError()
        if self._killed():
            raise LLMDisabledError("Agents are switched off for the whole system.")
        order, skipped = self._order(request)
        if not order:
            raise LLMBlockedError() if skipped else LLMUnavailableError()
        attempts: list[Attempt] = []
        previous: str | None = None
        for name in order:
            try:
                parsed, final, model_id, tier = self._call_provider(
                    self._providers[name], request, model, attempts, previous, on_chunk
                )
            except ProviderError:
                previous = name
                continue
            return GatewayResult(parsed, name, model_id, tier, attempts, final)
        # everything failed: report the most specific truth
        if any(a.outcome == "invalid_output" for a in attempts):
            raise LLMInvalidOutputError(attempts=attempts)
        raise LLMUnavailableError(attempts=attempts)

    def complete_many(
        self, requests: list[tuple[LLMRequest, type[BaseModel]]]
    ) -> list[GatewayResult | Exception]:
        """Independent calls, bounded by the provider concurrency limits (local: one at a time; hosted: up to 2)."""
        workers = max(self._s.llm_local_concurrency, self._s.llm_hosted_concurrency)

        def one(item: tuple[LLMRequest, type[BaseModel]]) -> GatewayResult | Exception:
            try:
                return self.complete(item[0], item[1])
            except Exception as exc:
                return exc

        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(one, requests))

    def describe(self) -> dict[str, Any]:
        """Status for the owner screen. Never contains a key, URL credential or prompt."""
        out: list[dict[str, Any]] = []
        for name, provider in self._providers.items():
            entry: dict[str, Any] = {
                "provider": name,
                "external": provider.external,
                "configured": provider.is_configured(),
                "reachable": False,
                "models": [],
            }
            if provider.is_configured():
                try:
                    entry["models"] = provider.list_models()
                    entry["reachable"] = True
                except Exception:
                    entry["reachable"] = False
            out.append(entry)
        return {
            "enabled": self._s.llm_enabled,
            "primary": self._s.llm_primary_provider,
            "fallbacks": [
                n.strip() for n in self._s.llm_fallback_providers.split(",") if n.strip()
            ],
            "external_enabled": self._s.llm_external_enabled,
            "customer_data_external_allowed": self._s.llm_allow_customer_data_external,
            "keep_alive": self._s.ollama_keep_alive,
            "providers": out,
        }

    def warmup(self, tier: Tier = "default") -> dict[str, Any]:
        """Explicit model load (never run automatically): one tiny call whose timings show the cold start."""

        class _Ping(BaseModel):
            ok: bool

        request = LLMRequest(
            agent_key="warmup",
            purpose="warmup",
            system="Reply with JSON only.",
            user='Return {"ok": true}.',
            schema=inline_schema(_Ping),
            max_output_tokens=16,
            tier=tier,
        )
        result = self.complete(request, _Ping)
        final = result.final
        return {
            "provider": result.provider,
            "model": result.model,
            "tier": result.tier,
            "load_ms": final.load_ms if final else None,
            "total_ms": final.total_ms if final else 0,
        }

    def unload_local(self) -> None:
        for provider in self._providers.values():
            if not provider.external:
                provider.unload(None)

    # ------------------------------------------------------------------ one provider
    def _call_provider(
        self,
        provider: LLMProvider,
        request: LLMRequest,
        model_cls: type[M],
        attempts: list[Attempt],
        fallback_from: str | None,
        on_chunk: ChunkCallback | None,
    ) -> tuple[M, ProviderResult, str, Tier]:
        tier = self._tier(request)
        note: str | None = None
        try:
            model_id = provider.resolve_model(tier)
            if not provider.external:
                provider.prepare(model_id)
                if tier == "quality":
                    free = self._free_ram()
                    if free is not None and free < self._s.llm_min_free_ram_gb:
                        # protect the machine: use the default tier instead and say so
                        tier = "default"
                        note = f"quality tier skipped: {free:.1f} GB free RAM is below {self._s.llm_min_free_ram_gb:.1f} GB"
                        model_id = provider.resolve_model(tier)
                        provider.prepare(model_id)
        except ProviderError as exc:
            attempts.append(
                self._attempt(provider, "", tier, request, "error", exc.code, fallback_from)
            )
            raise
        slot = self._slots[provider.external]
        if not slot.acquire(timeout=self._s.llm_queue_timeout_s):
            attempts.append(
                self._attempt(
                    provider, model_id, tier, request, "skipped", "queue_timeout", fallback_from
                )
            )
            raise ProviderError("queue_timeout")
        try:
            return self._with_retries(
                provider,
                model_id,
                tier,
                request,
                model_cls,
                attempts,
                fallback_from,
                note,
                on_chunk,
            )
        finally:
            slot.release()

    def _with_retries(
        self,
        provider: LLMProvider,
        model_id: str,
        tier: Tier,
        request: LLMRequest,
        model_cls: type[M],
        attempts: list[Attempt],
        fallback_from: str | None,
        note: str | None,
        on_chunk: ChunkCallback | None,
    ) -> tuple[M, ProviderResult, str, Tier]:
        repaired = False
        user = request.user
        transient_left = self._s.llm_max_retries
        delay = 0.5
        while True:
            call = request if user == request.user else _with_user(request, user)
            try:
                result = provider.generate(
                    model_id,
                    call,
                    timeout_s=self._s.llm_timeout_s,
                    keep_alive=self._s.ollama_keep_alive if provider.name == "ollama" else None,
                    on_chunk=on_chunk,
                )
            except ProviderError as exc:
                outcome = _OUTCOME_OF_CODE.get(exc.code, "error")
                attempts.append(
                    self._attempt(
                        provider,
                        model_id,
                        tier,
                        request,
                        outcome,
                        exc.code,
                        fallback_from,
                        note=note,
                    )
                )
                will_retry = exc.retryable and transient_left > 0
                logger.warning(
                    "llm provider call failed",
                    extra={
                        "provider": provider.name,
                        "model": model_id,
                        "error_code": exc.code,
                        "retryable": exc.retryable,
                        "will_retry": will_retry,
                        "retries_left": transient_left,
                        "fallback_from": fallback_from,
                    },
                )
                if will_retry:
                    transient_left -= 1
                    self._sleep(delay)
                    delay *= 2
                    continue
                raise
            try:
                parsed = model_cls.model_validate_json(result.text)
            except ValidationError as exc:
                attempts.append(
                    self._attempt(
                        provider,
                        model_id,
                        tier,
                        request,
                        "invalid_output",
                        "invalid_output",
                        fallback_from,
                        result,
                        note,
                    )
                )
                if not repaired:
                    repaired = True
                    user = (
                        request.user
                        + "\n\nYour previous answer was not valid for the required JSON schema ("
                        + "; ".join(
                            f"{'.'.join(str(p) for p in e['loc'])}: {e['type']}"
                            for e in exc.errors()[:4]
                        )
                        + "). Answer again with ONLY valid JSON for the schema."
                    )
                    continue
                raise ProviderError("invalid_output") from None
            attempts.append(
                self._attempt(
                    provider,
                    model_id,
                    tier,
                    request,
                    "succeeded",
                    None,
                    fallback_from,
                    result,
                    note,
                )
            )
            return parsed, result, model_id, tier

    def _attempt(
        self,
        provider: LLMProvider,
        model_id: str,
        tier: Tier,
        request: LLMRequest,
        outcome: Outcome,
        error_code: str | None,
        fallback_from: str | None,
        result: ProviderResult | None = None,
        note: str | None = None,
    ) -> Attempt:
        cost: int | None = None
        if (
            result is not None
            and provider.external
            and self._s.llm_price_input_usd_per_mtok is not None
            and self._s.llm_price_output_usd_per_mtok is not None
        ):
            cost = round(
                result.prompt_tokens * self._s.llm_price_input_usd_per_mtok
                + result.completion_tokens * self._s.llm_price_output_usd_per_mtok
            )  # tokens x (USD / 1e6 tokens) x 1e6 micro-USD = tokens x price
        return Attempt(
            provider=provider.name,
            model=model_id,
            tier=tier,
            purpose=request.purpose,
            external=provider.external,
            outcome=outcome,
            error_code=error_code,
            prompt_tokens=result.prompt_tokens if result else 0,
            completion_tokens=result.completion_tokens if result else 0,
            ttft_ms=result.ttft_ms if result else None,
            total_ms=result.total_ms if result else 0,
            load_ms=result.load_ms if result else None,
            fallback_from=fallback_from,
            cost_micro_usd=cost,
            note=note,
        )


def _with_user(request: LLMRequest, user: str) -> LLMRequest:
    return LLMRequest(
        agent_key=request.agent_key,
        purpose=request.purpose,
        system=request.system,
        user=user,
        schema=request.schema,
        max_output_tokens=request.max_output_tokens,
        tier=request.tier,
        sensitivity=request.sensitivity,
        temperature=request.temperature,
    )


# ---------------------------------------------------------------------------------------------- construction
def build_gateway(settings: Settings | None = None) -> LLMGateway:
    s = settings or get_settings()
    providers: dict[str, LLMProvider] = {
        "ollama": OllamaProvider(
            s.ollama_base_url,
            model=s.ollama_model,
            quality_model=s.ollama_quality_model,
            num_ctx=s.ollama_num_ctx,
            default_keep_alive=s.ollama_keep_alive,
        ),
        "gemini": GeminiProvider(
            s.gemini_api_key.get_secret_value() if s.gemini_api_key else None,
            model=s.gemini_model,
            quality_model=s.gemini_quality_model,
            base_url=s.gemini_base_url,
        ),
        "lmstudio": LMStudioProvider(s.lmstudio_base_url, model=s.lmstudio_model),
    }
    return LLMGateway(s, providers)


_gateway: LLMGateway | None = None
_lock = threading.Lock()


def get_gateway() -> LLMGateway:
    global _gateway  # noqa: PLW0603
    with _lock:
        if _gateway is None:
            _gateway = build_gateway()
        return _gateway


def set_gateway(gateway: LLMGateway | None) -> None:
    """Tests (and the app factory, if ever needed) replace the process-wide gateway."""
    global _gateway  # noqa: PLW0603
    with _lock:
        _gateway = gateway

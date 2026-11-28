"""Ollama (local). Streams /api/chat with a JSON-schema `format`, discovers installed models, never pulls a model,
and keeps ONE model resident: before a call it unloads any other (the OLLAMA_MAX_LOADED_MODELS=1 rule, enforced here
too because that setting belongs to the Ollama server, not to this app)."""

from __future__ import annotations

import json
import time
from typing import Any

from app.services.llm.errors import ProviderError
from app.services.llm.providers.base import http_json, stream_lines
from app.services.llm.types import ChunkCallback, LLMRequest, ProviderResult, Tier


class OllamaProvider:
    name = "ollama"
    external = False

    def __init__(
        self,
        base_url: str,
        *,
        model: str,
        quality_model: str,
        num_ctx: int = 4096,
        default_keep_alive: str = "10m",
    ) -> None:
        self._base = base_url.rstrip("/")
        self._model = model
        self._quality_model = quality_model
        self._num_ctx = num_ctx
        self._keep_alive = default_keep_alive
        self._installed_cache: tuple[float, list[str]] | None = None

    # ------------------------------------------------------------------ discovery
    def is_configured(self) -> bool:
        return bool(self._base and self._model)

    def list_models(self) -> list[str]:
        payload = http_json("GET", f"{self._base}/api/tags", timeout_s=5)
        return sorted(str(m["name"]) for m in (payload or {}).get("models", []))

    def _installed(self) -> list[str]:
        now = time.monotonic()
        if self._installed_cache is None or now - self._installed_cache[0] > 30:
            self._installed_cache = (now, self.list_models())
        return self._installed_cache[1]

    def resolve_model(self, tier: Tier) -> str:
        wanted = self._quality_model if tier == "quality" else self._model
        if not wanted:
            raise ProviderError("model_not_configured")
        installed = self._installed()
        # accept "gemma3:4b" and "gemma3" (Ollama's implicit :latest); never download anything
        if wanted in installed or any(
            m.split(":")[0] == wanted and m.endswith(":latest") for m in installed
        ):
            return wanted
        raise ProviderError("model_not_installed", detail=f"{wanted} is not installed")

    # ------------------------------------------------------------------ residency
    def loaded(self) -> list[str]:
        try:
            payload = http_json("GET", f"{self._base}/api/ps", timeout_s=5)
        except ProviderError:
            return []
        return [str(m["name"]) for m in (payload or {}).get("models", [])]

    def prepare(self, model: str) -> None:
        """Make `model` the only resident model (cheap: one status call, plus an unload only if another is loaded)."""
        for other in self.loaded():
            if other != model and other.split(":")[0] != model:
                self.unload(other)

    def unload(self, model: str | None = None) -> None:
        for name in [model] if model else self.loaded():
            if name:
                http_json(
                    "POST",
                    f"{self._base}/api/generate",
                    body={"model": name, "keep_alive": 0},
                    timeout_s=30,
                )

    # ------------------------------------------------------------------ generation
    def generate(
        self,
        model: str,
        request: LLMRequest,
        *,
        timeout_s: float,
        keep_alive: str | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> ProviderResult:
        body: dict[str, Any] = {
            "model": model,
            "stream": True,
            "format": request.schema,
            "think": False,
            "keep_alive": keep_alive if keep_alive is not None else self._keep_alive,
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_output_tokens,
                "num_ctx": self._num_ctx,
            },
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        started = time.perf_counter()
        first: float | None = None
        parts: list[str] = []
        final: dict[str, Any] = {}
        for line in stream_lines(f"{self._base}/api/chat", body=body, timeout_s=timeout_s):
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
            except ValueError:
                raise ProviderError("provider_bad_response", retryable=True) from None
            if chunk.get("error"):
                raise ProviderError(
                    "provider_error", retryable=False, detail=str(chunk["error"])[:120]
                )
            piece = str(chunk.get("message", {}).get("content", ""))
            if piece:
                if first is None:
                    first = time.perf_counter() - started
                parts.append(piece)
                if on_chunk is not None:
                    on_chunk(piece)
            if chunk.get("done"):
                final = chunk
        if not final:
            raise ProviderError("provider_bad_response", retryable=True)
        return ProviderResult(
            text="".join(parts),
            prompt_tokens=int(final.get("prompt_eval_count") or 0),
            completion_tokens=int(final.get("eval_count") or 0),
            ttft_ms=None if first is None else int(first * 1000),
            total_ms=int((time.perf_counter() - started) * 1000),
            load_ms=int((final.get("load_duration") or 0) / 1e6),
        )

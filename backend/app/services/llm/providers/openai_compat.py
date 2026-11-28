"""OpenAI-compatible local endpoint (LM Studio's server). Optional: it is only used when configured, and it is
mock-tested here because LM Studio is not installed on the development machine."""

from __future__ import annotations

import json
import time
from typing import Any

from app.services.llm.errors import ProviderError
from app.services.llm.providers.base import http_json, stream_lines
from app.services.llm.types import ChunkCallback, LLMRequest, ProviderResult, Tier


class LMStudioProvider:
    name = "lmstudio"
    external = False

    def __init__(self, base_url: str, *, model: str = "") -> None:
        self._base = base_url.rstrip("/")  # e.g. http://127.0.0.1:1234/v1
        self._model = model

    def is_configured(self) -> bool:
        return bool(self._base)

    def list_models(self) -> list[str]:
        payload = http_json("GET", f"{self._base}/models", timeout_s=5)
        return sorted(str(m["id"]) for m in (payload or {}).get("data", []))

    def resolve_model(self, tier: Tier) -> str:
        installed = self.list_models()
        if not installed:
            raise ProviderError("model_not_installed", detail="no model is loaded in the server")
        if self._model:
            if self._model not in installed:
                raise ProviderError("model_not_installed", detail=f"{self._model} is not available")
            return self._model
        return installed[0]  # discovered, not assumed

    def prepare(self, model: str) -> None:
        return None

    def unload(self, model: str | None = None) -> None:
        return None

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
            "stream_options": {"include_usage": True},
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": request.schema},
            },
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        started = time.perf_counter()
        first: float | None = None
        parts: list[str] = []
        prompt_tokens = completion_tokens = 0
        for raw in stream_lines(f"{self._base}/chat/completions", body=body, timeout_s=timeout_s):
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except ValueError:
                raise ProviderError("provider_bad_response", retryable=True) from None
            usage = chunk.get("usage")
            if usage:
                prompt_tokens = int(usage.get("prompt_tokens") or 0)
                completion_tokens = int(usage.get("completion_tokens") or 0)
            for choice in chunk.get("choices", []):
                piece = str((choice.get("delta") or {}).get("content") or "")
                if piece:
                    if first is None:
                        first = time.perf_counter() - started
                    parts.append(piece)
                    if on_chunk is not None:
                        on_chunk(piece)
        if not parts:
            raise ProviderError("provider_bad_response", retryable=True)
        return ProviderResult(
            text="".join(parts),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            ttft_ms=None if first is None else int(first * 1000),
            total_ms=int((time.perf_counter() - started) * 1000),
        )

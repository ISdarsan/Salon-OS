"""Gemini API (hosted, optional). The key is read from server-side settings only and sent in a header, never in a URL,
a log line, an error message or a response. This adapter is mock-tested: it has not been run against the real API."""

from __future__ import annotations

import json
import time
from typing import Any

from app.services.llm.errors import ProviderError
from app.services.llm.providers.base import http_json, stream_lines
from app.services.llm.schema import to_gemini_schema
from app.services.llm.types import ChunkCallback, LLMRequest, ProviderResult, Tier


class GeminiProvider:
    name = "gemini"
    external = True

    def __init__(
        self,
        api_key: str | None,
        *,
        model: str,
        quality_model: str = "",
        base_url: str = "https://generativelanguage.googleapis.com",
    ) -> None:
        self._key = api_key or ""
        self._model = model
        self._quality_model = quality_model
        self._base = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key}

    def is_configured(self) -> bool:
        return bool(self._key and self._model)

    def resolve_model(self, tier: Tier) -> str:
        wanted = (self._quality_model or self._model) if tier == "quality" else self._model
        if not wanted:
            raise ProviderError("model_not_configured")
        return wanted

    def list_models(self) -> list[str]:
        if not self._key:
            return []
        payload = http_json(
            "GET", f"{self._base}/v1beta/models", headers=self._headers(), timeout_s=10
        )
        return sorted(
            str(m["name"]).removeprefix("models/") for m in (payload or {}).get("models", [])
        )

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
        if not self._key:
            raise ProviderError("provider_not_configured")
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [{"role": "user", "parts": [{"text": request.user}]}],
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_output_tokens,
                "responseMimeType": "application/json",
                "responseSchema": to_gemini_schema(request.schema),
            },
        }
        url = f"{self._base}/v1beta/models/{model}:streamGenerateContent?alt=sse"
        started = time.perf_counter()
        first: float | None = None
        parts: list[str] = []
        prompt_tokens = completion_tokens = 0
        for raw in stream_lines(url, body=body, headers=self._headers(), timeout_s=timeout_s):
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                chunk = json.loads(line[5:].strip())
            except ValueError:
                raise ProviderError("provider_bad_response", retryable=True) from None
            usage = chunk.get("usageMetadata")
            if usage:
                prompt_tokens = int(usage.get("promptTokenCount") or 0)
                completion_tokens = int(usage.get("candidatesTokenCount") or 0)
            for candidate in chunk.get("candidates", []):
                for part in (candidate.get("content") or {}).get("parts", []):
                    piece = str(part.get("text") or "")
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

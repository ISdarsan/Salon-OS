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
        streaming: bool | None = None,
    ) -> None:
        # None = automatic (stream, fall back once if the model refuses it); False = always the plain call
        self._streaming = streaming
        self._stream_unsupported = False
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
        started = time.perf_counter()
        acc = _Accumulator(on_chunk, started)
        # `supportedGenerationMethods` from the models endpoint is not authoritative for streaming (Google's own
        # docs list the method for every model), so streaming is attempted first. Only a definite "this method is not
        # available" answer (404/400) before any data arrived falls back to the plain call; 429/5xx/timeouts never do,
        # so an overloaded provider is not hit twice.
        if self._streaming is not False and not self._stream_unsupported:
            try:
                self._stream(model, body, timeout_s, acc)
            except ProviderError as exc:
                if acc.parts or exc.code not in ("provider_not_found", "provider_rejected"):
                    raise
                self._stream_unsupported = True
                acc = _Accumulator(on_chunk, started)
                self._plain(model, body, timeout_s, acc)
        else:
            self._plain(model, body, timeout_s, acc)
        return acc.result()

    def _stream(
        self, model: str, body: dict[str, Any], timeout_s: float, acc: _Accumulator
    ) -> None:
        url = f"{self._base}/v1beta/models/{model}:streamGenerateContent?alt=sse"
        for raw in stream_lines(url, body=body, headers=self._headers(), timeout_s=timeout_s):
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                chunk = json.loads(line[5:].strip())
            except ValueError:
                raise ProviderError("provider_bad_response", retryable=True) from None
            acc.add(chunk)

    def _plain(self, model: str, body: dict[str, Any], timeout_s: float, acc: _Accumulator) -> None:
        url = f"{self._base}/v1beta/models/{model}:generateContent"
        chunk = http_json("POST", url, body=body, headers=self._headers(), timeout_s=timeout_s)
        if not isinstance(chunk, dict):
            raise ProviderError("provider_bad_response", retryable=True)
        acc.add(chunk)


class _Accumulator:
    """Collects text and token counts from streamed chunks or from one complete response (same JSON shape)."""

    def __init__(self, on_chunk: ChunkCallback | None, started: float) -> None:
        self.parts: list[str] = []
        self._on_chunk = on_chunk
        self._started = started
        self._first: float | None = None
        self._prompt = 0
        self._completion = 0

    def add(self, chunk: Any) -> None:
        if not isinstance(chunk, dict):
            raise ProviderError("provider_bad_response", retryable=True)
        usage = chunk.get("usageMetadata")
        if isinstance(usage, dict):
            self._prompt = int(usage.get("promptTokenCount") or 0)
            self._completion = int(usage.get("candidatesTokenCount") or 0)
        for candidate in chunk.get("candidates") or []:
            for part in ((candidate or {}).get("content") or {}).get("parts") or []:
                piece = str((part or {}).get("text") or "")
                if piece:
                    if self._first is None:
                        self._first = time.perf_counter() - self._started
                    self.parts.append(piece)
                    if self._on_chunk is not None:
                        self._on_chunk(piece)

    def result(self) -> ProviderResult:
        if not self.parts:
            raise ProviderError("provider_bad_response", retryable=True)
        return ProviderResult(
            text="".join(self.parts),
            prompt_tokens=self._prompt,
            completion_tokens=self._completion,
            ttft_ms=None if self._first is None else int(self._first * 1000),
            total_ms=int((time.perf_counter() - self._started) * 1000),
        )

"""Test doubles for the LLM layer: a scriptable provider and a tiny local HTTP server that speaks the three wire
formats (Ollama NDJSON, Gemini SSE, OpenAI-compatible SSE). No test needs a real model, a network or a key."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app.core.config import Settings
from app.services.llm.errors import ProviderError
from app.services.llm.gateway import LLMGateway
from app.services.llm.providers.base import LLMProvider
from app.services.llm.types import ChunkCallback, LLMRequest, ProviderResult, Tier

Responder = Callable[[LLMRequest], str | ProviderError | dict[str, Any]]


class FakeProvider:
    """Scripted provider. `responder(request)` returns the answer text/dict, or raises/returns a ProviderError."""

    def __init__(
        self,
        name: str = "ollama",
        *,
        external: bool = False,
        responder: Responder | None = None,
        configured: bool = True,
        delay_s: float = 0.0,
        models: tuple[str, str] = ("fake-default", "fake-quality"),
    ) -> None:
        self.name = name
        self.external = external
        self.responder = responder or (lambda _r: "{}")
        self._configured = configured
        self.delay_s = delay_s
        self._models = models
        self.calls: list[LLMRequest] = []
        self.models_used: list[str] = []
        self.prepared: list[str] = []
        self.unloaded: list[str | None] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def is_configured(self) -> bool:
        return self._configured

    def resolve_model(self, tier: Tier) -> str:
        return self._models[1] if tier == "quality" else self._models[0]

    def prepare(self, model: str) -> None:
        self.prepared.append(model)

    def list_models(self) -> list[str]:
        return list(self._models)

    def unload(self, model: str | None = None) -> None:
        self.unloaded.append(model)

    def generate(
        self,
        model: str,
        request: LLMRequest,
        *,
        timeout_s: float,
        keep_alive: str | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> ProviderResult:
        with self._lock:
            self.calls.append(request)
            self.models_used.append(model)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.delay_s:
                time.sleep(self.delay_s)
            out = self.responder(request)
            if isinstance(out, ProviderError):
                raise out
            text = out if isinstance(out, str) else json.dumps(out)
            if on_chunk is not None:
                on_chunk(text)
            return ProviderResult(
                text=text,
                prompt_tokens=len(request.user) // 4,
                completion_tokens=len(text) // 4,
                ttft_ms=5,
                total_ms=10,
            )
        finally:
            with self._lock:
                self.active -= 1


def make_gateway(
    providers: dict[str, LLMProvider],
    *,
    free_ram: float | None = 16.0,
    kill_switch: bool | None = False,
    sleeps: list[float] | None = None,
    **settings: Any,
) -> LLMGateway:
    base: dict[str, Any] = {"llm_queue_timeout_s": 5, "llm_timeout_s": 10}
    base.update(settings)
    s = Settings(_env_file=None, **base)
    record = sleeps if sleeps is not None else []
    return LLMGateway(
        s,
        providers,
        sleep=record.append,
        free_ram=lambda: free_ram,
        kill_switch=None if kill_switch is None else (lambda: kill_switch),
    )


# ---------------------------------------------------------------------------------------------- local HTTP server
class _Handler(BaseHTTPRequestHandler):
    routes: dict[
        tuple[str, str], Callable[[dict[str, Any], dict[str, str]], tuple[int, list[str]]]
    ] = {}
    seen: list[dict[str, Any]] = []

    def log_message(self, *_args: Any) -> None:
        return None

    def _serve(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        path = self.path.split("?")[0]
        headers = {k.lower(): v for k, v in self.headers.items()}
        type(self).seen.append(
            {"method": method, "path": self.path, "body": body, "headers": headers}
        )
        route = type(self).routes.get((method, path))
        if route is None:
            self.send_response(404)
            self.end_headers()
            return
        status, lines = route(body, headers)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        for line in lines:
            self.wfile.write((line + "\n").encode())
            self.wfile.flush()

    def do_GET(self) -> None:  # noqa: N802
        self._serve("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._serve("POST")


@contextmanager
def serve(
    routes: dict[
        tuple[str, str], Callable[[dict[str, Any], dict[str, str]], tuple[int, list[str]]]
    ],
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    handler = type("H", (_Handler,), {"routes": routes, "seen": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", handler.seen  # type: ignore[attr-defined]
    finally:
        server.shutdown()
        server.server_close()


def ollama_stream(
    text: str, *, prompt: int = 11, evals: int = 7, load_ns: int = 2_000_000_000
) -> list[str]:
    half = len(text) // 2
    return [
        json.dumps({"message": {"content": text[:half]}, "done": False}),
        json.dumps({"message": {"content": text[half:]}, "done": False}),
        json.dumps(
            {
                "done": True,
                "prompt_eval_count": prompt,
                "eval_count": evals,
                "load_duration": load_ns,
            }
        ),
    ]


def gemini_stream(text: str, *, prompt: int = 21, out: int = 9) -> list[str]:
    half = len(text) // 2

    def chunk(t: str, usage: dict[str, int] | None = None) -> str:
        body: dict[str, Any] = {"candidates": [{"content": {"parts": [{"text": t}]}}]}
        if usage:
            body["usageMetadata"] = usage
        return "data: " + json.dumps(body)

    return [
        chunk(text[:half]),
        "",
        chunk(text[half:], {"promptTokenCount": prompt, "candidatesTokenCount": out}),
    ]


def openai_stream(text: str, *, prompt: int = 31, out: int = 5) -> list[str]:
    half = len(text) // 2

    def delta(t: str) -> str:
        return "data: " + json.dumps({"choices": [{"delta": {"content": t}}]})

    return [
        delta(text[:half]),
        delta(text[half:]),
        "data: "
        + json.dumps({"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": out}}),
        "data: [DONE]",
    ]

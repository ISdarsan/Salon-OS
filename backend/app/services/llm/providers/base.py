"""The provider contract and the small HTTP helper every adapter shares (standard library only: no new dependency)."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any, Protocol

from app.services.llm.errors import ProviderError
from app.services.llm.types import ChunkCallback, LLMRequest, ProviderResult, Tier


class LLMProvider(Protocol):
    """What the gateway needs from a provider. Adding a provider = one class implementing this."""

    name: str
    external: bool  # True = the prompt leaves this machine (hosted API)

    def is_configured(self) -> bool: ...

    def resolve_model(self, tier: Tier) -> str:
        """The model id for a tier. Raises ProviderError(model_not_configured / model_not_installed)."""
        ...

    def prepare(self, model: str) -> None:
        """Called before generate on the local path (e.g. unload any other resident model). Must be cheap."""
        ...

    def generate(
        self,
        model: str,
        request: LLMRequest,
        *,
        timeout_s: float,
        keep_alive: str | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> ProviderResult: ...

    def list_models(self) -> list[str]: ...

    def unload(self, model: str | None = None) -> None: ...


def sanitize(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Short, key-free text for logs."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text[:200]


def http_json(
    method: str,
    url: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_s: float,
) -> Any:
    """One non-streaming JSON request. Errors become ProviderError with no URL or header in the message."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)  # noqa: S310 - scheme is checked by callers' config
    request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310
            raw = response.read()
    except Exception as exc:
        raise _map_error(exc) from None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        raise ProviderError("provider_bad_response", retryable=True) from None


def stream_lines(
    url: str,
    *,
    body: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout_s: float,
) -> Iterator[bytes]:
    """POST and yield the response line by line. `timeout_s` is a TOTAL deadline for the whole answer."""
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")  # noqa: S310
    request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    deadline = time.monotonic() + timeout_s
    try:
        # the socket timeout bounds each wait; the deadline below bounds the whole stream
        response = urllib.request.urlopen(request, timeout=max(1.0, min(timeout_s, 120.0)))  # noqa: S310
    except Exception as exc:
        raise _map_error(exc) from None
    with response:
        try:
            for line in response:
                if time.monotonic() > deadline:
                    raise ProviderError("provider_timeout", retryable=True)
                yield line
        except ProviderError:
            raise
        except Exception as exc:
            raise _map_error(exc) from None


def _map_error(exc: Exception) -> ProviderError:
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        status = exc.code
        if status == 429:
            return ProviderError("rate_limited", retryable=True)
        if status in (401, 403):
            return ProviderError("provider_auth_failed")
        if status == 404:
            return ProviderError("provider_not_found")
        if 500 <= status < 600:
            return ProviderError("provider_error", retryable=True)
        return ProviderError("provider_rejected")
    if isinstance(exc, TimeoutError | socket.timeout):
        return ProviderError("provider_timeout", retryable=True)
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, TimeoutError | socket.timeout):
            return ProviderError("provider_timeout", retryable=True)
        return ProviderError("provider_unreachable", retryable=True)
    if isinstance(exc, ConnectionError | OSError):
        return ProviderError("provider_unreachable", retryable=True)
    if isinstance(exc, json.JSONDecodeError | ValueError):
        return ProviderError("provider_bad_response", retryable=True)
    return ProviderError("provider_error", retryable=False)

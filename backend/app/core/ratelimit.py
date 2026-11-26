"""Configurable request rate limiting (HTTP 429 + Retry-After), applied centrally as one ASGI middleware.

What is limited, and by what key (a key is never taken from a header the caller can freely choose):

* ``ip``      every /api request, keyed by the client address. Coarse flood guard. Health probes are exempt.
* ``unauth``  requests with a missing or invalid bearer token, keyed by client address. Slows token guessing and
              scripted probing. These never touch any account's bucket, so nobody can lock another person out.
* ``agent``   starting/executing/retrying agent runs and LLM warm-up (the expensive, model-backed calls).
* ``sensitive`` money, approvals, payroll, access grants, lookups, customer enrolment.
* ``export``  CSV/PDF exports.
* ``write``   every other mutation (POST/PUT/PATCH/DELETE).

For the last four the key is the *verified* token subject (the token is verified here with the same verifier the
endpoints use), never a value read from an unverified token or header. Each such request is counted twice: in a
(class, user, organization) bucket with the configured limit, and in a (class, user) bucket with twice that limit.
The second bucket is what stops a caller from getting fresh allowances by changing the organization id in the path.

Responses never reveal whether an account, organization or resource exists: the limiter runs before authorization
and answers every client alike. The 429 body uses the standard error envelope and a ``Retry-After`` header.

Client address: ``request.client.host`` only. ``X-Forwarded-For`` is ignored unless RATE_LIMIT_TRUSTED_PROXY_HOPS > 0
(the number of proxies you operate in front of the API); then the entry that many hops from the right is used, because
only the entries your own proxies appended can be trusted.

Storage: process memory (a sliding-window log per key). With N API workers the effective allowance is up to N times
larger and counters reset on restart. That is acceptable for a single instance and is a documented limit; a shared
store (Redis) implementing ``RateLimitBackend`` is the follow-up for a multi-instance deployment, and is deliberately
not a mandatory dependency.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.errors import AppError

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
WINDOW_SECONDS = 60
EXEMPT_PATHS = frozenset({"/health", "/ready"})
_BEARER = re.compile(r"^Bearer\s+(\S+)$", re.IGNORECASE)
_ORG = re.compile(r"^/organizations/([0-9a-fA-F-]{36})(/.*)?$")

_ORG_RULES: tuple[tuple[str, str, str], ...] = (
    # (method, regex on the path after /organizations/<id>, class)
    ("POST", r"^/branches/[^/]+/agent-runs$", "agent"),
    ("POST", r"^/agent-runs/[^/]+/(execute|retry)$", "agent"),
    ("POST", r"^/agent-llm/warmup$", "agent"),
    ("POST", r"^/agent-proposals/[^/]+/(approve|reject|execute)$", "sensitive"),
    ("POST", r"^/invoices/[^/]+/(payments|refunds)$", "sensitive"),
    ("POST", r"^/(advances|expenses)/[^/]+/(approve|pay)$", "sensitive"),
    ("POST", r"^/payroll/.*$", "sensitive"),
    ("POST", r"^/inventory/imports/[^/]+/approve$", "sensitive"),
    ("POST", r"^/service-mappings/[^/]+/approve$", "sensitive"),
    ("POST", r"^/access/.*$", "sensitive"),
    ("PUT", r"^/access/.*$", "sensitive"),
    ("DELETE", r"^/access/.*$", "sensitive"),
    ("POST", r"^/customers/lookup$", "sensitive"),
    ("GET", r"^/.*export\.(csv|pdf)$", "export"),
)
_RULES = tuple((m, re.compile(p), c) for m, p, c in _ORG_RULES)
_PUBLIC_RULES = (("POST", re.compile(r"^/portal/enroll$"), "sensitive"),)
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    retry_after: int = 0


class RateLimitBackend(Protocol):
    def hit(self, key: str, limit: int, window: int, now: float | None = None) -> Verdict: ...
    def reset(self) -> None: ...


class MemoryBackend:
    """Sliding-window log in process memory. Thread-safe; bounded by periodic eviction of idle keys."""

    _SWEEP_AT = 20_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, window: int, now: float | None = None) -> Verdict:
        moment = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > self._SWEEP_AT:
                self._sweep(moment, window)
            log = self._hits.setdefault(key, deque())
            while log and moment - log[0] >= window:
                log.popleft()
            if len(log) >= limit:
                return Verdict(False, max(1, int(window - (moment - log[0])) + 1))
            log.append(moment)
            return Verdict(True)

    def _sweep(self, moment: float, window: int) -> None:
        for key in [k for k, v in self._hits.items() if not v or moment - v[-1] >= window]:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Too many requests. Please wait and try again."


def classify(method: str, path: str) -> tuple[str, uuid.UUID | None] | None:
    """Return (class, organization id from the path) for a request below /api/v1, or None when only `ip` applies."""
    for rule_method, pattern, klass in _PUBLIC_RULES:
        if method == rule_method and pattern.match(path):
            return klass, None
    match = _ORG.match(path)
    if match:
        try:
            org: uuid.UUID | None = uuid.UUID(match.group(1))
        except ValueError:
            org = None
        rest = match.group(2) or ""
        for rule_method, pattern, klass in _RULES:
            if method == rule_method and pattern.match(rest):
                return klass, org
        if method in _WRITE_METHODS:
            return "write", org
        return None
    if method in _WRITE_METHODS:
        return "write", None
    return None


def client_address(request: Request, trusted_hops: int) -> str:
    peer = request.client.host if request.client else "unknown"
    if trusted_hops <= 0:
        return peer
    forwarded = [
        p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()
    ]
    if len(forwarded) >= trusted_hops:
        candidate = forwarded[-trusted_hops]
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            return peer
    return peer


def limits_for(settings: Settings) -> dict[str, int]:
    return {
        "ip": settings.rate_limit_ip_per_minute,
        "unauth": settings.rate_limit_unauth_per_minute,
        "agent": settings.rate_limit_agent_per_minute,
        "sensitive": settings.rate_limit_sensitive_per_minute,
        "export": settings.rate_limit_export_per_minute,
        "write": settings.rate_limit_write_per_minute,
    }


_backend: RateLimitBackend = MemoryBackend()


def reset_rate_limits() -> None:
    """For tests."""
    _backend.reset()


def _too_many(request: Request, retry_after: int, klass: str) -> Response:
    request_id = getattr(request.state, "request_id", "")
    logger.warning("rate limit exceeded", extra={"limit_class": klass, "retry_after": retry_after})
    return JSONResponse(
        status_code=429,
        content={
            "error": {
                "code": RateLimitedError.code,
                "message": RateLimitedError.message,
                "request_id": request_id,
                "retry_after_seconds": retry_after,
            }
        },
        headers={"Retry-After": str(retry_after)},
    )


def install(app: FastAPI, settings: Settings) -> None:
    """Register the middleware. It must be registered before (inside) the request-id middleware and CORS."""
    if not settings.rate_limit_enabled:
        return
    limits = limits_for(settings)
    hops = settings.rate_limit_trusted_proxy_hops

    @app.middleware("http")
    async def rate_limit_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        full = request.url.path
        if not full.startswith(API_PREFIX + "/") or request.method == "OPTIONS":
            return await call_next(request)
        path = full[len(API_PREFIX) :]
        if path in EXEMPT_PATHS:
            return await call_next(request)

        address = client_address(request, hops)
        verdict = _backend.hit(f"ip:{address}", limits["ip"], WINDOW_SECONDS)
        if not verdict.allowed:
            return _too_many(request, verdict.retry_after, "ip")

        target = classify(request.method, path)
        if target is None and request.method not in _WRITE_METHODS:
            return await call_next(request)
        klass, org = target if target else ("write", None)

        subject = _verified_subject(request)
        if subject is None:
            # Not a signed-in caller: only the address-keyed unauthenticated bucket applies.
            verdict = _backend.hit(f"unauth:{address}", limits["unauth"], WINDOW_SECONDS)
            if not verdict.allowed:
                return _too_many(request, verdict.retry_after, "unauth")
            return await call_next(request)

        limit = limits[klass]
        verdict = _backend.hit(f"{klass}:u:{subject}", limit * 2, WINDOW_SECONDS)
        if verdict.allowed and org is not None:
            verdict = _backend.hit(f"{klass}:o:{org}:u:{subject}", limit, WINDOW_SECONDS)
        if not verdict.allowed:
            return _too_many(request, verdict.retry_after, klass)
        return await call_next(request)


def _verified_subject(request: Request) -> uuid.UUID | None:
    """The subject of a *verified* bearer token, or None. Uses the same verifier (and test override) as the endpoints."""
    from app.api.deps import (
        get_verifier,  # local import: deps imports services that import this package
    )

    header = request.headers.get("authorization", "")
    match = _BEARER.match(header)
    if not match:
        return None
    provider = request.app.dependency_overrides.get(get_verifier, get_verifier)
    try:
        return provider().verify(match.group(1)).sub  # type: ignore[no-any-return]
    except Exception:  # noqa: BLE001 - any verification problem means "not a verified caller"
        return None

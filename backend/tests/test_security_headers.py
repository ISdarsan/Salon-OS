"""Security headers on API responses: strict by default, endpoint headers kept, HSTS only where HTTPS is the design."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.core.security_headers import CONTENT_POLICY, SecurityHeadersMiddleware


def _app(*, hsts: bool) -> TestClient:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, hsts=hsts)

    @app.get("/api/v1/thing")
    def thing() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/api/v1/photo")
    def photo() -> JSONResponse:
        return JSONResponse(
            {"p": 1},
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/docs")
    def docs() -> dict[str, str]:
        return {"docs": "page"}

    return TestClient(app)


def test_every_response_carries_the_strict_headers() -> None:
    response = _app(hsts=False).get("/api/v1/thing")
    h = response.headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer" and h["cache-control"] == "no-store"
    assert h["content-security-policy"] == CONTENT_POLICY
    assert (
        "camera=()" in h["permissions-policy"] and h["cross-origin-resource-policy"] == "same-site"
    )
    assert "strict-transport-security" not in h


def test_a_header_the_endpoint_set_is_kept() -> None:
    h = _app(hsts=False).get("/api/v1/photo").headers
    assert h["cache-control"] == "private, no-store"
    assert h.get_list("x-content-type-options") == ["nosniff"]  # not added twice


def test_the_development_docs_page_is_exempt_from_the_content_policy_only() -> None:
    h = _app(hsts=False).get("/docs").headers
    assert "content-security-policy" not in h and h["x-frame-options"] == "DENY"


def test_hsts_is_sent_only_when_asked_for() -> None:
    assert (
        "max-age=31536000"
        in _app(hsts=True).get("/api/v1/thing").headers["strict-transport-security"]
    )


def test_the_real_application_sends_the_headers_and_errors_carry_them_too(
    client: TestClient,
) -> None:
    ok = client.get("/api/v1/health")
    assert (
        ok.headers["x-content-type-options"] == "nosniff"
        and ok.headers["content-security-policy"] == CONTENT_POLICY
    )
    refused = client.get("/api/v1/me")  # no token: a 401 error body
    assert refused.status_code == 401 and refused.headers["x-frame-options"] == "DENY"
    assert refused.headers["cache-control"] == "no-store"
    preflight = client.options(
        "/api/v1/me",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert preflight.headers.get("x-content-type-options") == "nosniff"

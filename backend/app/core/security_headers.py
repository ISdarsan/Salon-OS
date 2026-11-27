"""Security headers on every API response (final build, Phase 4).

The API only returns JSON, files and its own error bodies, so the policy is the strictest one: nothing may be loaded or framed from a
response. A header an endpoint already set (for example `Cache-Control` on a private photo, or `X-Content-Type-Options` on a download)
is left alone. The interactive docs (development only) load their own scripts, so they are exempt from the content policy.
HSTS is sent only when the deployment is HTTPS by design (staging and production), never for local development.
"""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

DOCS_PATHS = ("/docs", "/openapi.json")

BASE_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Resource-Policy": "same-site",
    "Cross-Origin-Opener-Policy": "same-origin",
    # API responses carry personal and business data: no shared cache may keep them. An endpoint may say otherwise.
    "Cache-Control": "no-store",
}
CONTENT_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HSTS = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        docs = scope.get("path", "").startswith(DOCS_PATHS)

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in BASE_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
                if not docs and "Content-Security-Policy" not in headers:
                    headers["Content-Security-Policy"] = CONTENT_POLICY
                if self.hsts and "Strict-Transport-Security" not in headers:
                    headers["Strict-Transport-Security"] = HSTS
            await send(message)

        await self.app(scope, receive, with_headers)

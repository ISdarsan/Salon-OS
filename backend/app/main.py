import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_var
from app.core.ratelimit import install as install_rate_limit
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import get_database

REQUEST_ID_HEADER = "X-Request-ID"
access_logger = logging.getLogger("salonos.access")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    # Release pooled connections if a database was ever created in this process.
    if get_database.cache_info().currsize:
        get_database().dispose()
        get_database.cache_clear()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format, settings.environment)
    is_production = settings.environment == "production"

    app = FastAPI(
        title="SalonOS API",
        version=settings.app_version,
        lifespan=lifespan,
        # Interactive docs are for development only.
        docs_url=None if is_production else "/docs",
        redoc_url=None,
        openapi_url=None if is_production else "/openapi.json",
    )

    install_rate_limit(
        app, settings
    )  # inside the request-id middleware and CORS, so 429s carry both

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        supplied = request.headers.get(REQUEST_ID_HEADER, "")
        # Only a short alphanumeric id is accepted from the caller: it ends up in logs and responses.
        request_id = (
            supplied
            if supplied.isascii() and supplied.isalnum() and len(supplied) <= 64
            else uuid.uuid4().hex
        )
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        began = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            route = request.scope.get("route")
            # The route template (not the raw path or query string) keeps ids and personal data out of the log.
            access_logger.log(
                logging.ERROR if status >= 500 else logging.INFO,
                "request",
                extra={
                    "method": request.method,
                    "route": getattr(route, "path", None) or "unmatched",
                    "status": status,
                    "duration_ms": round((time.perf_counter() - began) * 1000, 1),
                },
            )
            request_id_var.reset(token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Organization-Id",
            "X-Branch-Id",
            "Idempotency-Key",
            REQUEST_ID_HEADER,
        ],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(
        SecurityHeadersMiddleware, hsts=settings.environment in {"staging", "production"}
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()

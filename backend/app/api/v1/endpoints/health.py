from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.core.errors import ServiceUnavailableError
from app.db.session import Database, get_database
from app.schemas.health import HealthResponse, ReadyResponse
from app.services import health_service

router = APIRouter(tags=["health"])


def get_optional_database() -> Database | None:
    try:
        return get_database()
    except ServiceUnavailableError:
        return None


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
def get_health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """The API process is up. No infrastructure is touched and no secrets are exposed."""
    return health_service.get_health(settings)


@router.get(
    "/ready",
    response_model=ReadyResponse,
    summary="Readiness check",
    responses={
        503: {"model": ReadyResponse, "description": "A required dependency is unavailable"}
    },
)
def get_ready(database: Annotated[Database | None, Depends(get_optional_database)]) -> JSONResponse:
    """Ready to serve traffic: PostgreSQL is reachable and the schema is migrated.

    Failure details are logged server-side only.
    """
    database_ok = database is not None and database.check_ready()
    body = ReadyResponse(
        status="ready" if database_ok else "not_ready",
        checks={"database": "ok" if database_ok else "unavailable"},
    )
    return JSONResponse(body.model_dump(), status_code=200 if database_ok else 503)

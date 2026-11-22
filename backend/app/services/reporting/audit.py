"""Audit of report views and exports (decision D26). Metadata holds ids, period and counts only, never report data."""

import uuid

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.schemas.reports import ReportResult
from app.services.audit_service import record_audit_event


def _meta(result: ReportResult) -> dict[str, object]:
    return {
        "report": result.report,
        "from": result.period.start.isoformat(),
        "to": result.period.end.isoformat(),
        "branches": [str(b.id) for b in result.branches],
    }


def viewed(session: Session, ctx: AuthContext, org: uuid.UUID, result: ReportResult) -> None:
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="report.viewed",
        resource_type="report",
        organization_id=org,
        metadata=_meta(result),
    )


def exported(
    session: Session, ctx: AuthContext, org: uuid.UUID, result: ReportResult, fmt: str, rows: int
) -> None:
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="report.exported",
        resource_type="report",
        organization_id=org,
        metadata={**_meta(result), "format": fmt, "rows": rows},
    )

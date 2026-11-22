"""Phase 10: reports, business intelligence, staff performance and insights.

Every screen route and export route of a report goes through the same registry entry (services/reporting/registry.py),
so the dataset, the permissions and the branch scope are identical. The route guard needs the report's permission
somewhere in the organization; the service narrows to the branches where the caller holds EVERY permission the report
needs (a requested branch list can only narrow, a forbidden branch is 403) and forced row-level security filters the
rows a third time. Financial and staff report views and every export are written to the audit log.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    get_auth_context,
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.errors import ForbiddenError
from app.core.permissions import Perm
from app.core.throttle import check_lookup_allowance
from app.schemas.reports import (
    BranchRef,
    ExcludedBranch,
    InsightRuleState,
    InsightRuleWrite,
    InsightsResult,
    ReportResult,
)
from app.services.reporting import audit, export, insights, staff
from app.services.reporting.periods import Period, build_period
from app.services.reporting.registry import (
    REPORTS,
    ReportSpec,
    require_export,
    require_view,
    spec_for,
)
from app.services.reporting.scope import resolve_scope

router = APIRouter(prefix="/organizations/{organization_id}/reports", tags=["reports"])

DbSession = Annotated[Session, Depends(get_session)]
Caller = Annotated[AuthContext, Depends(get_auth_context)]

ANY_REPORT_PERMISSION = (
    Perm.REPORT_FINANCIAL,
    Perm.REPORT_OPERATIONS,
    Perm.REPORT_STAFF,
    Perm.REPORT_READ_OWN,
    Perm.REPORT_INSIGHTS,
    Perm.INVENTORY_REPORT,
    Perm.REVIEW_READ,
)


def period_query(
    date_from: Annotated[
        date | None, Query(alias="from", description="First business date (inclusive)")
    ] = None,
    date_to: Annotated[
        date | None, Query(alias="to", description="Last business date (inclusive)")
    ] = None,
    compare: Annotated[
        bool, Query(description="Also compute the previous period of the same length")
    ] = False,
) -> Period:
    return build_period(date_from, date_to, compare)


PeriodDep = Annotated[Period, Depends(period_query)]
BranchesDep = Annotated[
    list[uuid.UUID] | None,
    Query(description="Narrow the report to these branches (never widens the caller's access)"),
]


def _register(spec: ReportSpec) -> None:
    path = "/" + spec.key.replace("-", "/", 1)
    guard = Depends(require_any_org_permission_of(*spec.permissions))

    def handler(
        organization_id: uuid.UUID,
        ctx: Caller,
        session: DbSession,
        period: PeriodDep,
        branch_id: BranchesDep = None,
    ) -> ReportResult:
        require_view(ctx, organization_id, spec)
        result = spec.fn(session, ctx, organization_id, period, branch_id)
        if spec.audited:
            audit.viewed(session, ctx, organization_id, result)
        return result

    handler.__name__ = "report_" + spec.key.replace("-", "_")
    router.add_api_route(
        path,
        handler,
        methods=["GET"],
        response_model=ReportResult,
        dependencies=[guard],
        summary=spec.key,
    )


for _spec in REPORTS.values():
    _register(_spec)


# ------------------------------------------------------------------------------------------------ scope of a report
SCOPE_KEYS = {
    "insights": (Perm.REPORT_INSIGHTS,),
    "me-performance": (Perm.REPORT_READ_OWN,),
}


@router.get(
    "/scope/{report_key}",
    summary="The branches a report can cover for the caller (and the ones excluded)",
    dependencies=[Depends(require_any_org_permission_of(*ANY_REPORT_PERMISSION))],
)
def report_scope(
    organization_id: uuid.UUID, report_key: str, ctx: Caller, session: DbSession
) -> dict[str, list[BranchRef] | list[ExcludedBranch]]:
    permissions: tuple[str, ...]
    if report_key in SCOPE_KEYS:
        permissions = SCOPE_KEYS[report_key]
    else:
        permissions = spec_for(report_key).permissions
    if not all(ctx.has_permission_anywhere_in(p, organization_id) for p in permissions):
        raise ForbiddenError()
    scope = resolve_scope(session, ctx, organization_id, permissions, None)
    return {"branches": scope.refs(), "excluded": scope.excluded_refs()}


# ------------------------------------------------------------------------------------------------ personal report
@router.get(
    "/me/performance",
    response_model=ReportResult,
    summary="My performance (your own activity only; no revenue, customers or salary)",
    dependencies=[Depends(require_any_org_permission(Perm.REPORT_READ_OWN))],
)
def my_performance(
    organization_id: uuid.UUID, ctx: Caller, session: DbSession, period: PeriodDep
) -> ReportResult:
    return staff.my_performance(session, ctx, organization_id, period)


# ------------------------------------------------------------------------------------------------ insights
@router.get(
    "/insights",
    response_model=InsightsResult,
    summary="Deterministic insights (only the rules the Owner has enabled)",
    dependencies=[Depends(require_any_org_permission(Perm.REPORT_INSIGHTS))],
)
def get_insights(
    organization_id: uuid.UUID,
    ctx: Caller,
    session: DbSession,
    period: PeriodDep,
    branch_id: BranchesDep = None,
) -> InsightsResult:
    return insights.evaluate(session, ctx, organization_id, period, branch_id)


@router.get(
    "/insights/settings",
    response_model=list[InsightRuleState],
    summary="The insight rules and their thresholds (none until the Owner sets them)",
    dependencies=[Depends(require_any_org_permission(Perm.REPORT_INSIGHTS))],
)
def get_insight_settings(organization_id: uuid.UUID, session: DbSession) -> list[InsightRuleState]:
    return insights.rule_states(session, organization_id)


@router.put(
    "/insights/settings/{rule_key}",
    response_model=InsightRuleState,
    summary="Set or change the thresholds of one insight rule (Owner only)",
)
def put_insight_setting(
    organization_id: uuid.UUID,
    rule_key: str,
    body: InsightRuleWrite,
    session: DbSession,
    ctx: Annotated[AuthContext, Depends(require_org_permission(Perm.REPORT_CONFIGURE))],
) -> InsightRuleState:
    return insights.save_rule(session, ctx, organization_id, rule_key, body)


# ------------------------------------------------------------------------------------------------ exports
def _export(
    kind: str,
    organization_id: uuid.UUID,
    report_key: str,
    ctx: AuthContext,
    session: Session,
    period: Period,
    branch_id: list[uuid.UUID] | None,
) -> Response:
    spec = spec_for(report_key)
    require_export(ctx, organization_id, spec)
    check_lookup_allowance(ctx.profile_id, "report_export")
    result = spec.fn(session, ctx, organization_id, period, branch_id)
    if kind == "csv":
        body, media = export.to_csv(result), "text/csv; charset=utf-8"
    else:
        body, media = export.to_pdf(result), "application/pdf"
    audit.exported(session, ctx, organization_id, result, kind, export.row_count(result))
    return Response(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{spec.key}.{kind}"'},
    )


@router.get(
    "/{report_key}/export.csv",
    response_class=Response,
    summary="A report as CSV (same data, permissions and scope as the screen)",
    dependencies=[Depends(require_any_org_permission(Perm.REPORT_EXPORT))],
)
def export_csv(
    organization_id: uuid.UUID,
    report_key: str,
    ctx: Caller,
    session: DbSession,
    period: PeriodDep,
    branch_id: BranchesDep = None,
) -> Response:
    return _export("csv", organization_id, report_key, ctx, session, period, branch_id)


@router.get(
    "/{report_key}/export.pdf",
    response_class=Response,
    summary="A report as PDF (same data, permissions and scope as the screen)",
    dependencies=[Depends(require_any_org_permission(Perm.REPORT_EXPORT))],
)
def export_pdf(
    organization_id: uuid.UUID,
    report_key: str,
    ctx: Caller,
    session: DbSession,
    period: PeriodDep,
    branch_id: BranchesDep = None,
) -> Response:
    return _export("pdf", organization_id, report_key, ctx, session, period, branch_id)

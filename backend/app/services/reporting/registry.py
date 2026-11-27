"""The registry of exportable reports: one entry per report, naming its function and the permissions it needs.

The screen route and the export route of a report both go through the same entry, so the dataset, the permissions and
the branch scope are identical (an export can never show more than the screen).
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ForbiddenError, NotFoundError
from app.core.permissions import Perm
from app.schemas.reports import ReportResult
from app.services.reporting import (
    appointments,
    customers,
    experience,
    financial,
    inventory,
    staff,
)
from app.services.reporting.periods import Period

ReportFn = Callable[
    [Session, AuthContext, uuid.UUID, Period, Sequence[uuid.UUID] | None], ReportResult
]


@dataclass(frozen=True)
class ReportSpec:
    key: str  # URL key, for example "financial-summary"
    fn: ReportFn
    permissions: tuple[
        str, ...
    ]  # ALL are required (each somewhere in the organization; scope narrows per branch)
    audited: bool  # financial and staff report views are audited (D26)


def _spec(key: str, fn: ReportFn, *permissions: str, audited: bool = False) -> ReportSpec:
    return ReportSpec(key, fn, permissions, audited)


FIN, OPS, STAFF = Perm.REPORT_FINANCIAL, Perm.REPORT_OPERATIONS, Perm.REPORT_STAFF

REPORTS: dict[str, ReportSpec] = {
    s.key: s
    for s in (
        _spec("financial-summary", financial.summary, FIN, audited=True),
        _spec("financial-revenue-by-service", financial.revenue_by_service, FIN, audited=True),
        _spec("financial-payments", financial.payments, FIN, audited=True),
        _spec("financial-receivables", financial.receivables, FIN, audited=True),
        _spec("financial-tax", financial.tax, FIN, audited=True),
        _spec("financial-cancellations", financial.cancellations, FIN, audited=True),
        _spec("financial-profitability", financial.profitability, FIN, audited=True),
        _spec("financial-materials-margin", financial.materials_margin, FIN, audited=True),
        _spec("appointments-summary", appointments.summary, OPS),
        _spec("appointments-peak-times", appointments.peak_times, OPS),
        _spec("appointments-exceptions", appointments.exceptions, OPS),
        _spec("customers-summary", customers.summary, OPS),
        _spec("customers-retention", customers.retention, OPS),
        _spec("customers-membership", customers.membership, OPS),
        _spec("inventory-summary", inventory.summary, Perm.INVENTORY_REPORT),
        _spec("inventory-consumption", inventory.consumption, Perm.INVENTORY_REPORT),
        _spec("inventory-wastage", inventory.wastage, Perm.INVENTORY_REPORT),
        _spec("inventory-reorder", inventory.reorder, Perm.INVENTORY_REPORT),
        _spec("staff-performance", staff.performance, STAFF, audited=True),
        _spec("staff-trends", staff.trends, STAFF, audited=True),
        _spec("experience-summary", experience.summary, Perm.REVIEW_READ, Perm.COMPLAINT_READ),
        _spec(
            "experience-complaints", experience.complaints, Perm.REVIEW_READ, Perm.COMPLAINT_READ
        ),
        _spec("experience-trends", experience.trends, Perm.REVIEW_READ, Perm.COMPLAINT_READ),
    )
}


def spec_for(key: str) -> ReportSpec:
    spec = REPORTS.get(key)
    if spec is None:
        raise NotFoundError()
    return spec


def require_view(ctx: AuthContext, org: uuid.UUID, spec: ReportSpec) -> None:
    """The caller must hold every permission of the report somewhere in the organization (scope narrows per branch)."""
    if not all(ctx.has_permission_anywhere_in(p, org) for p in spec.permissions):
        raise ForbiddenError()


def require_export(ctx: AuthContext, org: uuid.UUID, spec: ReportSpec) -> None:
    require_view(ctx, org, spec)
    if not ctx.has_permission_anywhere_in(Perm.REPORT_EXPORT, org):
        raise ForbiddenError()

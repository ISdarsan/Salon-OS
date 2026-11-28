"""Phase 8: salary structures, monthly payroll (generate, review, approve, finalize, pay, adjust) and salary advances.

Route guards check the permission in the organization; the services re-check it at the record's branch, and
row-level security plus database triggers enforce it a third time.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_any_org_permission, require_any_org_permission_of
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.finance import (
    AdjustmentCreate,
    AdvanceApprove,
    AdvancePay,
    AdvanceRead,
    AdvanceRequest,
    AdvanceReview,
    AdvanceSummary,
    DayResolve,
    PayrollGenerate,
    PayrollLinePay,
    PayrollLineRead,
    PayrollOverride,
    PayrollPay,
    PayrollPaymentRead,
    PayrollReject,
    PayrollRunDetail,
    PayrollRunRead,
    SalaryCreate,
    SalaryEnd,
    SalaryRead,
)
from app.services import advance_service as advances
from app.services import payroll_service as payroll

router = APIRouter(prefix="/organizations/{organization_id}", tags=["payroll"])
DbSession = Annotated[Session, Depends(get_session)]
PayrollReader = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(Perm.PAYROLL_READ, Perm.SALARY_MANAGE, Perm.SALARY_DRAFT)
    ),
]
RunReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_READ))]
SalaryManager = Annotated[AuthContext, Depends(require_any_org_permission(Perm.SALARY_MANAGE))]
SalaryWriter = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.SALARY_MANAGE, Perm.SALARY_DRAFT)),
]
Generator = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_GENERATE))]
Reviewer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_REVIEW))]
Approver = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_APPROVE))]
DayResolver = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_RESOLVE_DAY))]
AdvanceReviewer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.ADVANCE_REVIEW))]
Finalizer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_FINALIZE))]
Payer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_PAY))]
OwnPayroll = Annotated[AuthContext, Depends(require_any_org_permission(Perm.PAYROLL_READ_OWN))]
AdvanceRequester = Annotated[AuthContext, Depends(require_any_org_permission(Perm.ADVANCE_REQUEST))]
AdvanceReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.ADVANCE_READ))]
AdvanceApprover = Annotated[AuthContext, Depends(require_any_org_permission(Perm.ADVANCE_APPROVE))]
AdvancePayer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.ADVANCE_PAY))]
AdvanceCanceller = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.ADVANCE_REQUEST, Perm.ADVANCE_APPROVE))
]
CSV = "text/csv; charset=utf-8"


def _csv(body: str, name: str) -> Response:
    return Response(
        body, media_type=CSV, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


# --------------------------------------------------------------------------- salary structures
@router.get(
    "/salaries", response_model=list[SalaryRead], summary="Salary structures (branch-limited)"
)
def list_salaries(
    organization_id: uuid.UUID,
    ctx: PayrollReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    staff_id: uuid.UUID | None = None,
    include_inactive: bool = False,
) -> list[SalaryRead]:
    return payroll.list_salaries(
        session, ctx, organization_id, branch_id, staff_id, include_inactive
    )


@router.post("/salaries", response_model=SalaryRead, status_code=status.HTTP_201_CREATED)
def create_salary(
    organization_id: uuid.UUID, body: SalaryCreate, ctx: SalaryWriter, session: DbSession
) -> SalaryRead:
    return payroll.create_salary(session, ctx, organization_id, body)


@router.post("/salaries/{salary_id}/approve", response_model=SalaryRead)
def approve_salary(
    organization_id: uuid.UUID, salary_id: uuid.UUID, ctx: SalaryManager, session: DbSession
) -> SalaryRead:
    """The Admin approves a salary HR drafted: it becomes the employee's salary from its start date."""
    return payroll.decide_salary(session, ctx, organization_id, salary_id, approve=True)


@router.post("/salaries/{salary_id}/reject", response_model=SalaryRead)
def reject_salary(
    organization_id: uuid.UUID, salary_id: uuid.UUID, ctx: SalaryManager, session: DbSession
) -> SalaryRead:
    return payroll.decide_salary(session, ctx, organization_id, salary_id, approve=False)


@router.post("/salaries/{salary_id}/end", response_model=SalaryRead)
def end_salary(
    organization_id: uuid.UUID,
    salary_id: uuid.UUID,
    body: SalaryEnd,
    ctx: SalaryManager,
    session: DbSession,
) -> SalaryRead:
    return payroll.end_salary(session, ctx, organization_id, salary_id, body)


# --------------------------------------------------------------------------- payroll runs
@router.get("/payroll/runs", response_model=list[PayrollRunRead])
def list_runs(
    organization_id: uuid.UUID,
    ctx: RunReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
    status: Literal["DRAFT", "REVIEWED", "APPROVED", "FINALIZED", "PARTIALLY_PAID", "PAID"]
    | None = None,
) -> list[PayrollRunRead]:
    return payroll.list_runs(session, organization_id, branch_id, period, status)


@router.post(
    "/branches/{branch_id}/payroll/runs",
    response_model=PayrollRunDetail,
    summary="Generate (or recalculate a draft) payroll for a month",
)
def generate(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: PayrollGenerate,
    ctx: Generator,
    session: DbSession,
) -> PayrollRunDetail:
    return payroll.generate(session, ctx, organization_id, branch_id, body.period)


@router.get("/payroll/runs/{run_id}", response_model=PayrollRunDetail)
def get_run(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: RunReader, session: DbSession
) -> PayrollRunDetail:
    return payroll.run_detail(session, organization_id, run_id)


@router.get(
    "/payroll/runs/{run_id}/export.csv", response_class=Response, summary="Payroll run as CSV"
)
def export_run(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: RunReader, session: DbSession
) -> Response:
    return _csv(payroll.run_csv(session, organization_id, run_id), f"payroll-{run_id}.csv")


@router.post("/branches/{branch_id}/payroll/resolve-day", status_code=204)
def resolve_day(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: DayResolve,
    ctx: DayResolver,
    session: DbSession,
) -> Response:
    payroll.resolve_day(session, ctx, organization_id, branch_id, body)
    return Response(status_code=204)


@router.post("/payroll/runs/{run_id}/submit", response_model=PayrollRunDetail)
def submit(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: Reviewer, session: DbSession
) -> PayrollRunDetail:
    return payroll.submit(session, ctx, organization_id, run_id)


@router.post("/payroll/runs/{run_id}/approve", response_model=PayrollRunDetail)
def approve(
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    ctx: Approver,
    session: DbSession,
    body: PayrollOverride | None = None,
) -> PayrollRunDetail:
    return payroll.approve(
        session, ctx, organization_id, run_id, body.override_reason if body else None
    )


@router.post("/payroll/runs/{run_id}/reject", response_model=PayrollRunDetail)
def reject(
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    body: PayrollReject,
    ctx: Approver,
    session: DbSession,
) -> PayrollRunDetail:
    return payroll.reject(session, ctx, organization_id, run_id, body.reason)


@router.post("/payroll/runs/{run_id}/finalize", response_model=PayrollRunDetail)
def finalize(
    organization_id: uuid.UUID,
    run_id: uuid.UUID,
    ctx: Finalizer,
    session: DbSession,
    body: PayrollOverride | None = None,
) -> PayrollRunDetail:
    return payroll.finalize(
        session, ctx, organization_id, run_id, body.override_reason if body else None
    )


@router.post(
    "/payroll/runs/{run_id}/pay",
    response_model=PayrollRunDetail,
    summary="Pay every employee's outstanding balance at once (one payment record per employee)",
)
def pay(
    organization_id: uuid.UUID, run_id: uuid.UUID, body: PayrollPay, ctx: Payer, session: DbSession
) -> PayrollRunDetail:
    return payroll.pay(session, ctx, organization_id, run_id, body)


@router.post(
    "/payroll/lines/{line_id}/payments",
    response_model=PayrollRunDetail,
    status_code=201,
    summary="Record a payment (partial or full) to ONE employee of a finalized payroll",
)
def pay_line(
    organization_id: uuid.UUID,
    line_id: uuid.UUID,
    body: PayrollLinePay,
    ctx: Payer,
    session: DbSession,
) -> PayrollRunDetail:
    return payroll.pay_line(session, ctx, organization_id, line_id, body)


@router.get(
    "/payroll/runs/{run_id}/payments",
    response_model=list[PayrollPaymentRead],
    summary="Every payment recorded for a payroll run",
)
def list_payments(
    organization_id: uuid.UUID, run_id: uuid.UUID, ctx: RunReader, session: DbSession
) -> list[PayrollPaymentRead]:
    return payroll.list_payments(session, organization_id, run_id)


@router.post(
    "/payroll/lines/{line_id}/adjustments", response_model=PayrollRunDetail, status_code=201
)
def adjust(
    organization_id: uuid.UUID,
    line_id: uuid.UUID,
    body: AdjustmentCreate,
    ctx: Finalizer,
    session: DbSession,
) -> PayrollRunDetail:
    return payroll.add_adjustment(session, ctx, organization_id, line_id, body)


@router.get(
    "/payroll/my", response_model=list[PayrollLineRead], summary="Your own finalized payroll"
)
def my_payroll(
    organization_id: uuid.UUID, ctx: OwnPayroll, session: DbSession
) -> list[PayrollLineRead]:
    return payroll.my_payroll(session, ctx, organization_id)


# --------------------------------------------------------------------------- salary advances
@router.post(
    "/advances",
    response_model=AdvanceRead,
    status_code=201,
    summary="Request an advance for yourself",
)
def request_advance(
    organization_id: uuid.UUID, body: AdvanceRequest, ctx: AdvanceRequester, session: DbSession
) -> AdvanceRead:
    return advances.request_advance(session, ctx, organization_id, body)


@router.get("/advances/my", response_model=list[AdvanceRead])
def my_advances(
    organization_id: uuid.UUID, ctx: AdvanceRequester, session: DbSession
) -> list[AdvanceRead]:
    return advances.my_advances(session, ctx, organization_id)


@router.get("/advances", response_model=list[AdvanceRead])
def list_advances(
    organization_id: uuid.UUID,
    ctx: AdvanceReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    status: str | None = Query(default=None, max_length=30),
    staff_id: uuid.UUID | None = None,
) -> list[AdvanceRead]:
    return advances.list_advances(session, organization_id, branch_id, status, staff_id)


@router.get("/advances/summary", response_model=AdvanceSummary)
def advance_summary(
    organization_id: uuid.UUID,
    ctx: AdvanceReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
) -> AdvanceSummary:
    return advances.summary(session, organization_id, branch_id)


@router.get("/advances/export.csv", response_class=Response)
def export_advances(
    organization_id: uuid.UUID,
    ctx: AdvanceReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    status: str | None = Query(default=None, max_length=30),
) -> Response:
    return _csv(advances.advances_csv(session, organization_id, branch_id, status), "advances.csv")


@router.post("/advances/{advance_id}/review", response_model=AdvanceRead)
def review_advance(
    organization_id: uuid.UUID,
    advance_id: uuid.UUID,
    body: AdvanceReview,
    ctx: AdvanceReviewer,
    session: DbSession,
) -> AdvanceRead:
    return advances.review(session, ctx, organization_id, advance_id, body.note)


@router.post("/advances/{advance_id}/approve", response_model=AdvanceRead)
def approve_advance(
    organization_id: uuid.UUID,
    advance_id: uuid.UUID,
    body: AdvanceApprove,
    ctx: AdvanceApprover,
    session: DbSession,
) -> AdvanceRead:
    return advances.approve(session, ctx, organization_id, advance_id, body)


@router.post("/advances/{advance_id}/reject", response_model=AdvanceRead)
def reject_advance(
    organization_id: uuid.UUID,
    advance_id: uuid.UUID,
    body: PayrollReject,
    ctx: AdvanceApprover,
    session: DbSession,
) -> AdvanceRead:
    return advances.reject(session, ctx, organization_id, advance_id, body.reason)


@router.post("/advances/{advance_id}/pay", response_model=AdvanceRead)
def pay_advance(
    organization_id: uuid.UUID,
    advance_id: uuid.UUID,
    body: AdvancePay,
    ctx: AdvancePayer,
    session: DbSession,
) -> AdvanceRead:
    return advances.pay(session, ctx, organization_id, advance_id, body)


@router.post("/advances/{advance_id}/cancel", response_model=AdvanceRead)
def cancel_advance(
    organization_id: uuid.UUID, advance_id: uuid.UUID, ctx: AdvanceCanceller, session: DbSession
) -> AdvanceRead:
    return advances.cancel(session, ctx, organization_id, advance_id)

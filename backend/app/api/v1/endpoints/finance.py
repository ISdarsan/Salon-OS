"""Phase 8: financial settings, expense categories, expenses and the financial dashboard."""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_any_org_permission_of,
    require_org_member,
    require_org_permission,
)
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.finance import (
    BranchFinanceWrite,
    CategoryRead,
    CategoryWrite,
    ExpenseCreate,
    ExpensePay,
    ExpenseRead,
    ExpenseUpdate,
    FinanceSettingsBundle,
    FinanceSettingsWrite,
    FinanceSummary,
    PayrollReject,
)
from app.services import expense_service as expenses
from app.services import finance_report_service as reports
from app.services import finance_settings_service as settings

router = APIRouter(prefix="/organizations/{organization_id}", tags=["finance"])
DbSession = Annotated[Session, Depends(get_session)]
Member = Annotated[AuthContext, Depends(require_org_member)]
Configurer = Annotated[AuthContext, Depends(require_org_permission(Perm.FINANCE_CONFIGURE))]
CategoryManager = Annotated[
    AuthContext, Depends(require_org_permission(Perm.EXPENSE_CATEGORY_MANAGE))
]
ExpenseUser = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.EXPENSE_READ,
            Perm.EXPENSE_CREATE,
            Perm.EXPENSE_APPROVE,
            Perm.EXPENSE_APPROVE_ANY,
            Perm.EXPENSE_PAY,
        )
    ),
]
ExpenseCreator = Annotated[AuthContext, Depends(require_any_org_permission(Perm.EXPENSE_CREATE))]
ExpenseApprover = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.EXPENSE_APPROVE, Perm.EXPENSE_APPROVE_ANY)),
]
ExpensePayer = Annotated[AuthContext, Depends(require_any_org_permission(Perm.EXPENSE_PAY))]
ExpenseCanceller = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.EXPENSE_CREATE, Perm.EXPENSE_APPROVE, Perm.EXPENSE_APPROVE_ANY
        )
    ),
]
FinanceReader = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.EXPENSE_READ, Perm.PAYROLL_READ, Perm.ADVANCE_READ)),
]
Month = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Status = Literal["DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "CANCELLED", "PAID"]


# --------------------------------------------------------------------------- settings
@router.get(
    "/finance/settings", response_model=FinanceSettingsBundle, summary="Financial policy and limits"
)
def get_settings(
    organization_id: uuid.UUID, ctx: Member, session: DbSession
) -> FinanceSettingsBundle:
    return settings.get_settings(session, ctx, organization_id)


@router.put("/finance/settings", response_model=FinanceSettingsBundle)
def put_settings(
    organization_id: uuid.UUID, body: FinanceSettingsWrite, ctx: Configurer, session: DbSession
) -> FinanceSettingsBundle:
    return settings.update_settings(session, ctx, organization_id, body)


@router.put("/finance/settings/branches/{branch_id}", response_model=FinanceSettingsBundle)
def put_branch_settings(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchFinanceWrite,
    ctx: Configurer,
    session: DbSession,
) -> FinanceSettingsBundle:
    return settings.update_branch_settings(session, ctx, organization_id, branch_id, body)


@router.get(
    "/finance/summary", response_model=FinanceSummary, summary="Financial dashboard for a month"
)
def summary(
    organization_id: uuid.UUID,
    ctx: FinanceReader,
    session: DbSession,
    month: Month,
    branch_id: uuid.UUID | None = None,
) -> FinanceSummary:
    return reports.summary(session, ctx, organization_id, month, branch_id)


# --------------------------------------------------------------------------- categories
@router.get("/expense-categories", response_model=list[CategoryRead])
def list_categories(
    organization_id: uuid.UUID, ctx: Member, session: DbSession, include_inactive: bool = False
) -> list[CategoryRead]:
    return settings.list_categories(session, organization_id, include_inactive)


@router.post(
    "/expense-categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(
    organization_id: uuid.UUID, body: CategoryWrite, ctx: CategoryManager, session: DbSession
) -> CategoryRead:
    return settings.create_category(session, ctx, organization_id, body)


@router.put("/expense-categories/{category_id}", response_model=CategoryRead)
def update_category(
    organization_id: uuid.UUID,
    category_id: uuid.UUID,
    body: CategoryWrite,
    ctx: CategoryManager,
    session: DbSession,
) -> CategoryRead:
    return settings.update_category(session, ctx, organization_id, category_id, body)


# --------------------------------------------------------------------------- expenses
@router.get("/expenses", response_model=list[ExpenseRead], summary="Expenses (branch-limited)")
def list_expenses(
    organization_id: uuid.UUID,
    ctx: ExpenseUser,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    status: Status | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    awaiting_my_decision: bool = False,
) -> list[ExpenseRead]:
    return expenses.list_expenses(
        session,
        organization_id,
        branch_id=branch_id,
        category_id=category_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
        awaiting_my_decision=awaiting_my_decision,
        ctx=ctx,
    )


@router.get(
    "/expenses/export.csv",
    response_class=Response,
    summary="Expenses as CSV (same filters and limits)",
)
def export_expenses(
    organization_id: uuid.UUID,
    ctx: ExpenseUser,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    status: Status | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Response:
    body = expenses.expenses_csv(
        session,
        organization_id,
        branch_id=branch_id,
        category_id=category_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
    )
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="expenses.csv"'},
    )


@router.post("/expenses", response_model=ExpenseRead, status_code=status.HTTP_201_CREATED)
def create_expense(
    organization_id: uuid.UUID, body: ExpenseCreate, ctx: ExpenseCreator, session: DbSession
) -> ExpenseRead:
    return expenses.create(session, ctx, organization_id, body)


@router.get("/expenses/{expense_id}", response_model=ExpenseRead)
def get_expense(
    organization_id: uuid.UUID, expense_id: uuid.UUID, ctx: ExpenseUser, session: DbSession
) -> ExpenseRead:
    return expenses.get(session, organization_id, expense_id)


@router.put(
    "/expenses/{expense_id}",
    response_model=ExpenseRead,
    summary="Edit a draft (or rejected) expense",
)
def update_expense(
    organization_id: uuid.UUID,
    expense_id: uuid.UUID,
    body: ExpenseUpdate,
    ctx: ExpenseCreator,
    session: DbSession,
) -> ExpenseRead:
    return expenses.update(session, ctx, organization_id, expense_id, body)


@router.post("/expenses/{expense_id}/submit", response_model=ExpenseRead)
def submit_expense(
    organization_id: uuid.UUID, expense_id: uuid.UUID, ctx: ExpenseCreator, session: DbSession
) -> ExpenseRead:
    return expenses.submit(session, ctx, organization_id, expense_id)


@router.post("/expenses/{expense_id}/approve", response_model=ExpenseRead)
def approve_expense(
    organization_id: uuid.UUID, expense_id: uuid.UUID, ctx: ExpenseApprover, session: DbSession
) -> ExpenseRead:
    return expenses.approve(session, ctx, organization_id, expense_id)


@router.post("/expenses/{expense_id}/reject", response_model=ExpenseRead)
def reject_expense(
    organization_id: uuid.UUID,
    expense_id: uuid.UUID,
    body: PayrollReject,
    ctx: ExpenseApprover,
    session: DbSession,
) -> ExpenseRead:
    return expenses.reject(session, ctx, organization_id, expense_id, body.reason)


@router.post("/expenses/{expense_id}/pay", response_model=ExpenseRead)
def pay_expense(
    organization_id: uuid.UUID,
    expense_id: uuid.UUID,
    body: ExpensePay,
    ctx: ExpensePayer,
    session: DbSession,
) -> ExpenseRead:
    return expenses.pay(session, ctx, organization_id, expense_id, body)


@router.post("/expenses/{expense_id}/cancel", response_model=ExpenseRead)
def cancel_expense(
    organization_id: uuid.UUID, expense_id: uuid.UUID, ctx: ExpenseCanceller, session: DbSession
) -> ExpenseRead:
    return expenses.cancel(session, ctx, organization_id, expense_id)

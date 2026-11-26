"""Financial settings (organization defaults, branch overrides) and expense categories."""

from __future__ import annotations

import uuid

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import BillingSettings, Branch, Expense, ExpenseCategory, FinanceBranchSettings
from app.schemas.finance import (
    BranchFinanceRead,
    BranchFinanceWrite,
    CategoryRead,
    CategoryWrite,
    FinanceSettingsBundle,
    FinanceSettingsRead,
    FinanceSettingsWrite,
)
from app.services.finance_common import audit, flush, org_settings


def _org_read(session: Session, org: uuid.UUID) -> FinanceSettingsRead:
    s = org_settings(session, org)
    billing = session.get(BillingSettings, org)
    return FinanceSettingsRead(
        payroll_processing_day=s.payroll_processing_day,
        salary_divisor=s.salary_divisor,
        manager_expense_limit=s.manager_expense_limit,
        allow_self_approval=s.allow_self_approval,
        advance_limit_percent=s.advance_limit_percent,
        discount_limit_percent=billing.discount_limit_percent if billing else None,
        refund_limit_amount=billing.refund_limit_amount if billing else None,
    )


def get_settings(session: Session, ctx: AuthContext, org: uuid.UUID) -> FinanceSettingsBundle:
    """Every member may read the policy (the screens show limits); RLS limits the branch list to visible branches."""
    organization = _org_read(session, org)
    overrides = {
        row.branch_id: row
        for row in session.scalars(
            select(FinanceBranchSettings).where(FinanceBranchSettings.organization_id == org)
        )
    }
    branches: list[BranchFinanceRead] = []
    for branch in session.scalars(
        select(Branch).where(Branch.organization_id == org).order_by(Branch.name)
    ):
        o = overrides.get(branch.id)
        branches.append(
            BranchFinanceRead(
                branch_id=branch.id,
                branch_name=branch.name,
                payroll_processing_day=o.payroll_processing_day if o else None,
                manager_expense_limit=o.manager_expense_limit if o else None,
                discount_limit_percent=o.discount_limit_percent if o else None,
                refund_limit_amount=o.refund_limit_amount if o else None,
                effective_payroll_processing_day=(
                    o.payroll_processing_day
                    if o and o.payroll_processing_day is not None
                    else organization.payroll_processing_day
                ),
                effective_manager_expense_limit=(
                    o.manager_expense_limit
                    if o and o.manager_expense_limit is not None
                    else organization.manager_expense_limit
                ),
                effective_discount_limit_percent=(
                    o.discount_limit_percent
                    if o and o.discount_limit_percent is not None
                    else organization.discount_limit_percent
                ),
                effective_refund_limit_amount=(
                    o.refund_limit_amount
                    if o and o.refund_limit_amount is not None
                    else organization.refund_limit_amount
                ),
            )
        )
    return FinanceSettingsBundle(organization=organization, branches=branches)


def update_settings(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: FinanceSettingsWrite
) -> FinanceSettingsBundle:
    if not ctx.has_permission(Perm.FINANCE_CONFIGURE, org, None):
        raise ForbiddenError()
    if body.allow_self_approval:
        # Stage 3 rule (D-021): nobody approves their own leave, advance, expense or payroll line. The setting stays
        # false until the column is dropped (Stage 8); a single Admin is covered by the audited override with a reason.
        raise UnprocessableError("Approving your own request is not allowed.")
    row = org_settings(session, org)
    before = _org_read(session, org).model_dump(mode="json")
    if row not in session:
        session.add(row)
    row.payroll_processing_day = body.payroll_processing_day
    row.salary_divisor = body.salary_divisor
    row.manager_expense_limit = body.manager_expense_limit
    row.allow_self_approval = body.allow_self_approval
    row.advance_limit_percent = body.advance_limit_percent
    row.updated_by = ctx.profile_id
    flush(session)
    after = _org_read(session, org).model_dump(mode="json")
    changed = {
        k: {"before": before[k], "after": after[k]} for k in after if before.get(k) != after[k]
    }
    audit(session, ctx, org, "finance.settings_changed", "finance_settings", None, changes=changed)
    return get_settings(session, ctx, org)


def update_branch_settings(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchFinanceWrite,
) -> FinanceSettingsBundle:
    if not ctx.has_permission(Perm.FINANCE_CONFIGURE, org, None):
        raise ForbiddenError()
    if (
        session.scalar(
            select(Branch.id).where(Branch.organization_id == org, Branch.id == branch_id)
        )
        is None
    ):
        raise NotFoundError()
    row = session.get(FinanceBranchSettings, (org, branch_id))
    before = (
        {
            "payroll_processing_day": row.payroll_processing_day,
            "manager_expense_limit": str(row.manager_expense_limit)
            if row.manager_expense_limit is not None
            else None,
            "discount_limit_percent": str(row.discount_limit_percent)
            if row.discount_limit_percent is not None
            else None,
            "refund_limit_amount": str(row.refund_limit_amount)
            if row.refund_limit_amount is not None
            else None,
        }
        if row
        else None
    )
    if row is None:
        row = FinanceBranchSettings(organization_id=org, branch_id=branch_id)
        session.add(row)
    row.payroll_processing_day = body.payroll_processing_day
    row.manager_expense_limit = body.manager_expense_limit
    row.discount_limit_percent = body.discount_limit_percent
    row.refund_limit_amount = body.refund_limit_amount
    row.updated_by = ctx.profile_id
    flush(session)
    audit(
        session,
        ctx,
        org,
        "finance.branch_settings_changed",
        "branch",
        branch_id,
        branch_id,
        before=before,
        after=body.model_dump(mode="json"),
    )
    return get_settings(session, ctx, org)


# --------------------------------------------------------------------------- categories
def list_categories(session: Session, org: uuid.UUID, include_inactive: bool) -> list[CategoryRead]:
    stmt = select(ExpenseCategory).where(ExpenseCategory.organization_id == org)
    if not include_inactive:
        stmt = stmt.where(ExpenseCategory.is_active.is_(True))
    used = set(
        session.scalars(
            select(Expense.category_id).where(Expense.organization_id == org).distinct()
        )
    )
    return [
        CategoryRead(
            id=c.id,
            name=c.name,
            description=c.description,
            is_active=c.is_active,
            in_use=c.id in used,
        )
        for c in session.scalars(stmt.order_by(func.lower(ExpenseCategory.name)))
    ]


def _name_taken(session: Session, org: uuid.UUID, name: str, exclude: uuid.UUID | None) -> bool:
    stmt = select(
        exists().where(
            ExpenseCategory.organization_id == org,
            func.lower(func.btrim(ExpenseCategory.name)) == name.strip().lower(),
        )
    )
    if exclude is not None:
        stmt = select(
            exists().where(
                ExpenseCategory.organization_id == org,
                ExpenseCategory.id != exclude,
                func.lower(func.btrim(ExpenseCategory.name)) == name.strip().lower(),
            )
        )
    return bool(session.scalar(stmt))


def create_category(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: CategoryWrite
) -> CategoryRead:
    if _name_taken(session, org, body.name, None):
        raise ConflictError("A category with this name already exists.")
    row = ExpenseCategory(
        organization_id=org,
        name=body.name.strip(),
        description=body.description,
        is_active=body.is_active,
        created_by=ctx.profile_id,
    )
    session.add(row)
    flush(session)
    audit(session, ctx, org, "expense.category_created", "expense_category", row.id, name=row.name)
    return CategoryRead(
        id=row.id, name=row.name, description=row.description, is_active=row.is_active
    )


def update_category(
    session: Session, ctx: AuthContext, org: uuid.UUID, category_id: uuid.UUID, body: CategoryWrite
) -> CategoryRead:
    row = session.scalars(
        select(ExpenseCategory).where(
            ExpenseCategory.organization_id == org, ExpenseCategory.id == category_id
        )
    ).first()
    if row is None:
        raise NotFoundError()
    if _name_taken(session, org, body.name, row.id):
        raise ConflictError("A category with this name already exists.")
    before = {"name": row.name, "description": row.description, "is_active": row.is_active}
    row.name = body.name.strip()
    row.description = body.description
    row.is_active = body.is_active
    flush(session)
    audit(
        session,
        ctx,
        org,
        "expense.category_changed",
        "expense_category",
        row.id,
        before=before,
        after={"name": row.name, "description": row.description, "is_active": row.is_active},
    )
    return CategoryRead(
        id=row.id, name=row.name, description=row.description, is_active=row.is_active
    )

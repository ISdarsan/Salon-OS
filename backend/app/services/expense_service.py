"""Branch expenses: draft, submit, approve/reject within limits, pay, cancel; lists and CSV export."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Expense, ExpenseCategory
from app.repositories.branches import BranchRepository
from app.schemas.finance import ExpenseCreate, ExpensePay, ExpenseRead, ExpenseUpdate
from app.services.csv_safety import csv_safe
from app.services.finance_common import (
    audit,
    branch_names,
    effective_expense_limit,
    flush,
    org_settings,
)

FIELDS = (
    "category_id",
    "title",
    "description",
    "amount",
    "expense_date",
    "payee",
    "payment_method",
    "reference_number",
    "receipt_reference",
    "notes",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _categories(session: Session, org: uuid.UUID) -> dict[uuid.UUID, ExpenseCategory]:
    return {
        c.id: c
        for c in session.scalars(
            select(ExpenseCategory).where(ExpenseCategory.organization_id == org)
        )
    }


def _read(
    session: Session, org: uuid.UUID, row: Expense, cats: dict[uuid.UUID, ExpenseCategory]
) -> ExpenseRead:
    read = ExpenseRead.model_validate(row)
    category = cats.get(row.category_id)
    read.category_name = category.name if category else None
    limit = effective_expense_limit(session, org, row.branch_id)
    read.needs_owner_approval = limit is not None and row.amount > limit
    return read


def _get(session: Session, org: uuid.UUID, expense_id: uuid.UUID, lock: bool = True) -> Expense:
    stmt = select(Expense).where(Expense.organization_id == org, Expense.id == expense_id)
    if lock:
        stmt = stmt.with_for_update()
    row = session.scalars(stmt).first()
    if row is None:
        raise NotFoundError()
    return row


def _check_category(cats: dict[uuid.UUID, ExpenseCategory], category_id: uuid.UUID) -> None:
    category = cats.get(category_id)
    if category is None:
        raise UnprocessableError("That expense category does not exist.")
    if not category.is_active:
        raise UnprocessableError("That expense category is deactivated.")


def create(session: Session, ctx: AuthContext, org: uuid.UUID, body: ExpenseCreate) -> ExpenseRead:
    if not ctx.has_permission(Perm.EXPENSE_CREATE, org, body.branch_id):
        raise ForbiddenError()
    if not BranchRepository(session).belongs_to_organization(org, body.branch_id):
        raise NotFoundError()
    cats = _categories(session, org)
    _check_category(cats, body.category_id)
    row = Expense(
        organization_id=org,
        branch_id=body.branch_id,
        created_by=ctx.profile_id,
        status="SUBMITTED" if body.submit else "DRAFT",
        submitted_at=_now() if body.submit else None,
        **{k: getattr(body, k) for k in FIELDS},
    )
    session.add(row)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "expense.created",
        "expense",
        row.id,
        row.branch_id,
        amount=row.amount,
        category_id=row.category_id,
        status=row.status,
    )
    if body.submit:
        audit(
            session,
            ctx,
            org,
            "expense.submitted",
            "expense",
            row.id,
            row.branch_id,
            amount=row.amount,
        )
    return _read(session, org, row, cats)


def update(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID, body: ExpenseUpdate
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if row.created_by != ctx.profile_id:
        raise ForbiddenError("Only the person who created this expense can edit it.")
    if row.status not in ("DRAFT", "REJECTED"):
        raise ConflictError("Only a draft (or rejected) expense can be edited.")
    cats = _categories(session, org)
    if body.category_id != row.category_id:
        _check_category(cats, body.category_id)
    before = {k: str(getattr(row, k)) if getattr(row, k) is not None else None for k in FIELDS}
    if row.status == "REJECTED":
        row.status = "DRAFT"
        flush(session)
    for key in FIELDS:
        setattr(row, key, getattr(body, key))
    flush(session)
    after = {k: str(getattr(row, k)) if getattr(row, k) is not None else None for k in FIELDS}
    audit(
        session,
        ctx,
        org,
        "expense.updated",
        "expense",
        row.id,
        row.branch_id,
        changes={
            k: {"before": before[k], "after": after[k]} for k in FIELDS if before[k] != after[k]
        },
    )
    return _read(session, org, row, cats)


def submit(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if row.created_by != ctx.profile_id:
        raise ForbiddenError("Only the person who created this expense can submit it.")
    if row.status != "DRAFT":
        raise ConflictError("Only a draft can be submitted.")
    row.status, row.submitted_at = "SUBMITTED", _now()
    flush(session)
    audit(
        session, ctx, org, "expense.submitted", "expense", row.id, row.branch_id, amount=row.amount
    )
    return _read(session, org, row, _categories(session, org))


def _may_decide(
    session: Session, ctx: AuthContext, org: uuid.UUID, row: Expense, approving: bool
) -> str:
    if row.created_by == ctx.profile_id and not org_settings(session, org).allow_self_approval:
        raise ForbiddenError("You cannot decide on your own expense.")
    if ctx.has_permission(Perm.EXPENSE_APPROVE_ANY, org, row.branch_id):
        limit = effective_expense_limit(session, org, row.branch_id)
        return "owner" if limit is not None and row.amount > limit else "within_limit"
    if not ctx.has_permission(Perm.EXPENSE_APPROVE, org, row.branch_id):
        raise ForbiddenError()
    limit = effective_expense_limit(session, org, row.branch_id)
    if approving and limit is not None and row.amount > limit:
        raise ForbiddenError(
            f"This expense is above your approval limit of {limit}; an owner must approve it.",
            extra={"issues": [{"code": "expense_limit_exceeded", "limit": str(limit)}]},
        )
    return "within_limit"


def approve(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if row.status != "SUBMITTED":
        raise ConflictError(f"This expense is {row.status.lower()}.")
    basis = _may_decide(session, ctx, org, row, approving=True)
    row.status, row.decided_by, row.decided_at, row.approval_basis = (
        "APPROVED",
        ctx.profile_id,
        _now(),
        basis,
    )
    flush(session)
    audit(
        session,
        ctx,
        org,
        "expense.approved",
        "expense",
        row.id,
        row.branch_id,
        amount=row.amount,
        basis=basis,
        limit=effective_expense_limit(session, org, row.branch_id),
    )
    return _read(session, org, row, _categories(session, org))


def reject(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID, reason: str
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if row.status != "SUBMITTED":
        raise ConflictError(f"This expense is {row.status.lower()}.")
    _may_decide(session, ctx, org, row, approving=False)
    row.status, row.decided_by, row.decided_at, row.rejection_reason = (
        "REJECTED",
        ctx.profile_id,
        _now(),
        reason,
    )
    flush(session)
    audit(
        session,
        ctx,
        org,
        "expense.rejected",
        "expense",
        row.id,
        row.branch_id,
        amount=row.amount,
        reason=reason,
    )
    return _read(session, org, row, _categories(session, org))


def pay(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID, body: ExpensePay
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if not ctx.has_permission(Perm.EXPENSE_PAY, org, row.branch_id):
        raise ForbiddenError()
    if row.status == "PAID":
        raise ConflictError("This expense is already paid.")
    if row.status != "APPROVED":
        raise ConflictError("Only an approved expense can be paid.")
    row.status, row.paid_by, row.paid_at = "PAID", ctx.profile_id, _now()
    row.payment_date, row.payment_method, row.payment_reference = (
        body.payment_date,
        body.payment_method,
        body.payment_reference,
    )
    flush(session)
    audit(
        session,
        ctx,
        org,
        "expense.paid",
        "expense",
        row.id,
        row.branch_id,
        amount=row.amount,
        payment_method=body.payment_method,
        payment_date=body.payment_date.isoformat(),
    )
    return _read(session, org, row, _categories(session, org))


def cancel(
    session: Session, ctx: AuthContext, org: uuid.UUID, expense_id: uuid.UUID
) -> ExpenseRead:
    row = _get(session, org, expense_id)
    if row.status not in ("DRAFT", "SUBMITTED"):
        raise ConflictError("Only a draft or submitted expense can be cancelled.")
    if row.created_by != ctx.profile_id and not (
        ctx.has_permission(Perm.EXPENSE_APPROVE, org, row.branch_id)
        or ctx.has_permission(Perm.EXPENSE_APPROVE_ANY, org, row.branch_id)
    ):
        raise ForbiddenError()
    row.status, row.cancelled_by, row.cancelled_at = "CANCELLED", ctx.profile_id, _now()
    flush(session)
    audit(
        session, ctx, org, "expense.cancelled", "expense", row.id, row.branch_id, amount=row.amount
    )
    return _read(session, org, row, _categories(session, org))


def get(session: Session, org: uuid.UUID, expense_id: uuid.UUID) -> ExpenseRead:
    return _read(
        session, org, _get(session, org, expense_id, lock=False), _categories(session, org)
    )


def list_expenses(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    awaiting_my_decision: bool = False,
    ctx: AuthContext | None = None,
) -> list[ExpenseRead]:
    stmt = select(Expense).where(Expense.organization_id == org)
    if branch_id:
        stmt = stmt.where(Expense.branch_id == branch_id)
    if category_id:
        stmt = stmt.where(Expense.category_id == category_id)
    if status:
        stmt = stmt.where(Expense.status == status)
    if date_from:
        stmt = stmt.where(Expense.expense_date >= date_from)
    if date_to:
        stmt = stmt.where(Expense.expense_date <= date_to)
    rows = list(
        session.scalars(
            stmt.order_by(Expense.expense_date.desc(), Expense.created_at.desc()).limit(1000)
        )
    )
    cats = _categories(session, org)
    out = [_read(session, org, r, cats) for r in rows]
    if awaiting_my_decision and ctx is not None:
        allowed_self = org_settings(session, org).allow_self_approval
        out = [
            e
            for e in out
            if e.status == "SUBMITTED"
            and (e.created_by != ctx.profile_id or allowed_self)
            and (
                ctx.has_permission(Perm.EXPENSE_APPROVE_ANY, org, e.branch_id)
                or (
                    ctx.has_permission(Perm.EXPENSE_APPROVE, org, e.branch_id)
                    and not e.needs_owner_approval
                )
            )
        ]
    return out


def expenses_csv(session: Session, org: uuid.UUID, **filters: object) -> str:
    rows = list_expenses(session, org, **filters)  # type: ignore[arg-type]
    names = branch_names(session, org)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "date",
            "branch",
            "category",
            "title",
            "payee",
            "amount",
            "status",
            "payment_method",
            "payment_date",
            "reference",
        ]
    )
    for e in rows:
        writer.writerow(
            [
                e.expense_date,
                # text typed by people is neutralised against spreadsheet formulas (security fix, Phase 10);
                # the amount and the dates stay typed values, so a negative amount remains a number
                csv_safe(names.get(e.branch_id)),
                csv_safe(e.category_name),
                csv_safe(e.title),
                csv_safe(e.payee or ""),
                e.amount,
                e.status,
                csv_safe(e.payment_method or ""),
                e.payment_date or "",
                csv_safe(e.reference_number or ""),
            ]
        )
    return buffer.getvalue()


def totals(rows: list[ExpenseRead]) -> dict[str, Decimal]:
    zero = Decimal("0.00")
    return {
        "total": sum(
            (e.amount for e in rows if e.status not in ("CANCELLED", "REJECTED", "DRAFT")), zero
        ),
        "pending_approval": sum((e.amount for e in rows if e.status == "SUBMITTED"), zero),
        "awaiting_payment": sum((e.amount for e in rows if e.status == "APPROVED"), zero),
        "paid": sum((e.amount for e in rows if e.status == "PAID"), zero),
    }

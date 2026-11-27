"""Financial dashboard: expenses, payroll and advances for a month, by branch and category, with a 6-month trend.

Each part is included only if the caller holds the matching read permission somewhere in the organization, and
row-level security limits every number to the branches the caller may see. Nothing is computed from data the
caller could not open on the detailed screens.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.models import Expense, ExpenseCategory, PayrollRun, SalaryAdvance
from app.schemas.finance import FinanceSummary
from app.services import payroll_calc as calc
from app.services.finance_common import branch_names
from app.services.payroll_service import money_state

ZERO = Decimal("0.00")
COUNTED = ("SUBMITTED", "VERIFIED", "PAID")
PUBLISHED = ("FINALIZED", "PARTIALLY_PAID", "PAID")


def _shift(month_start: date, back: int) -> date:
    year, month = month_start.year, month_start.month - back
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


def summary(
    session: Session, ctx: AuthContext, org: uuid.UUID, month: str, branch_id: uuid.UUID | None
) -> FinanceSummary:
    start, end = calc.month_bounds(month)
    can = {
        "expenses": ctx.has_permission_anywhere_in(Perm.EXPENSE_READ, org),
        "payroll": ctx.has_permission_anywhere_in(Perm.PAYROLL_READ, org),
        "advances": ctx.has_permission_anywhere_in(Perm.ADVANCE_READ, org),
    }
    names = branch_names(session, org)
    by_branch: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(
        lambda: {"expenses": ZERO, "payroll": ZERO, "advances_outstanding": ZERO}
    )
    expenses = None
    by_category: list[dict[str, object]] = []
    trend: list[dict[str, object]] = []

    if can["expenses"]:
        stmt = select(Expense).where(
            Expense.organization_id == org, Expense.expense_date.between(start, end)
        )
        if branch_id:
            stmt = stmt.where(Expense.branch_id == branch_id)
        rows = list(session.scalars(stmt))
        cats = {
            c.id: c.name
            for c in session.scalars(
                select(ExpenseCategory).where(ExpenseCategory.organization_id == org)
            )
        }
        counted = [e for e in rows if e.status in COUNTED]
        expenses = {
            "total": str(sum((e.amount for e in counted), ZERO)),
            "pending_approval": str(sum((e.amount for e in rows if e.status == "SUBMITTED"), ZERO)),
            "pending_approval_count": sum(1 for e in rows if e.status == "SUBMITTED"),
            "awaiting_payment": str(sum((e.amount for e in rows if e.status == "VERIFIED"), ZERO)),
            "paid": str(sum((e.amount for e in rows if e.status == "PAID"), ZERO)),
        }
        per_cat: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for e in counted:
            per_cat[e.category_id] += e.amount
            by_branch[e.branch_id]["expenses"] += e.amount
        by_category = [
            {"category_id": str(k), "category_name": cats.get(k), "amount": str(v)}
            for k, v in sorted(per_cat.items(), key=lambda kv: -kv[1])
        ]

    payroll = None
    if can["payroll"]:
        run_stmt = select(PayrollRun).where(
            PayrollRun.organization_id == org, PayrollRun.period_start == start
        )
        if branch_id:
            run_stmt = run_stmt.where(PayrollRun.branch_id == branch_id)
        runs = list(session.scalars(run_stmt))
        pay_state = money_state(session, org, [r.id for r in runs if r.status in PUBLISHED])
        payroll = {
            "runs": len(runs),
            "net_total": str(sum((r.net_total for r in runs), ZERO)),
            "gross_total": str(sum((r.gross_total for r in runs), ZERO)),
            # payments are tracked per employee: paid and still-outstanding amounts of the finalized runs
            "paid_total": str(sum((Decimal(x["paid"]) for x in pay_state.values()), ZERO)),
            "outstanding_total": str(
                sum((Decimal(x["outstanding"]) for x in pay_state.values()), ZERO)
            ),
            "by_status": {
                s: sum(1 for r in runs if r.status == s)
                for s in ("DRAFT", "REVIEWED", "APPROVED", "FINALIZED", "PARTIALLY_PAID", "PAID")
            },
        }
        for r in runs:
            by_branch[r.branch_id]["payroll"] += r.net_total

    advances = None
    if can["advances"]:
        adv_stmt = select(SalaryAdvance).where(SalaryAdvance.organization_id == org)
        if branch_id:
            adv_stmt = adv_stmt.where(SalaryAdvance.branch_id == branch_id)
        rows_a = list(session.scalars(adv_stmt))
        outstanding = ZERO
        for a in rows_a:
            remaining = (a.paid_amount or ZERO) - a.recovered_amount
            if remaining > ZERO:
                outstanding += remaining
                by_branch[a.branch_id]["advances_outstanding"] += remaining
        advances = {
            "outstanding": str(outstanding),
            "pending_requests": sum(1 for a in rows_a if a.status == "REQUESTED"),
            "approved_unpaid": sum(1 for a in rows_a if a.status == "APPROVED"),
        }

    for back in range(5, -1, -1):
        m_start = _shift(start, back)
        m_end = calc.month_bounds(m_start.strftime("%Y-%m"))[1]
        point: dict[str, object] = {"month": m_start.strftime("%Y-%m")}
        if can["expenses"]:
            q = select(func.coalesce(func.sum(Expense.amount), 0)).where(
                Expense.organization_id == org,
                Expense.status.in_(COUNTED),
                Expense.expense_date.between(m_start, m_end),
            )
            if branch_id:
                q = q.where(Expense.branch_id == branch_id)
            point["expenses"] = str(Decimal(session.scalar(q) or 0).quantize(Decimal("0.01")))
        if can["payroll"]:
            q2 = select(func.coalesce(func.sum(PayrollRun.net_total), 0)).where(
                PayrollRun.organization_id == org, PayrollRun.period_start == m_start
            )
            if branch_id:
                q2 = q2.where(PayrollRun.branch_id == branch_id)
            point["payroll"] = str(Decimal(session.scalar(q2) or 0).quantize(Decimal("0.01")))
        trend.append(point)

    return FinanceSummary(
        month=month,
        branch_id=branch_id,
        can_see=can,
        expenses=expenses,
        payroll=payroll,
        advances=advances,
        by_branch=[
            {
                "branch_id": str(k),
                "branch_name": names.get(k),
                **{kk: str(vv) for kk, vv in v.items()},
            }
            for k, v in sorted(by_branch.items(), key=lambda kv: names.get(kv[0]) or "")
        ],
        by_category=by_category,
        trend=trend,
    )

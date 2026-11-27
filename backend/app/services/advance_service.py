"""Salary advances: request (employee), approve/reject, pay, cancel; recovery happens at payroll finalization."""

from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Branch, SalaryAdvance, SalaryStructure, StaffBranchAssignment, StaffMember
from app.schemas.finance import (
    AdvanceApprove,
    AdvancePay,
    AdvanceRead,
    AdvanceRequest,
    AdvanceSummary,
)
from app.services import payroll_calc as calc
from app.services.finance_common import audit, branch_names, flush, org_settings, staff_names

ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(UTC)


def _read(row: SalaryAdvance, names: dict[uuid.UUID, str]) -> AdvanceRead:
    read = AdvanceRead.model_validate(row)
    read.staff_name = names.get(row.staff_id)
    read.outstanding = (row.paid_amount or ZERO) - row.recovered_amount
    return read


def _get(session: Session, org: uuid.UUID, advance_id: uuid.UUID) -> SalaryAdvance:
    row = session.scalars(
        select(SalaryAdvance)
        .where(SalaryAdvance.organization_id == org, SalaryAdvance.id == advance_id)
        .with_for_update()
    ).first()
    if row is None:
        raise NotFoundError()
    return row


def _my_staff(session: Session, ctx: AuthContext, org: uuid.UUID) -> StaffMember:
    staff = session.scalars(
        select(StaffMember).where(
            StaffMember.organization_id == org,
            StaffMember.user_profile_id == ctx.profile_id,
            StaffMember.status == "active",
        )
    ).first()
    if staff is None:
        raise UnprocessableError("Your login is not linked to an active employee record.")
    return staff


def _current_salary(
    session: Session, org: uuid.UUID, staff_id: uuid.UUID, on: date
) -> SalaryStructure | None:
    return session.scalars(
        select(SalaryStructure)
        .where(
            SalaryStructure.organization_id == org,
            SalaryStructure.staff_id == staff_id,
            SalaryStructure.status == "active",
            SalaryStructure.effective_from <= on,
            or_(SalaryStructure.effective_to.is_(None), SalaryStructure.effective_to >= on),
        )
        .order_by(SalaryStructure.effective_from.desc())
    ).first()


def _branch_today(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> date:
    """Today at the branch (its own time zone, never UTC): the month an advance may target depends on it."""
    tz = session.scalar(
        select(Branch.timezone).where(Branch.organization_id == org, Branch.id == branch_id)
    )
    try:
        return datetime.now(ZoneInfo(str(tz))).date() if tz else datetime.now(UTC).date()
    except ZoneInfoNotFoundError:
        return datetime.now(UTC).date()


def _outstanding_and_pending(session: Session, org: uuid.UUID, staff_id: uuid.UUID) -> Decimal:
    """What this person already owes or has asked for: unrecovered paid advances plus those still being decided."""
    rows = session.execute(
        select(
            SalaryAdvance.status,
            SalaryAdvance.amount_requested,
            SalaryAdvance.amount_approved,
            SalaryAdvance.paid_amount,
            SalaryAdvance.recovered_amount,
        ).where(
            SalaryAdvance.organization_id == org,
            SalaryAdvance.staff_id == staff_id,
            SalaryAdvance.status.in_(
                ("REQUESTED", "REVIEWED", "APPROVED", "PAID", "PARTIALLY_RECOVERED")
            ),
        )
    ).all()
    total = Decimal(0)
    for status, requested, approved, paid, recovered in rows:
        if status in ("REQUESTED", "REVIEWED"):
            total += requested
        elif status == "APPROVED":
            total += approved or requested
        else:
            total += (paid or Decimal(0)) - recovered
    return calc.money(total)


def request_advance(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: AdvanceRequest
) -> AdvanceRead:
    if not ctx.has_permission_anywhere_in(Perm.ADVANCE_REQUEST, org):
        raise ForbiddenError()
    staff = _my_staff(session, ctx, org)
    today = datetime.now(
        UTC
    ).date()  # replaced below by the branch's own date once the branch is known
    target = (
        calc.month_bounds(body.target_period)[0] if body.target_period else today.replace(day=1)
    )
    if target < today.replace(day=1):
        raise UnprocessableError(
            "An advance is requested for the current or a future payroll month."
        )
    own = session.execute(
        text(
            "SELECT monthly_salary, branch_id FROM salonos_private.own_current_salary(:o, :s, :d)"
        ),
        {"o": org, "s": staff.id, "d": today},
    ).first()
    monthly: Decimal | None = Decimal(own[0]) if own else None
    branch_id: uuid.UUID | None = own[1] if own else None
    if branch_id is None:
        branch_id = session.scalar(
            select(StaffBranchAssignment.branch_id)
            .where(
                StaffBranchAssignment.organization_id == org,
                StaffBranchAssignment.staff_id == staff.id,
                StaffBranchAssignment.status == "active",
            )
            .order_by(StaffBranchAssignment.is_primary.desc())
        )
    if branch_id is None:
        raise UnprocessableError("You are not assigned to a branch.")
    today = _branch_today(session, org, branch_id)
    target = (
        calc.month_bounds(body.target_period)[0] if body.target_period else today.replace(day=1)
    )
    if target < today.replace(day=1):
        raise UnprocessableError(
            "An advance is requested for the current or a future payroll month."
        )
    limit = org_settings(session, org).advance_limit_percent
    if limit is not None:
        if monthly is None:
            raise UnprocessableError(
                "No salary is configured for you, so the advance limit cannot be applied."
            )
        cap = calc.money(monthly * limit / Decimal(100))
        taken = _outstanding_and_pending(session, org, staff.id)
        if taken + body.amount > cap:
            raise UnprocessableError(
                f"The limit is {cap} ({limit}% of your monthly salary) for what is outstanding plus pending; "
                f"{taken} is already counted, so at most {max(cap - taken, Decimal(0))} can be requested."
            )
    row = SalaryAdvance(
        organization_id=org,
        staff_id=staff.id,
        branch_id=branch_id,
        requested_by=ctx.profile_id,
        amount_requested=body.amount,
        reason=body.reason,
        notes=body.notes,
        request_date=today,
        target_period=target,
    )
    session.add(row)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "advance.requested",
        "salary_advance",
        row.id,
        branch_id,
        amount=body.amount,
        staff_id=staff.id,
        target_period=target.isoformat(),
    )
    return _read(row, {staff.id: staff.full_name})


def list_advances(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID | None,
    status: str | None,
    staff_id: uuid.UUID | None,
) -> list[AdvanceRead]:
    stmt = select(SalaryAdvance).where(SalaryAdvance.organization_id == org)
    if branch_id:
        stmt = stmt.where(SalaryAdvance.branch_id == branch_id)
    if status == "outstanding":
        stmt = stmt.where(SalaryAdvance.status.in_(("PAID", "PARTIALLY_RECOVERED")))
    elif status:
        stmt = stmt.where(SalaryAdvance.status == status)
    if staff_id:
        stmt = stmt.where(SalaryAdvance.staff_id == staff_id)
    rows = list(session.scalars(stmt.order_by(SalaryAdvance.created_at.desc())))
    names = staff_names(session, org, (r.staff_id for r in rows))
    return [_read(r, names) for r in rows]


def my_advances(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[AdvanceRead]:
    mine = list(
        session.scalars(
            select(StaffMember.id).where(
                StaffMember.organization_id == org, StaffMember.user_profile_id == ctx.profile_id
            )
        )
    )
    if not mine:
        return []
    rows = list(
        session.scalars(
            select(SalaryAdvance)
            .where(SalaryAdvance.organization_id == org, SalaryAdvance.staff_id.in_(mine))
            .order_by(SalaryAdvance.created_at.desc())
        )
    )
    names = staff_names(session, org, mine)
    return [_read(r, names) for r in rows]


def review(
    session: Session, ctx: AuthContext, org: uuid.UUID, advance_id: uuid.UUID, note: str
) -> AdvanceRead:
    """HR's review (master 3.6): staff request, HR review, Admin approve, Accountant pay."""
    row = _get(session, org, advance_id)
    if not ctx.has_permission(Perm.ADVANCE_REVIEW, org, row.branch_id):
        raise ForbiddenError()
    if row.requested_by == ctx.profile_id:
        raise ForbiddenError("You cannot review your own advance.")
    if row.status == "REVIEWED":
        return _read(row, staff_names(session, org, [row.staff_id]))
    if row.status != "REQUESTED":
        raise ConflictError(f"This advance is {row.status.lower()}.")
    row.status, row.review_note = "REVIEWED", note
    row.reviewed_by, row.reviewed_at = ctx.profile_id, _now()
    flush(session)
    audit(session, ctx, org, "advance.reviewed", "salary_advance", row.id, row.branch_id, note=note)
    return _read(row, staff_names(session, org, [row.staff_id]))


def approve(
    session: Session, ctx: AuthContext, org: uuid.UUID, advance_id: uuid.UUID, body: AdvanceApprove
) -> AdvanceRead:
    row = _get(session, org, advance_id)
    if not ctx.has_permission(Perm.ADVANCE_APPROVE, org, row.branch_id):
        raise ForbiddenError()
    if row.requested_by == ctx.profile_id:
        raise ForbiddenError("You cannot decide your own advance.")
    if row.status == "REQUESTED":
        # HR reviews first; only the Admin may skip that step, with a reason (audited)
        if not (body.override_reason or "").strip() or not ctx.has_permission(
            Perm.SALARY_MANAGE, org, row.branch_id
        ):
            raise ConflictError("This advance has not been reviewed by HR yet.")
        row.override_reason = body.override_reason.strip()  # type: ignore[union-attr]
    elif row.status != "REVIEWED":
        raise ConflictError(f"This advance is {row.status.lower()}.")
    amount = body.amount_approved or row.amount_requested
    if amount > row.amount_requested:
        raise UnprocessableError("You cannot approve more than was requested.")
    row.status, row.amount_approved = "APPROVED", amount
    row.decided_by, row.decided_at = ctx.profile_id, _now()
    flush(session)
    audit(
        session,
        ctx,
        org,
        "advance.approved",
        "salary_advance",
        row.id,
        row.branch_id,
        amount_requested=row.amount_requested,
        amount_approved=amount,
    )
    return _read(row, staff_names(session, org, [row.staff_id]))


def reject(
    session: Session, ctx: AuthContext, org: uuid.UUID, advance_id: uuid.UUID, reason: str
) -> AdvanceRead:
    row = _get(session, org, advance_id)
    if not ctx.has_permission(Perm.ADVANCE_APPROVE, org, row.branch_id):
        raise ForbiddenError()
    if row.requested_by == ctx.profile_id:
        raise ForbiddenError("You cannot decide your own advance.")
    if row.status not in ("REQUESTED", "REVIEWED", "APPROVED"):
        raise ConflictError(f"This advance is {row.status.lower()}.")
    previous = row.status
    row.status, row.rejection_reason = "REJECTED", reason
    row.decided_by, row.decided_at = ctx.profile_id, _now()
    flush(session)
    audit(
        session,
        ctx,
        org,
        "advance.rejected",
        "salary_advance",
        row.id,
        row.branch_id,
        reason=reason,
        from_status=previous,
    )
    return _read(row, staff_names(session, org, [row.staff_id]))


def pay(
    session: Session, ctx: AuthContext, org: uuid.UUID, advance_id: uuid.UUID, body: AdvancePay
) -> AdvanceRead:
    row = _get(session, org, advance_id)
    if not ctx.has_permission(Perm.ADVANCE_PAY, org, row.branch_id):
        raise ForbiddenError()
    if row.requested_by == ctx.profile_id:
        raise ForbiddenError("You cannot pay your own advance.")
    if row.status != "APPROVED":
        raise ConflictError(
            "Only an approved advance can be paid."
            if row.status != "PAID"
            else "This advance is already paid."
        )
    if row.amount_approved is not None and body.amount > row.amount_approved:
        raise UnprocessableError(f"You cannot pay more than the approved {row.amount_approved}.")
    row.status, row.paid_amount = "PAID", body.amount
    row.paid_by, row.paid_at = ctx.profile_id, _now()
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
        "advance.paid",
        "salary_advance",
        row.id,
        row.branch_id,
        amount=body.amount,
        payment_method=body.payment_method,
        payment_date=body.payment_date.isoformat(),
    )
    return _read(row, staff_names(session, org, [row.staff_id]))


def cancel(
    session: Session, ctx: AuthContext, org: uuid.UUID, advance_id: uuid.UUID
) -> AdvanceRead:
    row = _get(session, org, advance_id)
    if row.requested_by != ctx.profile_id and not ctx.has_permission(
        Perm.ADVANCE_APPROVE, org, row.branch_id
    ):
        raise ForbiddenError()
    if row.status not in ("REQUESTED", "REVIEWED", "APPROVED"):
        raise ConflictError("Only an advance that has not been paid can be cancelled.")
    row.status, row.cancelled_by, row.cancelled_at = "CANCELLED", ctx.profile_id, _now()
    flush(session)
    audit(session, ctx, org, "advance.cancelled", "salary_advance", row.id, row.branch_id)
    return _read(row, staff_names(session, org, [row.staff_id]))


def summary(session: Session, org: uuid.UUID, branch_id: uuid.UUID | None) -> AdvanceSummary:
    rows = list_advances(session, org, branch_id, None, None)
    names = branch_names(session, org)
    per_branch: dict[uuid.UUID, dict[str, Decimal | int]] = defaultdict(
        lambda: {"requests": 0, "pending": 0, "outstanding": ZERO}
    )
    for r in rows:
        b = per_branch[r.branch_id]
        b["requests"] = int(b["requests"]) + 1
        if r.status in ("REQUESTED", "REVIEWED"):
            b["pending"] = int(b["pending"]) + 1
        b["outstanding"] = Decimal(b["outstanding"]) + r.outstanding
    return AdvanceSummary(
        total=len(rows),
        requested=sum(1 for r in rows if r.status == "REQUESTED"),
        approved=sum(1 for r in rows if r.status == "APPROVED"),
        rejected=sum(1 for r in rows if r.status == "REJECTED"),
        paid=sum(1 for r in rows if r.status in ("PAID", "PARTIALLY_RECOVERED", "RECOVERED")),
        outstanding_amount=sum((r.outstanding for r in rows), ZERO),
        by_branch=[
            {
                "branch_id": str(k),
                "branch_name": names.get(k),
                "requests": v["requests"],
                "pending": v["pending"],
                "outstanding": str(v["outstanding"]),
            }
            for k, v in per_branch.items()
        ],
    )


def advances_csv(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID | None, status: str | None
) -> str:
    rows = list_advances(session, org, branch_id, status, None)
    names = branch_names(session, org)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "branch",
            "employee",
            "requested_on",
            "payroll_month",
            "status",
            "requested",
            "approved",
            "paid",
            "recovered",
            "outstanding",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                names.get(r.branch_id),
                r.staff_name,
                r.request_date,
                r.target_period.strftime("%Y-%m"),
                r.status,
                r.amount_requested,
                r.amount_approved or "",
                r.paid_amount or "",
                r.recovered_amount,
                r.outstanding,
            ]
        )
    return buffer.getvalue()

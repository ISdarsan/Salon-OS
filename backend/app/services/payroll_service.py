"""Salary structures and monthly payroll: generation, review, approval, finalization, payment, adjustments.

Every read and write runs as the restricted role, so row-level security limits it to the caller's branches; the
database triggers enforce the state machine and immutability again (see migration 0010).
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm, RoleKey
from app.models import (
    AdvanceRecovery,
    AttendanceRecord,
    Branch,
    LeaveRequest,
    LeaveType,
    PayrollAdjustment,
    PayrollDayResolution,
    PayrollLine,
    PayrollPayment,
    PayrollRun,
    SalaryAdvance,
    SalaryStructure,
    StaffBranchAssignment,
    StaffMember,
    StaffSchedule,
    StaffScheduleOverride,
)
from app.schemas.finance import (
    AdjustmentCreate,
    AdjustmentRead,
    BlockingException,
    DayResolve,
    PayrollLinePay,
    PayrollLineRead,
    PayrollPay,
    PayrollPaymentRead,
    PayrollRunDetail,
    PayrollRunRead,
    SalaryCreate,
    SalaryEnd,
    SalaryRead,
    UnresolvedDay,
)
from app.services import payroll_calc as calc
from app.services.finance_common import (
    audit,
    branch_names,
    effective_processing_day,
    flush,
    org_settings,
    staff_names,
)

ZERO = Decimal("0.00")


def _now() -> datetime:
    return datetime.now(UTC)


def _branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    branch = session.scalars(
        select(Branch).where(Branch.organization_id == org, Branch.id == branch_id)
    ).first()
    if branch is None:
        raise NotFoundError()
    return branch


def _today_at(branch: Branch) -> date:
    try:
        zone = ZoneInfo(branch.timezone) if branch.timezone else UTC
    except ZoneInfoNotFoundError:
        zone = UTC
    return datetime.now(zone).date()


# =========================================================================== salary structures
def _salary_read(row: SalaryStructure, names: dict[uuid.UUID, str]) -> SalaryRead:
    read = SalaryRead.model_validate(row)
    read.staff_name = names.get(row.staff_id)
    return read


def list_salaries(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID | None,
    staff_id: uuid.UUID | None,
    include_inactive: bool,
) -> list[SalaryRead]:
    stmt = select(SalaryStructure).where(SalaryStructure.organization_id == org)
    if branch_id:
        stmt = stmt.where(SalaryStructure.branch_id == branch_id)
    if staff_id:
        stmt = stmt.where(SalaryStructure.staff_id == staff_id)
    if not include_inactive:
        stmt = stmt.where(
            SalaryStructure.status.in_(("active", "draft"))
        )  # a draft waits for the Admin
    rows = list(
        session.scalars(
            stmt.order_by(SalaryStructure.staff_id, SalaryStructure.effective_from.desc())
        )
    )
    names = staff_names(session, org, (r.staff_id for r in rows))
    return [_salary_read(r, names) for r in rows]


def _close_previous(
    session: Session, ctx: AuthContext, org: uuid.UUID, staff_id: uuid.UUID, effective_from: date
) -> list[SalaryStructure]:
    """A salary change closes the open salary the day before the new one starts."""
    current = list(
        session.scalars(
            select(SalaryStructure)
            .where(
                SalaryStructure.organization_id == org,
                SalaryStructure.staff_id == staff_id,
                SalaryStructure.status == "active",
                or_(
                    SalaryStructure.effective_to.is_(None),
                    SalaryStructure.effective_to >= effective_from,
                ),
            )
            .with_for_update()
        )
    )
    for previous in current:
        if previous.effective_from >= effective_from:
            raise ConflictError(
                "A salary already starts on or after that date. End or deactivate it first."
            )
        old_to = previous.effective_to
        previous.effective_to = effective_from - timedelta(days=1)
        previous.updated_by = ctx.profile_id
        audit(
            session,
            ctx,
            org,
            "salary.closed",
            "salary_structure",
            previous.id,
            previous.branch_id,
            staff_id=previous.staff_id,
            effective_to_before=old_to.isoformat() if old_to else None,
            effective_to_after=previous.effective_to.isoformat(),
            reason="superseded by a new salary",
        )
    flush(session)
    return current


def create_salary(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: SalaryCreate
) -> SalaryRead:
    """The Admin (`salary.manage`) creates a salary that applies at once. HR (`salary.draft`) only drafts one: it
    waits for the Admin's approval and is not used by payroll or advances until then."""
    is_admin = ctx.has_permission(Perm.SALARY_MANAGE, org, body.branch_id)
    if not is_admin and not ctx.has_permission(Perm.SALARY_DRAFT, org, body.branch_id):
        raise ForbiddenError()
    staff = session.scalars(
        select(StaffMember).where(
            StaffMember.organization_id == org, StaffMember.id == body.staff_id
        )
    ).first()
    if staff is not None and staff.user_profile_id == ctx.profile_id:
        is_admin = any(
            grant.organization_id == org
            and grant.branch_id is None
            and grant.role_key == RoleKey.OWNER
            for grant in ctx.grants
        )
        if not is_admin:
            raise ForbiddenError("You cannot resolve your own pay day.")
    if staff is None:
        raise NotFoundError("That employee does not exist.")
    assigned = session.scalar(
        select(StaffBranchAssignment.id).where(
            StaffBranchAssignment.organization_id == org,
            StaffBranchAssignment.staff_id == body.staff_id,
            StaffBranchAssignment.branch_id == body.branch_id,
            StaffBranchAssignment.status == "active",
        )
    )
    if assigned is None:
        raise UnprocessableError("The employee is not assigned to that branch.")
    current = (
        _close_previous(session, ctx, org, body.staff_id, body.effective_from) if is_admin else []
    )
    row = SalaryStructure(
        organization_id=org,
        staff_id=body.staff_id,
        branch_id=body.branch_id,
        monthly_salary=body.monthly_salary,
        effective_from=body.effective_from,
        notes=body.notes,
        status="active" if is_admin else "draft",
        created_by=ctx.profile_id,
    )
    session.add(row)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "salary.created" if is_admin else "salary.drafted",
        "salary_structure",
        row.id,
        row.branch_id,
        staff_id=row.staff_id,
        monthly_salary=row.monthly_salary,
        effective_from=row.effective_from.isoformat(),
        previous_salary=current[0].monthly_salary if current else None,
    )
    return _salary_read(row, {staff.id: staff.full_name})


def decide_salary(
    session: Session, ctx: AuthContext, org: uuid.UUID, salary_id: uuid.UUID, *, approve: bool
) -> SalaryRead:
    """The Admin approves or rejects a salary draft (never their own: the database refuses it too)."""
    row = session.scalars(
        select(SalaryStructure)
        .where(SalaryStructure.organization_id == org, SalaryStructure.id == salary_id)
        .with_for_update()
    ).first()
    if row is None:
        raise NotFoundError()
    if not ctx.has_permission(Perm.SALARY_MANAGE, org, row.branch_id):
        raise ForbiddenError()
    if row.status != "draft":
        raise ConflictError("Only a salary draft can be approved or rejected.")
    if row.created_by == ctx.profile_id:
        raise ForbiddenError("You cannot approve a salary you drafted yourself.")
    previous: list[SalaryStructure] = []
    if approve:
        previous = _close_previous(session, ctx, org, row.staff_id, row.effective_from)
        row.status = "active"
    else:
        row.status = "rejected"
    row.approved_by, row.approved_at = ctx.profile_id, datetime.now(UTC)
    row.updated_by = ctx.profile_id
    flush(session)
    audit(
        session,
        ctx,
        org,
        "salary.draft_approved" if approve else "salary.draft_rejected",
        "salary_structure",
        row.id,
        row.branch_id,
        staff_id=row.staff_id,
        monthly_salary=row.monthly_salary,
        effective_from=row.effective_from.isoformat(),
        previous_salary=previous[0].monthly_salary if previous else None,
    )
    names = staff_names(session, org, [row.staff_id])
    return _salary_read(row, names)


def end_salary(
    session: Session, ctx: AuthContext, org: uuid.UUID, salary_id: uuid.UUID, body: SalaryEnd
) -> SalaryRead:
    row = session.scalars(
        select(SalaryStructure)
        .where(SalaryStructure.organization_id == org, SalaryStructure.id == salary_id)
        .with_for_update()
    ).first()
    if row is None:
        raise NotFoundError()
    if not ctx.has_permission(Perm.SALARY_MANAGE, org, row.branch_id):
        raise ForbiddenError()
    if body.effective_to < row.effective_from - timedelta(days=1):
        raise UnprocessableError("The end date is before the salary starts.")
    before = row.effective_to
    if body.effective_to < row.effective_from:
        row.status = "inactive"  # ended before it started: it never applied
    else:
        row.effective_to = body.effective_to
    row.updated_by = ctx.profile_id
    flush(session)
    audit(
        session,
        ctx,
        org,
        "salary.ended",
        "salary_structure",
        row.id,
        row.branch_id,
        staff_id=row.staff_id,
        effective_to_before=before.isoformat() if before else None,
        effective_to_after=body.effective_to.isoformat(),
        reason=body.reason,
    )
    return _salary_read(row, staff_names(session, org, [row.staff_id]))


# =========================================================================== payroll inputs
def _schedule_days(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    staff_id: uuid.UUID,
    start: date,
    end: date,
) -> set[date]:
    schedules = list(
        session.scalars(
            select(StaffSchedule).where(
                StaffSchedule.organization_id == org,
                StaffSchedule.branch_id == branch_id,
                StaffSchedule.staff_id == staff_id,
                StaffSchedule.status == "active",
                StaffSchedule.effective_from <= end,
                or_(StaffSchedule.effective_to.is_(None), StaffSchedule.effective_to >= start),
            )
        )
    )
    overrides = {
        o.on_date: o.kind
        for o in session.scalars(
            select(StaffScheduleOverride).where(
                StaffScheduleOverride.organization_id == org,
                StaffScheduleOverride.branch_id == branch_id,
                StaffScheduleOverride.staff_id == staff_id,
                StaffScheduleOverride.status == "active",
                StaffScheduleOverride.on_date.between(start, end),
            )
        )
    }
    working: set[date] = set()
    for day in calc.days(start, end):
        kind = overrides.get(day)
        if kind == "day_off":
            continue
        if kind == "custom_hours":
            working.add(day)
            continue
        for s in schedules:
            if (
                s.weekday == day.isoweekday()
                and s.effective_from <= day
                and (s.effective_to is None or day <= s.effective_to)
            ):
                working.add(day)
                break
    return working


def _day_facts(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    staff_id: uuid.UUID,
    start: date,
    end: date,
) -> dict[date, calc.DayFacts]:
    facts: dict[date, calc.DayFacts] = {}
    for day in _schedule_days(session, org, branch_id, staff_id, start, end):
        facts.setdefault(day, calc.DayFacts()).scheduled = True
    for record in session.scalars(
        select(AttendanceRecord).where(
            AttendanceRecord.organization_id == org,
            AttendanceRecord.branch_id == branch_id,
            AttendanceRecord.staff_id == staff_id,
            AttendanceRecord.attendance_date.between(start, end),
        )
    ):
        facts.setdefault(record.attendance_date, calc.DayFacts()).attendance.add(record.status)
    resolved: dict[date, str] = {}
    for r in session.scalars(
        select(PayrollDayResolution)
        .where(
            PayrollDayResolution.organization_id == org,
            PayrollDayResolution.staff_id == staff_id,
            PayrollDayResolution.work_date.between(start, end),
        )
        .order_by(PayrollDayResolution.resolved_at, PayrollDayResolution.id)
    ):
        resolved[r.work_date] = r.resolution  # the latest decision of a day wins
    leaves = session.execute(
        select(LeaveRequest.start_date, LeaveRequest.end_date, LeaveType.is_paid)
        .join(
            LeaveType,
            and_(LeaveType.id == LeaveRequest.leave_type_id, LeaveType.organization_id == org),
        )
        .where(
            LeaveRequest.organization_id == org,
            LeaveRequest.staff_id == staff_id,
            LeaveRequest.status == "APPROVED",
            LeaveRequest.start_date <= end,
            LeaveRequest.end_date >= start,
        )
    ).all()
    for leave_start, leave_end, is_paid in leaves:
        for day in calc.days(max(leave_start, start), min(leave_end, end)):
            f = facts.setdefault(day, calc.DayFacts())
            # unpaid wins if two approved leaves overlap (the stricter reading)
            if f.leave != "unpaid":
                f.leave = "paid" if is_paid else "unpaid"
    for day, resolution in resolved.items():
        f = facts.setdefault(day, calc.DayFacts())
        if calc.is_unresolved(f):  # HR only decides days the records left open
            if resolution == "present":
                f.attendance.add("PRESENT")
            elif resolution == "absent":
                f.attendance.add("ABSENT")
            else:
                f.leave = "paid" if resolution == "paid_leave" else "unpaid"
    return facts


def _eligible_advances(
    session: Session, org: uuid.UUID, staff_id: uuid.UUID, period_start: date
) -> list[calc.Advance]:
    rows = session.scalars(
        select(SalaryAdvance)
        .where(
            SalaryAdvance.organization_id == org,
            SalaryAdvance.staff_id == staff_id,
            SalaryAdvance.status.in_(("PAID", "PARTIALLY_RECOVERED")),
            SalaryAdvance.target_period <= period_start,
        )
        .order_by(SalaryAdvance.target_period, SalaryAdvance.created_at)
    )
    return [
        calc.Advance(id=r.id, outstanding=(r.paid_amount or ZERO) - r.recovered_amount)
        for r in rows
        if (r.paid_amount or ZERO) - r.recovered_amount > ZERO
    ]


# =========================================================================== payroll runs
def _run_read(
    run: PayrollRun,
    names: dict[uuid.UUID, str],
    money: dict[uuid.UUID, dict[str, Decimal | int]] | None = None,
) -> PayrollRunRead:
    read = PayrollRunRead.model_validate(run)
    read.branch_name = names.get(run.branch_id)
    state = (money or {}).get(run.id)
    if state:
        read.payable_total = Decimal(state["payable"])
        read.paid_total = Decimal(state["paid"])
        read.outstanding_total = Decimal(state["outstanding"])
        read.employees_paid = int(state["employees_paid"])
        read.employees_outstanding = int(state["employees_outstanding"])
    read.paid_before_payment_records = run.paid_before_payment_records
    return read


def _line_balance(
    net_payable: Decimal, adjustments: Decimal, paid: Decimal, baseline: Decimal = ZERO
) -> tuple[Decimal, Decimal, str]:
    """(payable, outstanding, payment_status) of one included line: payable = net payable + adjustments.

    `baseline` is what a run paid under migration 0010 (before payment records existed) already settled: the net
    payable of the line. It is never recorded as a payment; it only keeps that historical salary from being owed.
    """
    payable = net_payable + adjustments
    settled = paid + baseline
    outstanding = max(payable - settled, ZERO)
    if outstanding <= ZERO:
        return payable, ZERO, "paid"
    return payable, outstanding, "partially_paid" if settled > ZERO else "unpaid"


def money_state(
    session: Session, org: uuid.UUID, run_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Decimal | int]]:
    """Payable / paid / outstanding per run over its included lines (visible rows only: row-level security)."""
    if not run_ids:
        return {}
    legacy_runs = set(
        session.scalars(
            select(PayrollRun.id).where(
                PayrollRun.organization_id == org,
                PayrollRun.id.in_(run_ids),
                PayrollRun.paid_before_payment_records.is_(True),
            )
        )
    )
    lines = session.execute(
        select(PayrollLine.id, PayrollLine.run_id, PayrollLine.net_payable).where(
            PayrollLine.organization_id == org,
            PayrollLine.run_id.in_(run_ids),
            PayrollLine.status == "included",
        )
    ).all()
    adjustments = dict(
        session.execute(
            select(PayrollAdjustment.line_id, func.sum(PayrollAdjustment.amount))
            .where(PayrollAdjustment.organization_id == org, PayrollAdjustment.run_id.in_(run_ids))
            .group_by(PayrollAdjustment.line_id)
        ).all()
    )
    paid = dict(
        session.execute(
            select(PayrollPayment.line_id, func.sum(PayrollPayment.amount))
            .where(PayrollPayment.organization_id == org, PayrollPayment.run_id.in_(run_ids))
            .group_by(PayrollPayment.line_id)
        ).all()
    )
    out: dict[uuid.UUID, dict[str, Decimal | int]] = {
        rid: {
            "payable": ZERO,
            "paid": ZERO,
            "outstanding": ZERO,
            "employees_paid": 0,
            "employees_outstanding": 0,
        }
        for rid in run_ids
    }
    for line_id, run_id, net in lines:
        baseline = net if run_id in legacy_runs else ZERO
        payable, outstanding, status = _line_balance(
            net, adjustments.get(line_id) or ZERO, paid.get(line_id) or ZERO, baseline
        )
        row = out[run_id]
        row["payable"] = Decimal(row["payable"]) + payable
        row["paid"] = Decimal(row["paid"]) + (paid.get(line_id) or ZERO) + baseline
        row["outstanding"] = Decimal(row["outstanding"]) + outstanding
        key = "employees_outstanding" if status != "paid" else "employees_paid"
        row[key] = int(row[key]) + 1
    return out


def _get_run(session: Session, org: uuid.UUID, run_id: uuid.UUID, lock: bool = False) -> PayrollRun:
    stmt = select(PayrollRun).where(PayrollRun.organization_id == org, PayrollRun.id == run_id)
    if lock:
        stmt = stmt.with_for_update()
    run = session.scalars(stmt).first()
    if run is None:
        raise NotFoundError()
    return run


def list_runs(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID | None,
    period: str | None,
    status: str | None,
) -> list[PayrollRunRead]:
    stmt = select(PayrollRun).where(PayrollRun.organization_id == org)
    if branch_id:
        stmt = stmt.where(PayrollRun.branch_id == branch_id)
    if period:
        stmt = stmt.where(PayrollRun.period_start == calc.month_bounds(period)[0])
    if status:
        stmt = stmt.where(PayrollRun.status == status)
    names = branch_names(session, org)
    runs = list(
        session.scalars(stmt.order_by(PayrollRun.period_start.desc(), PayrollRun.branch_id))
    )
    money = money_state(session, org, [r.id for r in runs])
    return [_run_read(r, names, money) for r in runs]


def _open_items(
    session: Session, org: uuid.UUID, run: PayrollRun
) -> tuple[list[tuple[uuid.UUID, date]], list[tuple[uuid.UUID, str]]]:
    """What still blocks a DRAFT payroll: unresolved days (F10) and staff without a salary structure or schedule."""
    branch = _branch(session, org, run.branch_id)
    start, end = run.period_start, run.period_end
    today = _today_at(branch)
    cutoff = min(end, today - timedelta(days=1)) if today <= end else end
    unresolved: list[tuple[uuid.UUID, date]] = []
    line_staff = list(
        session.scalars(
            select(PayrollLine.staff_id).where(
                PayrollLine.organization_id == org,
                PayrollLine.run_id == run.id,
                PayrollLine.status == "included",
            )
        )
    )
    for staff_id in line_staff:
        facts = _day_facts(session, org, run.branch_id, staff_id, start, end)
        unresolved.extend(
            (staff_id, day)
            for day, f in sorted(facts.items())
            if day <= cutoff and calc.is_unresolved(f)
        )
    exceptions: list[tuple[uuid.UUID, str]] = []
    assigned = set(
        session.scalars(
            select(StaffBranchAssignment.staff_id)
            .join(StaffMember, StaffMember.id == StaffBranchAssignment.staff_id)
            .where(
                StaffBranchAssignment.organization_id == org,
                StaffBranchAssignment.branch_id == run.branch_id,
                StaffBranchAssignment.status == "active",
                StaffMember.status == "active",
            )
        )
    )
    salaried = set(
        session.scalars(
            select(SalaryStructure.staff_id).where(
                SalaryStructure.organization_id == org,
                SalaryStructure.status == "active",
                SalaryStructure.effective_from <= end,
                or_(SalaryStructure.effective_to.is_(None), SalaryStructure.effective_to >= start),
            )
        )
    )
    scheduled = set(
        session.scalars(
            select(StaffSchedule.staff_id).where(
                StaffSchedule.organization_id == org,
                StaffSchedule.branch_id == run.branch_id,
                StaffSchedule.status == "active",
                StaffSchedule.effective_from <= end,
                or_(StaffSchedule.effective_to.is_(None), StaffSchedule.effective_to >= start),
            )
        )
    )
    exceptions.extend((s, "no_salary_structure") for s in sorted(assigned - salaried, key=str))
    exceptions.extend((s, "no_schedule") for s in sorted(set(line_staff) - scheduled, key=str))
    inactive_open_salary = set(
        session.scalars(
            select(SalaryStructure.staff_id)
            .join(StaffMember, StaffMember.id == SalaryStructure.staff_id)
            .where(
                SalaryStructure.organization_id == org,
                SalaryStructure.status == "active",
                SalaryStructure.effective_to.is_(None),
                StaffMember.status == "inactive",
            )
        )
    )
    exceptions.extend(
        (staff_id, "salary_end_date_missing") for staff_id in sorted(inactive_open_salary, key=str)
    )
    return unresolved, exceptions


def resolve_day(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, body: DayResolve
) -> None:
    """HR decides a day the records left open. The decision is appended, never edited (the latest wins)."""
    if not ctx.has_permission(Perm.PAYROLL_RESOLVE_DAY, org, branch_id):
        raise ForbiddenError()
    branch = _branch(session, org, branch_id)
    if body.work_date > _today_at(branch):
        raise UnprocessableError("A day that has not happened cannot be resolved.")
    staff = session.scalars(
        select(StaffMember).where(
            StaffMember.organization_id == org, StaffMember.id == body.staff_id
        )
    ).first()
    if (
        staff is None
        or session.scalar(
            select(StaffBranchAssignment.id).where(
                StaffBranchAssignment.organization_id == org,
                StaffBranchAssignment.staff_id == body.staff_id,
                StaffBranchAssignment.branch_id == branch_id,
            )
        )
        is None
    ):
        raise NotFoundError()  # not an employee of this branch: no cross-branch decisions
    facts = _day_facts(session, org, branch_id, body.staff_id, body.work_date, body.work_date)
    if not calc.is_unresolved(facts.get(body.work_date, calc.DayFacts())) and not any(
        True
        for _ in session.scalars(
            select(PayrollDayResolution.id).where(
                PayrollDayResolution.organization_id == org,
                PayrollDayResolution.staff_id == body.staff_id,
                PayrollDayResolution.work_date == body.work_date,
            )
        )
    ):
        raise ConflictError(
            "That day is not open: it has attendance, approved leave or is not scheduled."
        )
    session.add(
        PayrollDayResolution(
            organization_id=org,
            branch_id=branch_id,
            staff_id=body.staff_id,
            work_date=body.work_date,
            resolution=body.resolution,
            reason=body.reason,
            resolved_by=ctx.profile_id,
        )
    )
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.day_resolved",
        "staff_member",
        body.staff_id,
        branch_id,
        work_date=body.work_date.isoformat(),
        resolution=body.resolution,
        reason=body.reason,
    )


def run_detail(session: Session, org: uuid.UUID, run_id: uuid.UUID) -> PayrollRunDetail:
    run = _get_run(session, org, run_id)
    lines = list(
        session.scalars(
            select(PayrollLine)
            .where(PayrollLine.organization_id == org, PayrollLine.run_id == run.id)
            .order_by(PayrollLine.status, PayrollLine.staff_id)
        )
    )
    names = staff_names(session, org, (line.staff_id for line in lines))
    adjustments: dict[uuid.UUID, list[AdjustmentRead]] = {}
    for adj in session.scalars(
        select(PayrollAdjustment)
        .where(PayrollAdjustment.organization_id == org, PayrollAdjustment.run_id == run.id)
        .order_by(PayrollAdjustment.created_at)
    ):
        adjustments.setdefault(adj.line_id, []).append(AdjustmentRead.model_validate(adj))
    payments = _payments_by_line(session, org, run_id=run.id, names=names)
    detail = PayrollRunDetail(
        **_run_read(
            run, branch_names(session, org), money_state(session, org, [run.id])
        ).model_dump(),
        lines=[],
    )
    warnings: set[str] = set()
    for line in lines:
        read = PayrollLineRead.model_validate(line)
        read.staff_name = names.get(line.staff_id)
        read.adjustments = adjustments.get(line.id, [])
        read.run_status = run.status
        _fill_payment_fields(
            read, payments.get(line.id, []), legacy=run.paid_before_payment_records
        )
        detail.lines.append(read)
        warnings.update(
            line.breakdown.get("warnings", []) if isinstance(line.breakdown, dict) else []
        )
    detail.warnings = sorted(warnings)
    if run.status == "DRAFT":
        unresolved, exceptions = _open_items(session, org, run)
        detail.unresolved_days = [
            UnresolvedDay(staff_id=s, staff_name=names.get(s), work_date=d) for s, d in unresolved
        ]
        detail.blocking_exceptions = [
            BlockingException(staff_id=s, staff_name=names.get(s), kind=k) for s, k in exceptions
        ]
    return detail


def _payments_by_line(
    session: Session,
    org: uuid.UUID,
    *,
    run_id: uuid.UUID | None = None,
    line_ids: list[uuid.UUID] | None = None,
    names: dict[uuid.UUID, str] | None = None,
) -> dict[uuid.UUID, list[PayrollPaymentRead]]:
    stmt = select(PayrollPayment).where(PayrollPayment.organization_id == org)
    if run_id is not None:
        stmt = stmt.where(PayrollPayment.run_id == run_id)
    if line_ids is not None:
        stmt = stmt.where(PayrollPayment.line_id.in_(line_ids))
    out: dict[uuid.UUID, list[PayrollPaymentRead]] = {}
    for payment in session.scalars(stmt.order_by(PayrollPayment.created_at)):
        read = PayrollPaymentRead.model_validate(payment)
        read.staff_name = (names or {}).get(payment.staff_id)
        out.setdefault(payment.line_id, []).append(read)
    return out


def _fill_payment_fields(
    read: PayrollLineRead, payments: list[PayrollPaymentRead], legacy: bool = False
) -> None:
    read.payments = payments
    paid = sum((p.amount for p in payments), ZERO)
    baseline = read.net_payable if legacy and read.status == "included" else ZERO
    read.legacy_paid_amount = baseline
    read.adjustment_total = sum((a.amount for a in read.adjustments), ZERO)
    if read.status != "included":
        read.payable_amount = read.paid_amount = read.outstanding_amount = ZERO
        read.payment_status = "paid"
        return
    read.paid_amount = paid + baseline
    payable, outstanding, status = _line_balance(
        read.net_payable, read.adjustment_total, paid, baseline
    )
    read.payable_amount, read.outstanding_amount = payable, outstanding
    read.payment_status = status  # type: ignore[assignment]


def _processing_date(day: int | None, period_end: date) -> date | None:
    if day is None:
        return None
    following = period_end + timedelta(days=1)
    return following.replace(day=day)


def generate(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, period: str
) -> PayrollRunDetail:
    """Create (or recalculate, while DRAFT) the payroll of one branch for one month."""
    if not ctx.has_permission(Perm.PAYROLL_GENERATE, org, branch_id):
        raise ForbiddenError()
    branch = _branch(session, org, branch_id)
    start, end = calc.month_bounds(period)
    settings = org_settings(session, org)
    run = session.scalars(
        select(PayrollRun)
        .where(
            PayrollRun.organization_id == org,
            PayrollRun.branch_id == branch_id,
            PayrollRun.period_start == start,
        )
        .with_for_update()
    ).first()
    if run is not None and run.status != "DRAFT":
        raise ConflictError("This payroll has left draft and can no longer be recalculated.")
    created = run is None
    if run is None:
        run = PayrollRun(
            organization_id=org,
            branch_id=branch_id,
            period_start=start,
            period_end=end,
            salary_divisor=settings.salary_divisor,
            generated_by=ctx.profile_id,
        )
        session.add(run)
        flush(session)
    divisor = run.salary_divisor if not created else settings.salary_divisor
    cutoff = min(end, _today_at(branch) - timedelta(days=1)) if _today_at(branch) <= end else end

    # Employees: everyone whose LATEST salary in the month belongs to this branch.
    structures = list(
        session.scalars(
            select(SalaryStructure).where(
                SalaryStructure.organization_id == org,
                SalaryStructure.status == "active",
                SalaryStructure.effective_from <= end,
                or_(SalaryStructure.effective_to.is_(None), SalaryStructure.effective_to >= start),
            )
        )
    )
    by_staff: dict[uuid.UUID, list[SalaryStructure]] = {}
    for s in structures:
        by_staff.setdefault(s.staff_id, []).append(s)
    home = {
        staff_id: max(rows, key=lambda r: r.effective_from).branch_id
        for staff_id, rows in by_staff.items()
    }
    members = {
        m.id: m
        for m in session.scalars(
            select(StaffMember).where(
                StaffMember.organization_id == org, StaffMember.id.in_(list(by_staff))
            )
        )
    }
    existing = {
        line.staff_id: line
        for line in session.scalars(
            select(PayrollLine).where(
                PayrollLine.organization_id == org, PayrollLine.run_id == run.id
            )
        )
    }
    included: set[uuid.UUID] = set()
    for staff_id, rows in by_staff.items():
        if home[staff_id] != branch_id or staff_id not in members:
            continue
        member = members[staff_id]
        result = calc.calculate(
            period_start=start,
            period_end=end,
            divisor=divisor,
            structures=[
                calc.Structure(
                    r.id, r.branch_id, r.monthly_salary, r.effective_from, r.effective_to
                )
                for r in sorted(rows, key=lambda r: r.effective_from)
            ],
            employed_from=member.joined_on,
            facts=_day_facts(session, org, branch_id, staff_id, start, end),
            cutoff=cutoff,
            advances=_eligible_advances(session, org, staff_id, start),
        )
        if result.employed_days == 0:
            continue
        line = existing.get(staff_id)
        values = {
            "status": "included",
            "monthly_salary": result.monthly_salary,
            "period_days": result.period_days,
            "employed_days": result.employed_days,
            "paid_leave_days": result.paid_leave_days,
            "unpaid_leave_days": result.unpaid_leave_days,
            "absence_days": result.absence_days,
            "half_days": result.half_days,
            "gross_earnings": result.gross_earnings,
            "unpaid_deduction": result.unpaid_deduction,
            "advance_recovery": result.advance_recovery,
            "other_earnings": ZERO,
            "other_deductions": ZERO,
            "net_payable": result.net_payable,
            "breakdown": result.breakdown,
        }
        if line is None:
            line = PayrollLine(
                organization_id=org,
                run_id=run.id,
                staff_id=staff_id,
                branch_id=branch_id,
                period_start=start,
                **values,
            )
            session.add(line)
        else:
            for key, value in values.items():
                setattr(line, key, value)
        try:
            with session.begin_nested():
                session.flush()
        except (
            Exception
        ) as exc:  # another branch's payroll already includes this employee this month
            from sqlalchemy.exc import DBAPIError

            if not isinstance(exc, DBAPIError):
                raise
            if line in session:
                session.expunge(line)
            continue
        included.add(staff_id)
    for staff_id, line in existing.items():
        if staff_id not in included and line.status == "included":
            line.status = "excluded"
            for key in ("gross_earnings", "unpaid_deduction", "advance_recovery", "net_payable"):
                setattr(line, key, ZERO)
            line.breakdown = {"excluded": "no salary at this branch in this month on recalculation"}
    flush(session)
    _refresh_totals(session, org, run)
    run.generated_by = ctx.profile_id
    run.generated_at = _now()
    run.processing_date = _processing_date(effective_processing_day(session, org, branch_id), end)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.generated" if created else "payroll.regenerated",
        "payroll_run",
        run.id,
        branch_id,
        period=period,
        employees=run.employee_count,
        net_total=run.net_total,
    )
    return run_detail(session, org, run.id)


def _refresh_totals(session: Session, org: uuid.UUID, run: PayrollRun) -> None:
    lines = list(
        session.scalars(
            select(PayrollLine).where(
                PayrollLine.organization_id == org,
                PayrollLine.run_id == run.id,
                PayrollLine.status == "included",
            )
        )
    )
    run.employee_count = len(lines)
    run.gross_total = sum((x.gross_earnings for x in lines), ZERO)
    run.unpaid_deduction_total = sum((x.unpaid_deduction for x in lines), ZERO)
    run.advance_recovery_total = sum((x.advance_recovery for x in lines), ZERO)
    run.net_total = sum((x.net_payable for x in lines), ZERO)


def _recalculate_diff(session: Session, org: uuid.UUID, run: PayrollRun) -> list[str]:
    """Compare current records to stored lines without writing any payroll values."""
    start, end = run.period_start, run.period_end
    structures = list(
        session.scalars(
            select(SalaryStructure).where(
                SalaryStructure.organization_id == org,
                SalaryStructure.status == "active",
                SalaryStructure.effective_from <= end,
                or_(SalaryStructure.effective_to.is_(None), SalaryStructure.effective_to >= start),
            )
        )
    )
    by_staff: dict[uuid.UUID, list[SalaryStructure]] = {}
    for row in structures:
        by_staff.setdefault(row.staff_id, []).append(row)
    lines = {
        line.staff_id: line
        for line in session.scalars(
            select(PayrollLine).where(
                PayrollLine.organization_id == org,
                PayrollLine.run_id == run.id,
                PayrollLine.status == "included",
            )
        )
    }
    settings = org_settings(session, org)
    differed: list[str] = []
    current_ids: set[uuid.UUID] = set()
    for staff_id, rows in by_staff.items():
        member = session.get(StaffMember, staff_id)
        if member is None or member.organization_id != org:
            continue
        if max(rows, key=lambda r: r.effective_from).branch_id != run.branch_id:
            continue
        result = calc.calculate(
            period_start=start,
            period_end=end,
            divisor=run.salary_divisor or settings.salary_divisor,
            structures=[
                calc.Structure(
                    r.id, r.branch_id, r.monthly_salary, r.effective_from, r.effective_to
                )
                for r in sorted(rows, key=lambda r: r.effective_from)
            ],
            employed_from=member.joined_on,
            facts=_day_facts(session, org, run.branch_id, staff_id, start, end),
            cutoff=end,
            advances=_eligible_advances(session, org, staff_id, start),
        )
        if result.employed_days == 0:
            continue
        current_ids.add(staff_id)
        line = lines.get(staff_id)
        if line is None:
            differed.append(member.full_name or str(staff_id))
            continue
        stored = (
            line.period_days,
            line.employed_days,
            line.gross_earnings,
            line.unpaid_deduction,
            line.advance_recovery,
            line.net_payable,
        )
        current = (
            result.period_days,
            result.employed_days,
            result.gross_earnings,
            result.unpaid_deduction,
            result.advance_recovery,
            result.net_payable,
        )
        if stored != current:
            differed.append(member.full_name or str(staff_id))
    for staff_id in set(lines) - current_ids:
        missing_member = session.get(StaffMember, staff_id)
        differed.append(
            missing_member.full_name
            if missing_member and missing_member.full_name
            else str(staff_id)
        )
    return differed


def _transition(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    run_id: uuid.UUID,
    expected: tuple[str, ...],
    permission: str,
) -> PayrollRun:
    run = _get_run(session, org, run_id, lock=True)
    if not ctx.has_permission(permission, org, run.branch_id):
        raise ForbiddenError()
    if run.status not in expected:
        raise ConflictError(f"This payroll is {run.status.lower()}; that step is not possible now.")
    return run


def submit(
    session: Session, ctx: AuthContext, org: uuid.UUID, run_id: uuid.UUID
) -> PayrollRunDetail:
    run = _transition(session, ctx, org, run_id, ("DRAFT",), Perm.PAYROLL_REVIEW)
    branch = _branch(session, org, run.branch_id)
    if _today_at(branch) <= run.period_end:
        raise ConflictError(
            f"This payroll period ends on {run.period_end.isoformat()} at this branch. Submit only after the period end."
        )
    if run.employee_count == 0:
        raise UnprocessableError("This payroll has no employees; nothing to submit.")
    stale = session.scalars(
        select(PayrollDayResolution.id)
        .where(
            PayrollDayResolution.organization_id == org,
            PayrollDayResolution.staff_id.in_(
                select(PayrollLine.staff_id).where(
                    PayrollLine.organization_id == org, PayrollLine.run_id == run.id
                )
            ),
            PayrollDayResolution.work_date >= run.period_start,
            PayrollDayResolution.work_date <= run.period_end,
            PayrollDayResolution.resolved_at > run.generated_at,
        )
        .limit(1)
    ).first()
    if (
        stale is not None
    ):  # a day was decided after the lines were calculated: they may be out of date
        raise ConflictError(
            "A day was resolved after this payroll was calculated. Recalculate it first."
        )
    differed = _recalculate_diff(session, org, run)
    if differed:
        raise ConflictError(
            "Payroll figures changed; recalculate before this step. Differs: "
            + ", ".join(sorted(set(differed)))
        )
    unresolved, exceptions = _open_items(session, org, run)
    if unresolved or exceptions:
        raise UnprocessableError(
            f"{len(unresolved)} unresolved day(s) and {len(exceptions)} blocking exception(s) must be cleared "
            "before this payroll can leave draft."
        )
    run.status, run.reviewed_by, run.reviewed_at = "REVIEWED", ctx.profile_id, _now()
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.reviewed",
        "payroll_run",
        run.id,
        run.branch_id,
        net_total=run.net_total,
    )
    return run_detail(session, org, run.id)


def _separate(
    session: Session, ctx: AuthContext, org: uuid.UUID, run: PayrollRun, override: str | None
) -> None:
    """Whoever prepared a payroll cannot approve or finalize it; only the Admin may, with a reason (audited)."""
    if run.generated_by != ctx.profile_id:
        return
    if (
        override is None
        or not override.strip()
        or not ctx.has_permission(Perm.SALARY_MANAGE, org, run.branch_id)
    ):
        raise ForbiddenError("The person who prepared a payroll cannot approve or finalize it.")
    run.override_reason = override.strip()
    audit(
        session,
        ctx,
        org,
        "payroll.separation_override",
        "payroll_run",
        run.id,
        run.branch_id,
        reason=run.override_reason,
    )


def approve(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    run_id: uuid.UUID,
    override: str | None = None,
) -> PayrollRunDetail:
    run = _transition(session, ctx, org, run_id, ("REVIEWED",), Perm.PAYROLL_APPROVE)
    branch = _branch(session, org, run.branch_id)
    if _today_at(branch) <= run.period_end:
        raise ConflictError(
            f"This payroll period ends on {run.period_end.isoformat()} at this branch. Approve only after the period end."
        )
    differed = _recalculate_diff(session, org, run)
    if differed:
        raise ConflictError(
            "Payroll figures changed; recalculate before this step. Differs: "
            + ", ".join(sorted(set(differed)))
        )
    _separate(session, ctx, org, run, override)
    run.status, run.approved_by, run.approved_at = "APPROVED", ctx.profile_id, _now()
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.approved",
        "payroll_run",
        run.id,
        run.branch_id,
        net_total=run.net_total,
    )
    return run_detail(session, org, run.id)


def reject(
    session: Session, ctx: AuthContext, org: uuid.UUID, run_id: uuid.UUID, reason: str
) -> PayrollRunDetail:
    run = _transition(session, ctx, org, run_id, ("REVIEWED", "APPROVED"), Perm.PAYROLL_APPROVE)
    previous = run.status
    run.status = "DRAFT"
    run.rejected_by, run.rejected_at, run.rejection_reason = ctx.profile_id, _now(), reason
    run.reviewed_by = run.reviewed_at = run.approved_by = run.approved_at = None
    run.override_reason = None
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.rejected",
        "payroll_run",
        run.id,
        run.branch_id,
        from_status=previous,
        reason=reason,
    )
    return run_detail(session, org, run.id)


def finalize(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    run_id: uuid.UUID,
    override: str | None = None,
) -> PayrollRunDetail:
    """Lock the payroll and book the planned advance recoveries, exactly once, in one transaction."""
    run = _transition(session, ctx, org, run_id, ("APPROVED",), Perm.PAYROLL_FINALIZE)
    branch = _branch(session, org, run.branch_id)
    if _today_at(branch) <= run.period_end:
        raise ConflictError(
            f"This payroll period ends on {run.period_end.isoformat()} at this branch. Finalize only after the period end."
        )
    differed = _recalculate_diff(session, org, run)
    if differed:
        raise ConflictError(
            "Payroll figures changed; recalculate before this step. Differs: "
            + ", ".join(sorted(set(differed)))
        )
    _separate(session, ctx, org, run, override)
    lines = list(
        session.scalars(
            select(PayrollLine).where(
                PayrollLine.organization_id == org,
                PayrollLine.run_id == run.id,
                PayrollLine.status == "included",
            )
        )
    )
    for line in lines:
        planned = (
            line.breakdown.get("advance_recoveries", []) if isinstance(line.breakdown, dict) else []
        )
        for item in planned:
            advance = session.scalars(
                select(SalaryAdvance)
                .where(
                    SalaryAdvance.organization_id == org,
                    SalaryAdvance.id == uuid.UUID(item["advance_id"]),
                )
                .with_for_update()
            ).first()
            amount = Decimal(item["amount"])
            if advance is None or (advance.paid_amount or ZERO) - advance.recovered_amount < amount:
                raise ConflictError(
                    "An advance changed since this payroll was calculated. Reject it and recalculate."
                )
            session.add(
                AdvanceRecovery(
                    organization_id=org,
                    branch_id=run.branch_id,
                    advance_id=advance.id,
                    line_id=line.id,
                    amount=amount,
                    created_by=ctx.profile_id,
                )
            )
            advance.recovered_amount = advance.recovered_amount + amount
            advance.status = (
                "RECOVERED"
                if advance.recovered_amount >= (advance.paid_amount or ZERO)
                else "PARTIALLY_RECOVERED"
            )
            flush(session)
            audit(
                session,
                ctx,
                org,
                "advance.recovered",
                "salary_advance",
                advance.id,
                advance.branch_id,
                amount=amount,
                payroll_run_id=run.id,
                recovered_total=advance.recovered_amount,
            )
    run.status, run.finalized_by, run.finalized_at = "FINALIZED", ctx.profile_id, _now()
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.finalized",
        "payroll_run",
        run.id,
        run.branch_id,
        net_total=run.net_total,
        employees=run.employee_count,
    )
    return run_detail(session, org, run.id)


def _locked_line_balances(
    session: Session, org: uuid.UUID, run_id: uuid.UUID, legacy: bool = False
) -> list[tuple[PayrollLine, Decimal, Decimal]]:
    """Included lines of a run with (payable, outstanding). Callers hold the run row lock; the database re-checks."""
    lines = list(
        session.scalars(
            select(PayrollLine)
            .where(
                PayrollLine.organization_id == org,
                PayrollLine.run_id == run_id,
                PayrollLine.status == "included",
            )
            .order_by(PayrollLine.staff_id)
        )
    )
    ids = [line.id for line in lines]
    adjustments: dict[uuid.UUID, Decimal] = {}
    paid: dict[uuid.UUID, Decimal] = {}
    if ids:
        adjustments = {
            k: v or ZERO
            for k, v in session.execute(
                select(PayrollAdjustment.line_id, func.sum(PayrollAdjustment.amount))
                .where(PayrollAdjustment.organization_id == org, PayrollAdjustment.line_id.in_(ids))
                .group_by(PayrollAdjustment.line_id)
            ).all()
        }
        paid = {
            k: v or ZERO
            for k, v in session.execute(
                select(PayrollPayment.line_id, func.sum(PayrollPayment.amount))
                .where(PayrollPayment.organization_id == org, PayrollPayment.line_id.in_(ids))
                .group_by(PayrollPayment.line_id)
            ).all()
        }
    out = []
    for line in lines:
        payable, outstanding, _ = _line_balance(
            line.net_payable,
            adjustments.get(line.id, ZERO),
            paid.get(line.id, ZERO),
            line.net_payable if legacy else ZERO,
        )
        out.append((line, payable, outstanding))
    return out


def _sync_payment_status(
    session: Session, ctx: AuthContext, org: uuid.UUID, run: PayrollRun, last_date: date | None
) -> None:
    """FINALIZED/PARTIALLY_PAID -> PARTIALLY_PAID or PAID from the employee balances (never PAID with a balance)."""
    outstanding = sum(
        (
            o
            for _, _, o in _locked_line_balances(
                session, org, run.id, run.paid_before_payment_records
            )
        ),
        ZERO,
    )
    previous = run.status
    if outstanding > ZERO:
        if run.status == "PAID":
            run.status = "PARTIALLY_PAID"
            if (
                not run.paid_before_payment_records
            ):  # a legacy run keeps its historical payment record
                run.paid_by = run.paid_at = run.payment_date = None
            action = "payroll.reopened"
        elif run.status == "FINALIZED":
            run.status = "PARTIALLY_PAID"
            action = "payroll.partially_paid"
        else:
            return
    else:
        if run.status == "PAID":
            return
        run.status = "PAID"
        if not run.paid_before_payment_records:
            run.paid_by, run.paid_at, run.payment_date = ctx.profile_id, _now(), last_date
        action = "payroll.paid"
    flush(session)
    audit(
        session,
        ctx,
        org,
        action,
        "payroll_run",
        run.id,
        run.branch_id,
        from_status=previous,
        to_status=run.status,
        outstanding=outstanding,
    )


def _record_payment(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    run: PayrollRun,
    line: PayrollLine,
    amount: Decimal,
    body: PayrollPay | PayrollLinePay,
) -> None:
    own = session.scalar(
        select(StaffMember.user_profile_id).where(
            StaffMember.organization_id == org, StaffMember.id == line.staff_id
        )
    )
    if own is not None and own == ctx.profile_id:
        raise ForbiddenError("Nobody records the payment of their own salary.")
    session.add(
        PayrollPayment(
            organization_id=org,
            branch_id=run.branch_id,
            run_id=run.id,
            line_id=line.id,
            staff_id=line.staff_id,
            amount=amount,
            payment_date=body.payment_date,
            payment_method=body.payment_method,
            payment_reference=body.payment_reference,
            recorded_by=ctx.profile_id,
        )
    )
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.payment_recorded",
        "payroll_line",
        line.id,
        run.branch_id,
        staff_id=line.staff_id,
        payroll_run_id=run.id,
        amount=amount,
        payment_method=body.payment_method,
        payment_date=body.payment_date.isoformat(),
        payment_reference=body.payment_reference,
    )


def pay_line(
    session: Session, ctx: AuthContext, org: uuid.UUID, line_id: uuid.UUID, body: PayrollLinePay
) -> PayrollRunDetail:
    """Record ONE payment to ONE employee (partial or full). The run becomes PAID only when everyone is paid."""
    line = session.scalars(
        select(PayrollLine).where(PayrollLine.organization_id == org, PayrollLine.id == line_id)
    ).first()
    if line is None:
        raise NotFoundError()
    run = _transition(
        session, ctx, org, line.run_id, ("FINALIZED", "PARTIALLY_PAID"), Perm.PAYROLL_PAY
    )
    balances = {
        ln.id: (payable, outstanding)
        for ln, payable, outstanding in _locked_line_balances(
            session, org, run.id, run.paid_before_payment_records
        )
    }
    if line.id not in balances:
        raise ConflictError("This employee is not part of the payroll.")
    outstanding = balances[line.id][1]
    if outstanding <= ZERO:
        raise ConflictError("This employee has already been paid in full.")
    if body.amount > outstanding:
        raise ConflictError(
            f"The payment is more than the amount still payable ({outstanding} remaining)."
        )
    _record_payment(session, ctx, org, run, line, body.amount, body)
    _sync_payment_status(session, ctx, org, run, body.payment_date)
    return run_detail(session, org, run.id)


def pay(
    session: Session, ctx: AuthContext, org: uuid.UUID, run_id: uuid.UUID, body: PayrollPay
) -> PayrollRunDetail:
    """Pay EVERY employee's outstanding balance in one step (one payment record per employee)."""
    run = _transition(session, ctx, org, run_id, ("FINALIZED", "PARTIALLY_PAID"), Perm.PAYROLL_PAY)
    due = [
        (line, o)
        for line, _, o in _locked_line_balances(
            session, org, run.id, run.paid_before_payment_records
        )
        if o > ZERO
    ]
    for line, amount in due:
        _record_payment(session, ctx, org, run, line, amount, body)
    _sync_payment_status(session, ctx, org, run, body.payment_date)
    return run_detail(session, org, run.id)


def list_payments(session: Session, org: uuid.UUID, run_id: uuid.UUID) -> list[PayrollPaymentRead]:
    run = _get_run(session, org, run_id)
    names = staff_names(
        session,
        org,
        session.scalars(
            select(PayrollPayment.staff_id).where(
                PayrollPayment.organization_id == org, PayrollPayment.run_id == run.id
            )
        ),
    )
    grouped = _payments_by_line(session, org, run_id=run.id, names=names)
    return sorted((p for rows in grouped.values() for p in rows), key=lambda p: p.created_at)


def add_adjustment(
    session: Session, ctx: AuthContext, org: uuid.UUID, line_id: uuid.UUID, body: AdjustmentCreate
) -> PayrollRunDetail:
    if body.amount == 0:
        raise UnprocessableError("An adjustment needs a non-zero amount.")
    line = session.scalars(
        select(PayrollLine).where(PayrollLine.organization_id == org, PayrollLine.id == line_id)
    ).first()
    if line is None:
        raise NotFoundError()
    run = _get_run(session, org, line.run_id)
    if not ctx.has_permission(Perm.PAYROLL_FINALIZE, org, run.branch_id):
        raise ForbiddenError()
    if run.status not in ("FINALIZED", "PARTIALLY_PAID", "PAID"):
        raise ConflictError("Before finalization, recalculate the payroll instead of adjusting it.")
    adj = PayrollAdjustment(
        organization_id=org,
        branch_id=run.branch_id,
        run_id=run.id,
        line_id=line.id,
        amount=body.amount,
        reason=body.reason,
        created_by=ctx.profile_id,
    )
    session.add(adj)
    flush(session)
    audit(
        session,
        ctx,
        org,
        "payroll.adjusted",
        "payroll_line",
        line.id,
        run.branch_id,
        amount=body.amount,
        reason=body.reason,
        staff_id=line.staff_id,
        net_payable_original=line.net_payable,
    )
    # A positive adjustment after payment leaves a balance: the run is reopened as partially paid. A negative one
    # can settle the last balance (then the run is paid).
    if run.status in ("PAID", "PARTIALLY_PAID"):
        run = _get_run(session, org, run.id, lock=True)
        if run.status == "PAID" or ctx.has_permission(Perm.PAYROLL_PAY, org, run.branch_id):
            _sync_payment_status(session, ctx, org, run, run.payment_date or _now().date())
    return run_detail(session, org, run.id)


def my_payroll(session: Session, ctx: AuthContext, org: uuid.UUID) -> list[PayrollLineRead]:
    """The caller's own lines of FINALIZED or PAID payrolls (row-level security shows nothing else)."""
    mine = list(
        session.scalars(
            select(StaffMember.id).where(
                StaffMember.organization_id == org, StaffMember.user_profile_id == ctx.profile_id
            )
        )
    )
    if not mine:
        return []
    lines = list(
        session.scalars(
            select(PayrollLine)
            .where(
                PayrollLine.organization_id == org,
                PayrollLine.staff_id.in_(mine),
                PayrollLine.status == "included",
            )
            .order_by(PayrollLine.period_start.desc())
        )
    )
    adjustments: dict[uuid.UUID, list[AdjustmentRead]] = {}
    for adj in session.scalars(
        select(PayrollAdjustment)
        .where(
            PayrollAdjustment.organization_id == org,
            PayrollAdjustment.line_id.in_([line.id for line in lines]),
        )
        .order_by(PayrollAdjustment.created_at)
    ):
        adjustments.setdefault(adj.line_id, []).append(AdjustmentRead.model_validate(adj))
    payments = _payments_by_line(session, org, line_ids=[line.id for line in lines])
    out = []
    for line in lines:
        read = PayrollLineRead.model_validate(line)
        read.run_status = "FINALIZED"
        read.adjustments = adjustments.get(line.id, [])
        legacy = bool(
            session.scalar(select(func.salonos_private.payroll_line_legacy_paid(org, line.id)))
        )
        _fill_payment_fields(read, payments.get(line.id, []), legacy=legacy)
        out.append(read)
    return out


def run_csv(session: Session, org: uuid.UUID, run_id: uuid.UUID) -> str:
    detail = run_detail(session, org, run_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "branch",
            "period",
            "status",
            "employee",
            "monthly_salary",
            "period_days",
            "employed_days",
            "paid_leave_days",
            "unpaid_leave_days",
            "absence_days",
            "half_days",
            "gross",
            "unpaid_deduction",
            "advance_recovery",
            "half_day_deduction",
            "net_payable",
            "adjustments",
            "payable",
            "paid",
            "outstanding",
            "payment_status",
        ]
    )
    for line in detail.lines:
        if line.status != "included":
            continue
        writer.writerow(
            [
                detail.branch_name,
                detail.period_start.strftime("%Y-%m"),
                detail.status,
                line.staff_name,
                line.monthly_salary,
                line.period_days,
                line.employed_days,
                line.paid_leave_days,
                line.unpaid_leave_days,
                line.absence_days,
                line.half_days,
                line.gross_earnings,
                line.unpaid_deduction,
                line.advance_recovery,
                (
                    line.breakdown.get("half_day_deduction", "0.00")
                    if isinstance(line.breakdown, dict)
                    else "0.00"
                ),
                line.net_payable,
                line.adjustment_total,
                line.payable_amount,
                line.paid_amount,
                line.outstanding_amount,
                line.payment_status,
            ]
        )
    return buffer.getvalue()

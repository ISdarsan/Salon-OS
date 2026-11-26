"""Deterministic payroll arithmetic (pure functions, no database).

Rules (Phase 8 brief; see docs/architecture/PHASE8_DESIGN.md):
  * Monthly fixed salary. Gross for the month = the salary of each day the employee is employed (has a salary
    structure), prorated: monthly salary x employed days / period days. A full month at one salary = that salary.
  * Divisor ("period days"): `calendar_days` (default) = days in the month; `fixed_30` = 30. With `fixed_30` a full
    month still earns exactly the monthly salary, and a partial month earns salary / 30 per employed day (capped
    at the monthly salary).
  * Daily rate = monthly salary of that day / divisor days (calendar days of the month, or 30). It is kept exact (never
    rounded per day); each deduction component is rounded half-up to paise ONCE, and the components are then added.
  * Approved PAID leave: no deduction. Approved UNPAID leave: one daily rate per calendar day of leave.
  * Unapproved absence (an ABSENT record, an ON_LEAVE record without an approved leave, or a scheduled working day
    with no attendance and no approved leave) is unpaid: one daily rate per day.
  * HALF_DAY attendance (the employee worked half the day) is an unpaid half-day absence: HALF the daily rate, unless
    an approved PAID leave covers that day (paid half-day leave: no deduction). A half day inside an approved UNPAID
    leave is also half a daily rate (the employee did work half of it).
  * PENDING_REVIEW records are counted and reported but NOT deducted until they are reviewed.
  * Days after the cut-off (the payroll is generated before the month ended) are not judged.
  * Advance recovery = the outstanding paid-but-unrecovered amount of eligible advances (oldest first), never more
    than what remains payable.
  * No statutory deduction is applied. Money is Decimal, rounded half-up to paise once per component.
"""

from __future__ import annotations

import calendar
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def month_bounds(period: str) -> tuple[date, date]:
    year, month = (int(x) for x in period.split("-"))
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def days(start: date, end: date) -> Iterable[date]:
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


@dataclass(frozen=True)
class Structure:
    id: uuid.UUID
    branch_id: uuid.UUID
    monthly_salary: Decimal
    effective_from: date
    effective_to: date | None

    def covers(self, day: date) -> bool:
        return self.effective_from <= day and (
            self.effective_to is None or day <= self.effective_to
        )


@dataclass(frozen=True)
class Advance:
    id: uuid.UUID
    outstanding: Decimal


@dataclass
class DayFacts:
    """What the records say about one day. Built by the service from attendance, leave and schedules."""

    leave: str | None = None  # 'paid' | 'unpaid' | None (approved leave covering the day)
    attendance: set[str] = field(default_factory=set)  # attendance statuses recorded that day
    scheduled: bool = False  # a working day according to the schedule (after overrides)


@dataclass
class LineResult:
    monthly_salary: Decimal
    period_days: int
    employed_days: int
    paid_leave_days: int
    unpaid_leave_days: int
    absence_days: int
    half_days: int
    pending_days: int
    gross_earnings: Decimal
    unpaid_deduction: Decimal  # absence + unpaid leave + half-day deductions
    half_day_deduction: Decimal  # the part of `unpaid_deduction` caused by half days
    advance_recovery: Decimal
    net_payable: Decimal
    breakdown: dict[str, Any]
    unresolved_days: int = 0


def is_unresolved(facts: DayFacts) -> bool:
    """A scheduled day with no attendance and no approved leave: not absent until HR resolves it (F10)."""
    return facts.scheduled and facts.leave is None and not facts.attendance


def _classify(facts: DayFacts) -> str:
    """'paid_leave' | 'unpaid_leave' | 'absence' | 'half_day' | 'pending' | 'present' | 'off'."""
    if facts.leave == "paid":
        return "paid_leave"  # paid leave (also half-day paid leave): never a deduction
    if facts.leave == "unpaid":
        # worked half of an unpaid-leave day: only the other half is unpaid
        return "half_day" if "HALF_DAY" in facts.attendance else "unpaid_leave"
    statuses = facts.attendance
    if statuses:
        if statuses & {"PRESENT", "LATE"}:
            return "present"
        if "HALF_DAY" in statuses:
            return "half_day"
        if "PENDING_REVIEW" in statuses:
            return "pending"
        # ABSENT, or ON_LEAVE without an approved leave request: unapproved absence
        return "absence"
    return "unresolved" if facts.scheduled else "off"


def calculate(
    *,
    period_start: date,
    period_end: date,
    divisor: str,
    structures: Sequence[Structure],
    employed_from: date | None,
    facts: dict[date, DayFacts],
    cutoff: date,
    advances: Sequence[Advance],
) -> LineResult:
    """One employee's payroll line. `structures` are the employee's active salary structures (any branch)."""
    period_days = (period_end - period_start).days + 1
    divisor_days = 30 if divisor == "fixed_30" else period_days

    employed: dict[date, Structure] = {}
    for day in days(period_start, period_end):
        if employed_from is not None and day < employed_from:
            continue
        for structure in structures:
            if structure.covers(day):
                employed[day] = structure
                break
    employed_days = len(employed)
    latest = employed[max(employed)] if employed else None
    monthly = latest.monthly_salary if latest else ZERO

    # ---- gross
    segments: dict[uuid.UUID, dict[str, Any]] = {}
    for day, structure in employed.items():
        seg = segments.setdefault(
            structure.id,
            {
                "structure_id": str(structure.id),
                "monthly_salary": str(structure.monthly_salary),
                "from": day.isoformat(),
                "to": day.isoformat(),
                "days": 0,
            },
        )
        seg["days"] += 1
        seg["from"] = min(seg["from"], day.isoformat())
        seg["to"] = max(seg["to"], day.isoformat())
    if employed_days == period_days and len(segments) == 1 and latest is not None:
        gross_exact = latest.monthly_salary  # a full month at one salary is exactly that salary
    else:
        gross_exact = sum(
            (
                Decimal(seg["monthly_salary"]) * seg["days"] / divisor_days
                for seg in segments.values()
            ),
            Decimal(0),
        )
        if divisor == "fixed_30" and latest is not None:
            gross_exact = min(
                gross_exact, max(s.monthly_salary for s in structures if s.id in segments)
            )
    gross = money(gross_exact)

    # ---- attendance and leave
    counts = {
        k: 0
        for k in (
            "paid_leave",
            "unpaid_leave",
            "absence",
            "half_day",
            "pending",
            "present",
            "off",
            "unresolved",
        )
    }
    unpaid_dates: list[dict[str, str]] = []
    unresolved_dates: list[str] = []
    full_exact = Decimal(0)
    half_exact = Decimal(0)
    not_judged = 0
    for day, structure in sorted(employed.items()):
        if day > cutoff:
            not_judged += 1
            continue
        kind = _classify(facts.get(day, DayFacts()))
        counts[kind] += 1
        if kind == "unresolved":
            unresolved_dates.append(day.isoformat())
        if kind in ("unpaid_leave", "absence"):
            rate = structure.monthly_salary / divisor_days
            full_exact += rate
            unpaid_dates.append(
                {
                    "date": day.isoformat(),
                    "kind": kind,
                    "daily_rate": str(money(rate)),
                    "fraction": "1",
                    "deduction": str(money(rate)),
                }
            )
        elif kind == "half_day":
            rate = structure.monthly_salary / divisor_days
            half_exact += rate / 2
            unpaid_dates.append(
                {
                    "date": day.isoformat(),
                    "kind": kind,
                    "daily_rate": str(money(rate)),
                    "fraction": "0.5",
                    "deduction": str(money(rate / 2)),
                }
            )
    full_deduction = money(full_exact)
    half_deduction = money(half_exact)
    deduction = min(full_deduction + half_deduction, gross)
    half_deduction = min(half_deduction, deduction)
    after_deduction = gross - deduction

    # ---- advance recovery (oldest first, never more than what remains)
    remaining = after_deduction
    planned: list[dict[str, str]] = []
    recovery = ZERO
    for advance in advances:
        if remaining <= ZERO:
            break
        take = min(advance.outstanding, remaining)
        if take > ZERO:
            planned.append({"advance_id": str(advance.id), "amount": str(take)})
            recovery += take
            remaining -= take
    net = after_deduction - recovery

    warnings: list[str] = []
    if not_judged:
        warnings.append(
            f"{not_judged} day(s) after {cutoff.isoformat()} were not judged (month not finished)."
        )
    if counts["half_day"]:
        warnings.append(
            f"{counts['half_day']} half day(s) deducted at half the daily rate: {half_deduction}."
        )
    if counts["pending"]:
        warnings.append("Some attendance records are pending review and were not deducted.")
    if counts["unresolved"]:
        warnings.append(
            f"{counts['unresolved']} scheduled day(s) have no attendance and no approved leave: HR must resolve them "
            "(present, paid leave, unpaid leave or absent) before this payroll can leave draft."
        )
    carried = sum((a.outstanding for a in advances), ZERO) - recovery
    if carried > ZERO:
        warnings.append(f"Advance balance of {carried} is carried to a later payroll.")

    return LineResult(
        monthly_salary=monthly,
        period_days=period_days,
        employed_days=employed_days,
        paid_leave_days=counts["paid_leave"],
        unpaid_leave_days=counts["unpaid_leave"],
        absence_days=counts["absence"],
        half_days=counts["half_day"],
        pending_days=counts["pending"],
        gross_earnings=gross,
        unpaid_deduction=deduction,
        half_day_deduction=half_deduction,
        advance_recovery=recovery,
        net_payable=net,
        unresolved_days=counts["unresolved"],
        breakdown={
            "divisor": divisor,
            "divisor_days": divisor_days,
            "period_days": period_days,
            "employed_days": employed_days,
            "cutoff": cutoff.isoformat(),
            "segments": sorted(segments.values(), key=lambda s: s["from"]),
            "days": {k: v for k, v in counts.items()},
            "leave_and_absence_deduction": str(full_deduction),
            "half_days": counts["half_day"],
            "half_day_deduction": str(half_deduction),
            "rounding": "daily rate kept exact; each component rounded half-up to paise once",
            "unpaid_dates": unpaid_dates,
            "unresolved_dates": unresolved_dates,
            "advance_recoveries": planned,
            "statutory_deductions": "not calculated: PF, ESI, TDS and professional tax are not computed until the accountant specifies them",
            "warnings": warnings,
        },
    )

"""Payroll arithmetic (pure, deterministic): proration, leave, absence, advances, divisors, month boundaries."""

import uuid
from datetime import date
from decimal import Decimal

from app.services import payroll_calc as calc

S = uuid.UUID(int=1)
JAN = (date(2026, 1, 1), date(2026, 1, 31))
D = Decimal


def structure(
    amount: str, start: date = date(2025, 1, 1), end: date | None = None, sid: int = 1
) -> calc.Structure:
    return calc.Structure(uuid.UUID(int=sid), uuid.UUID(int=99), D(amount), start, end)


def run(
    structures: list[calc.Structure],
    *,
    period: tuple[date, date] = JAN,
    divisor: str = "calendar_days",
    facts: dict[date, calc.DayFacts] | None = None,
    cutoff: date | None = None,
    advances: list[calc.Advance] | None = None,
    employed_from: date | None = None,
) -> calc.LineResult:
    return calc.calculate(
        period_start=period[0],
        period_end=period[1],
        divisor=divisor,
        structures=structures,
        employed_from=employed_from,
        facts=facts or {},
        cutoff=cutoff or period[1],
        advances=advances or [],
    )


def test_a_full_month_earns_exactly_the_monthly_salary() -> None:
    r = run([structure("25000.00")])
    assert (r.gross_earnings, r.unpaid_deduction, r.advance_recovery, r.net_payable) == (
        D("25000.00"),
        D("0.00"),
        D("0.00"),
        D("25000.00"),
    )
    assert (r.period_days, r.employed_days) == (31, 31)
    assert r.breakdown["statutory_deductions"].startswith(
        "not calculated"
    )  # Stage 7: shown clearly


def test_the_brief_example_salary_minus_a_paid_advance() -> None:
    r = run([structure("25000.00")], advances=[calc.Advance(uuid.uuid4(), D("5000.00"))])
    assert (r.gross_earnings, r.advance_recovery, r.net_payable) == (
        D("25000.00"),
        D("5000.00"),
        D("20000.00"),
    )


def test_only_the_outstanding_part_of_an_advance_is_recovered() -> None:
    # 5,000 advance of which 2,000 was already recovered: 3,000 outstanding
    r = run([structure("25000.00")], advances=[calc.Advance(uuid.uuid4(), D("3000.00"))])
    assert r.advance_recovery == D("3000.00") and r.net_payable == D("22000.00")


def test_recovery_never_exceeds_what_remains_and_the_rest_is_carried() -> None:
    a1, a2 = uuid.uuid4(), uuid.uuid4()
    r = run(
        [structure("10000.00")],
        advances=[calc.Advance(a1, D("8000.00")), calc.Advance(a2, D("5000.00"))],
    )
    assert r.advance_recovery == D("10000.00") and r.net_payable == D("0.00")
    assert r.breakdown["advance_recoveries"] == [
        {"advance_id": str(a1), "amount": "8000.00"},
        {"advance_id": str(a2), "amount": "2000.00"},
    ]
    assert any("carried" in w for w in r.breakdown["warnings"])


def test_approved_paid_leave_does_not_reduce_salary() -> None:
    facts = {date(2026, 1, d): calc.DayFacts(leave="paid") for d in range(5, 10)}
    r = run([structure("31000.00")], facts=facts)
    assert (r.paid_leave_days, r.unpaid_deduction, r.net_payable) == (5, D("0.00"), D("31000.00"))


def test_approved_unpaid_leave_reduces_salary_proportionally() -> None:
    facts = {date(2026, 1, d): calc.DayFacts(leave="unpaid") for d in range(5, 8)}  # 3 days
    r = run([structure("31000.00")], facts=facts)
    assert (r.unpaid_leave_days, r.unpaid_deduction, r.net_payable) == (
        3,
        D("3000.00"),
        D("28000.00"),
    )


def test_unapproved_absence_is_unpaid_but_off_days_are_not() -> None:
    facts = {
        date(2026, 1, 5): calc.DayFacts(scheduled=True),  # scheduled, no attendance, no leave
        date(2026, 1, 6): calc.DayFacts(scheduled=True, attendance={"PRESENT"}),
        date(2026, 1, 7): calc.DayFacts(attendance={"ABSENT"}),  # explicit absence
        date(2026, 1, 8): calc.DayFacts(
            attendance={"ON_LEAVE"}
        ),  # marked on leave without an approved request
        date(2026, 1, 9): calc.DayFacts(scheduled=False),  # weekly off
    }
    r = run([structure("31000.00")], facts=facts)
    # Stage 7 (F10): the scheduled day with no record is UNRESOLVED, not absent; it is not deducted until HR decides
    assert (r.absence_days, r.unpaid_deduction) == (2, D("2000.00"))
    assert r.unresolved_days == 1 and r.breakdown["unresolved_dates"] == ["2026-01-05"]


def test_an_unpaid_half_day_deducts_half_a_daily_rate_and_pending_is_not_deducted() -> None:
    # owner policy (Phase 8 reconciliation): half-day absence = half of the daily salary (1,000 / 2)
    facts = {
        date(2026, 1, 5): calc.DayFacts(scheduled=True, attendance={"HALF_DAY"}),
        date(2026, 1, 6): calc.DayFacts(scheduled=True, attendance={"PENDING_REVIEW"}),
    }
    r = run([structure("31000.00")], facts=facts)
    assert (r.half_days, r.pending_days) == (1, 1)
    assert (r.unpaid_deduction, r.half_day_deduction, r.net_payable) == (
        D("500.00"),
        D("500.00"),
        D("30500.00"),
    )
    assert any("half day" in w and "500.00" in w for w in r.breakdown["warnings"])
    assert any("pending review" in w for w in r.breakdown["warnings"])
    assert r.breakdown["half_days"] == 1 and r.breakdown["half_day_deduction"] == "500.00"
    assert r.breakdown["unpaid_dates"] == [
        {
            "date": "2026-01-05",
            "kind": "half_day",
            "daily_rate": "1000.00",
            "fraction": "0.5",
            "deduction": "500.00",
        }
    ]


def test_paid_half_day_leave_is_never_deducted_and_unpaid_leave_with_half_work_is_half() -> None:
    paid = {date(2026, 1, 5): calc.DayFacts(leave="paid", attendance={"HALF_DAY"})}
    r = run([structure("31000.00")], facts=paid)
    assert (r.paid_leave_days, r.half_days, r.unpaid_deduction) == (1, 0, D("0.00"))
    unpaid = {date(2026, 1, 5): calc.DayFacts(leave="unpaid", attendance={"HALF_DAY"})}
    r = run([structure("31000.00")], facts=unpaid)
    assert (r.unpaid_leave_days, r.half_days, r.unpaid_deduction) == (0, 1, D("500.00"))


def test_half_days_combine_with_absences_and_use_the_chosen_divisor_with_one_rounding() -> None:
    facts = {
        date(2026, 1, 5): calc.DayFacts(scheduled=True, attendance={"HALF_DAY"}),
        date(2026, 1, 6): calc.DayFacts(scheduled=True, attendance={"HALF_DAY"}),
        date(2026, 1, 7): calc.DayFacts(scheduled=True, attendance={"ABSENT"}),
        date(2026, 1, 8): calc.DayFacts(leave="unpaid"),
    }
    r = run([structure("10000.00")], facts=facts)  # rate 10000 / 31 = 322.5806...
    # absence + unpaid leave: 2 x 322.5806 = 645.16 ; two half days: 322.5806 = 322.58
    assert (r.half_day_deduction, r.unpaid_deduction) == (D("322.58"), D("967.74"))
    fixed = run([structure("30000.00")], divisor="fixed_30", facts=facts)  # rate exactly 1000
    assert (fixed.half_day_deduction, fixed.unpaid_deduction) == (D("1000.00"), D("3000.00"))


def test_days_after_the_cutoff_are_not_judged() -> None:
    facts = {
        date(2026, 1, d): calc.DayFacts(scheduled=True, attendance={"ABSENT"}) for d in range(1, 32)
    }
    r = run([structure("31000.00")], facts=facts, cutoff=date(2026, 1, 10))
    assert r.absence_days == 10 and r.unpaid_deduction == D("10000.00")
    assert any("not judged" in w for w in r.breakdown["warnings"])


def test_joining_and_leaving_during_the_month_prorates() -> None:
    joined = run([structure("31000.00")], employed_from=date(2026, 1, 21))  # 11 days
    assert (joined.employed_days, joined.gross_earnings) == (11, D("11000.00"))
    left = run([structure("31000.00", end=date(2026, 1, 10))])  # 10 days
    assert (left.employed_days, left.gross_earnings) == (10, D("10000.00"))


def test_a_salary_change_during_the_month_uses_each_salary_for_its_days() -> None:
    r = run(
        [
            structure("31000.00", end=date(2026, 1, 15), sid=1),
            structure("62000.00", start=date(2026, 1, 16), sid=2),
        ]
    )
    assert r.gross_earnings == D("47000.00")  # 15 x 1000 + 16 x 2000
    assert r.monthly_salary == D("62000.00") and len(r.breakdown["segments"]) == 2
    # an unpaid day is charged at the salary of that day
    facts = {date(2026, 1, 20): calc.DayFacts(leave="unpaid")}
    assert run(
        [
            structure("31000.00", end=date(2026, 1, 15), sid=1),
            structure("62000.00", start=date(2026, 1, 16), sid=2),
        ],
        facts=facts,
    ).unpaid_deduction == D("2000.00")


def test_leap_february_and_the_fixed_30_divisor() -> None:
    feb = (date(2028, 2, 1), date(2028, 2, 29))
    assert run([structure("29000.00")], period=feb).period_days == 29
    unpaid = {date(2028, 2, 10): calc.DayFacts(leave="unpaid")}
    assert run([structure("29000.00")], period=feb, facts=unpaid).unpaid_deduction == D("1000.00")
    fixed = run([structure("30000.00")], period=feb, divisor="fixed_30", facts=unpaid)
    assert (fixed.gross_earnings, fixed.unpaid_deduction) == (D("30000.00"), D("1000.00"))
    partial = run(
        [structure("30000.00")], divisor="fixed_30", employed_from=date(2026, 1, 22)
    )  # 10 days
    assert partial.gross_earnings == D("10000.00")


def test_rounding_is_half_up_to_paise_and_reproducible() -> None:
    facts = {date(2026, 1, 5): calc.DayFacts(leave="unpaid")}
    first = run([structure("10000.00")], facts=facts)
    second = run([structure("10000.00")], facts=facts)
    assert first.unpaid_deduction == D("322.58")  # 10000 / 31 = 322.580...
    assert first == second


def test_no_salary_means_nothing_is_paid() -> None:
    r = run([structure("10000.00", start=date(2026, 2, 1))])
    assert (r.employed_days, r.gross_earnings, r.net_payable) == (0, D("0.00"), D("0.00"))

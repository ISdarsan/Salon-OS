"""The pure availability rules: no database, no clock, no guessing."""

from datetime import date, datetime, time, timedelta

import pytest

from app.services.availability import (
    Busy,
    LeaveSpan,
    OverrideRow,
    ScheduleRow,
    StaffFacts,
    end_from_duration,
    evaluate,
    load_timezone,
    overlaps,
    total_minutes,
)
from tests.phase4_helpers import TZ, local, monday

DAY = monday()  # a Monday
WEEK_ROW = ScheduleRow(
    weekday=1,
    start_time=time(10),
    end_time=time(18),
    effective_from=date(2031, 1, 1),
    effective_to=None,
    breaks=((time(13), time(14)),),
)


def ask(facts: StaffFacts, start: datetime, minutes: int | None = 60, tz=TZ):  # type: ignore[no-untyped-def]
    return evaluate(facts, start, end_from_duration(start, minutes), tz)


def test_overlap_rules() -> None:
    nine, ten, eleven = (local(DAY, h) for h in (9, 10, 11))
    assert overlaps(nine, ten, nine, ten)
    assert not overlaps(nine, ten, ten, eleven)  # back-to-back is fine
    assert overlaps(nine, eleven, ten, None)  # an unknown end counts as an instant
    assert not overlaps(nine, ten, ten, None)
    assert overlaps(nine, None, nine, None)
    assert not overlaps(nine, None, ten, None)


def test_total_minutes_never_defaults_an_unknown_duration() -> None:
    assert total_minutes([30, 45], [0, 5]) == 80
    assert total_minutes([30, None], [0, 0]) is None
    assert total_minutes([], []) is None


def test_no_timezone_means_unverified_not_available() -> None:
    result = ask(StaffFacts(schedules=[WEEK_ROW]), local(DAY, 11), tz=None)
    assert result.status == "unverified"
    assert "branch_timezone_missing" in result.reasons


def test_no_schedule_means_unverified_not_available_and_not_unavailable() -> None:
    result = ask(StaffFacts(), local(DAY, 11))
    assert result.status == "unverified"
    assert result.reasons == ["no_schedule_configured"]


def test_inside_hours_is_available() -> None:
    assert ask(StaffFacts(schedules=[WEEK_ROW]), local(DAY, 11)).status == "available"


@pytest.mark.parametrize(
    ("hour", "minute", "minutes", "reason"),
    [
        (9, 0, 60, "outside_working_hours"),  # before opening
        (17, 30, 60, "outside_working_hours"),  # runs past closing
        (13, 0, 30, "on_break"),
        (12, 30, 60, "on_break"),  # overlaps the break
    ],
)
def test_outside_hours_and_breaks_are_unavailable(
    hour: int, minute: int, minutes: int, reason: str
) -> None:
    result = ask(StaffFacts(schedules=[WEEK_ROW]), local(DAY, hour, minute), minutes)
    assert result.status == "unavailable"
    assert reason in result.reasons


def test_a_weekday_without_a_row_is_a_verified_day_off() -> None:
    tuesday = DAY + timedelta(days=1)
    result = ask(StaffFacts(schedules=[WEEK_ROW]), local(tuesday, 11))
    assert result.status == "unavailable" and "not_working_day" in result.reasons


def test_effective_dates_are_respected() -> None:
    future_only = ScheduleRow(1, time(10), time(18), date(2032, 1, 1), None)
    assert "not_working_day" in ask(StaffFacts(schedules=[future_only]), local(DAY, 11)).reasons
    ended = ScheduleRow(1, time(10), time(18), date(2031, 1, 1), date(2031, 3, 2))
    assert "not_working_day" in ask(StaffFacts(schedules=[ended]), local(DAY, 11)).reasons


def test_overrides_replace_the_weekly_pattern_for_one_date() -> None:
    off = OverrideRow(on_date=DAY.date(), kind="day_off")
    assert (
        "day_off_override"
        in ask(StaffFacts(schedules=[WEEK_ROW], overrides=[off]), local(DAY, 11)).reasons
    )
    custom = OverrideRow(
        on_date=DAY.date(), kind="custom_hours", start_time=time(6), end_time=time(8)
    )
    facts = StaffFacts(schedules=[WEEK_ROW], overrides=[custom])
    assert ask(facts, local(DAY, 6, 30)).status == "available"
    assert ask(facts, local(DAY, 11)).status == "unavailable"


def test_approved_leave_blocks_the_day() -> None:
    facts = StaffFacts(schedules=[WEEK_ROW], approved_leave=[LeaveSpan(DAY.date(), DAY.date())])
    result = ask(facts, local(DAY, 11))
    assert result.status == "unavailable" and "on_approved_leave" in result.reasons
    assert not result.overridable  # leave can never be overridden


def test_existing_appointments_conflict() -> None:
    busy = Busy(local(DAY, 11), local(DAY, 12))
    result = ask(StaffFacts(schedules=[WEEK_ROW], busy=[busy]), local(DAY, 11, 30))
    assert "appointment_conflict" in result.reasons
    assert ask(StaffFacts(schedules=[WEEK_ROW], busy=[busy]), local(DAY, 12)).status == "available"


def test_unknown_duration_is_flagged_for_manual_scheduling_and_never_defaulted() -> None:
    result = ask(StaffFacts(schedules=[WEEK_ROW]), local(DAY, 11), minutes=None)
    assert result.requires_manual_scheduling
    assert "duration_unknown" in result.reasons
    assert result.status == "available"  # the start is fine; the end cannot be judged


def test_schedule_reasons_are_overridable_but_conflicts_are_not() -> None:
    outside = ask(StaffFacts(schedules=[WEEK_ROW]), local(DAY, 9))
    assert outside.overridable
    busy = Busy(local(DAY, 9), local(DAY, 10))
    both = ask(StaffFacts(schedules=[WEEK_ROW], busy=[busy]), local(DAY, 9))
    assert not both.overridable


def test_load_timezone_rejects_junk() -> None:
    assert load_timezone("Asia/Kolkata") is not None
    assert load_timezone("Not/AZone") is None
    assert load_timezone(None) is None
    assert load_timezone("") is None

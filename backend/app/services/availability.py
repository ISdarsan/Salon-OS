"""Deterministic availability rules (pure functions, no database, no LLM).

Core principle: never invent missing facts. When the branch timezone or a staff member's schedule has not been
configured, the answer is "unverified" (with the reason), not "available" and not "unavailable". When the total
service duration is unknown, no end time is assumed: the result asks for manual scheduling instead.

Reason codes (stable strings the API and UI can translate):
  unavailable: appointment_conflict, on_approved_leave, day_off_override, not_working_day,
               outside_working_hours, on_break
  unverified:  branch_timezone_missing, no_schedule_configured
  note:        duration_unknown
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Status = Literal["available", "unavailable", "unverified"]

HARD_REASONS = {
    "appointment_conflict",
    "on_approved_leave",
    "day_off_override",
    "not_working_day",
    "outside_working_hours",
    "on_break",
}
# Reasons an authorized person may knowingly override. Conflicts and approved leave can never be overridden.
OVERRIDABLE_REASONS = {"not_working_day", "outside_working_hours", "on_break", "day_off_override"}
# Branch opening hours and closures (master prompt 3.1). A Manager or Admin may override them, with a reason.
HOURS_REASONS = {"branch_closure", "branch_closed_day", "outside_business_hours"}


def load_timezone(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def overlaps(
    a_start: datetime, a_end: datetime | None, b_start: datetime, b_end: datetime | None
) -> bool:
    """Do two bookings collide? An unknown end is treated as a single instant (it cannot be measured)."""
    if a_end is not None and b_end is not None:
        return a_start < b_end and b_start < a_end
    if a_end is None and b_end is None:
        return a_start == b_start
    if a_end is None and b_end is not None:
        return b_start <= a_start < b_end
    return a_end is not None and a_start <= b_start < a_end


@dataclass(frozen=True)
class ScheduleRow:
    weekday: int  # ISO: Monday=1 .. Sunday=7
    start_time: time
    end_time: time
    effective_from: date
    effective_to: date | None
    breaks: tuple[tuple[time, time], ...] = ()

    def applies_on(self, day: date) -> bool:
        return (
            self.weekday == day.isoweekday()
            and self.effective_from <= day
            and (self.effective_to is None or day <= self.effective_to)
        )


@dataclass(frozen=True)
class OverrideRow:
    on_date: date
    kind: Literal["day_off", "custom_hours"]
    start_time: time | None = None
    end_time: time | None = None


@dataclass(frozen=True)
class LeaveSpan:
    start_date: date
    end_date: date


@dataclass(frozen=True)
class Busy:
    starts_at: datetime
    ends_at: datetime | None


@dataclass(frozen=True)
class StaffFacts:
    """Everything known about one person at one branch."""

    schedules: Sequence[ScheduleRow] = ()
    overrides: Sequence[OverrideRow] = ()
    approved_leave: Sequence[LeaveSpan] = ()
    busy: Sequence[Busy] = ()


@dataclass
class Availability:
    status: Status
    reasons: list[str] = field(default_factory=list)
    requires_manual_scheduling: bool = False

    @property
    def overridable(self) -> bool:
        """True when every blocking reason is one an authorized person may override."""
        hard = [r for r in self.reasons if r in HARD_REASONS]
        return bool(hard) and all(r in OVERRIDABLE_REASONS for r in hard)


@dataclass(frozen=True)
class BusinessHoursFacts:
    """The branch's weekly opening hours (weekday 0 = Monday; None = closed that day) and active closures."""

    weekly: Mapping[int, tuple[time, time] | None]
    closures: Sequence[tuple[date, date, str]] = ()


def evaluate_hours(
    hours: BusinessHoursFacts | None,
    starts_at: datetime,
    ends_at: datetime | None,
    timezone: ZoneInfo | None,
) -> tuple[list[str], list[str]]:
    """(blocking reasons, unverified reasons) for [starts_at, ends_at) against the branch's opening hours.

    Nothing is assumed: missing hours or a missing time zone make the result unverified, never open."""
    if timezone is None:
        return [], []  # reported as branch_timezone_missing by the caller
    local_start = starts_at.astimezone(timezone)
    day = local_start.date()
    if hours is None:
        return [], ["business_hours_missing"]
    if any(first <= day <= last for first, last, _kind in hours.closures):
        return ["branch_closure"], []
    if day.weekday() not in hours.weekly:
        return [], ["business_hours_missing"]
    window = hours.weekly[day.weekday()]
    if window is None:
        return ["branch_closed_day"], []
    opens, closes = window
    local_end = ends_at.astimezone(timezone) if ends_at is not None else None
    if (
        local_start.time() < opens
        or local_start.time() >= closes
        or (local_end is not None and (local_end.date() != day or local_end.time() > closes))
    ):
        return ["outside_business_hours"], []
    return [], []


def total_minutes(durations: Sequence[int | None], buffers: Sequence[int]) -> int | None:
    """Sum of service durations plus buffers; None as soon as any duration is unknown (never defaulted)."""
    if not durations or any(d is None for d in durations):
        return None
    return sum(d for d in durations if d is not None) + sum(buffers)


def end_from_duration(starts_at: datetime, minutes: int | None) -> datetime | None:
    return None if minutes is None else starts_at + timedelta(minutes=minutes)


def _window_ok(
    windows: list[tuple[time, time]], local_start: datetime, local_end: datetime | None
) -> bool:
    start_t = local_start.time()
    for w_start, w_end in windows:
        if start_t < w_start or start_t >= w_end:
            continue
        if local_end is None:
            return True
        if local_end.date() == local_start.date() and local_end.time() <= w_end:
            return True
    return False


def evaluate(
    facts: StaffFacts,
    starts_at: datetime,
    ends_at: datetime | None,
    timezone: ZoneInfo | None,
) -> Availability:
    """Can this person take [starts_at, ends_at) at this branch?"""
    reasons: list[str] = []

    if any(overlaps(starts_at, ends_at, b.starts_at, b.ends_at) for b in facts.busy):
        reasons.append("appointment_conflict")

    leave_day = (starts_at.astimezone(timezone) if timezone else starts_at).date()
    if any(span.start_date <= leave_day <= span.end_date for span in facts.approved_leave):
        reasons.append("on_approved_leave")

    unverified: list[str] = []
    if timezone is None:
        unverified.append("branch_timezone_missing")
    elif not facts.schedules and not facts.overrides:
        unverified.append("no_schedule_configured")
    else:
        local_start = starts_at.astimezone(timezone)
        local_end = ends_at.astimezone(timezone) if ends_at else None
        day = local_start.date()
        override = next((o for o in facts.overrides if o.on_date == day), None)
        if override is not None and override.kind == "day_off":
            reasons.append("day_off_override")
        else:
            breaks: list[tuple[time, time]] = []
            windows: list[tuple[time, time]] = []
            if override is not None:
                if override.start_time is not None and override.end_time is not None:
                    windows = [(override.start_time, override.end_time)]
            else:
                rows = [r for r in facts.schedules if r.applies_on(day)]
                windows = [(r.start_time, r.end_time) for r in rows]
                breaks = [b for r in rows for b in r.breaks]
            if not windows:
                reasons.append("not_working_day")
            elif not _window_ok(windows, local_start, local_end):
                reasons.append("outside_working_hours")
            elif any(
                (b_start <= local_start.time() < b_end)
                or (
                    local_end is not None
                    and local_end.date() == day
                    and local_start.time() < b_end
                    and b_start < local_end.time()
                )
                for b_start, b_end in breaks
            ):
                reasons.append("on_break")

    status: Status = "unavailable" if reasons else ("unverified" if unverified else "available")
    notes = ["duration_unknown"] if ends_at is None else []
    return Availability(
        status=status,
        reasons=[*reasons, *unverified, *notes],
        requires_manual_scheduling=ends_at is None,
    )

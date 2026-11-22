"""Report periods: inclusive business dates, a comparison period of the same length, Monday weeks.

A business date is always read in the branch's own time zone (see scope.py); this module only validates and shapes
the date range. The maximum range protects the database from accidental full-history scans.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from app.core.errors import UnprocessableError
from app.schemas.reports import PeriodInfo

MAX_RANGE_DAYS = 731  # about 24 months


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    compare_start: date | None = None
    compare_end: date | None = None

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def previous(self) -> "Period":
        """The period of the same length immediately before this one."""
        length = timedelta(days=self.days)
        return Period(self.start - length, self.end - length)

    def info(self) -> PeriodInfo:
        return PeriodInfo(
            start=self.start,
            end=self.end,
            compare_start=self.compare_start,
            compare_end=self.compare_end,
        )


def build_period(start: date | None, end: date | None, compare: bool = False) -> Period:
    if start is None or end is None:
        raise UnprocessableError("Choose a start and an end date.")
    if end < start:
        raise UnprocessableError("The end date is before the start date.")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise UnprocessableError("The date range is too long (at most 24 months).")
    period = Period(start, end)
    if compare:
        prev = period.previous()
        return Period(start, end, prev.start, prev.end)
    return period


def monday_of(day: date) -> date:
    """The Monday of the week that contains `day` (weeks start on Monday)."""
    return day - timedelta(days=day.weekday())


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month(day: date) -> date:
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def month_starts(start: date, end: date) -> list[date]:
    out: list[date] = []
    cursor = month_start(start)
    while cursor <= end:
        out.append(cursor)
        cursor = next_month(cursor)
    return out

"""Shared helpers for the reports: money and percentage formatting, SQL plumbing, the CSV safety helper.

Money is Decimal in Python and numeric in SQL; it is rendered as a string with two decimals. Percentages and ratios are
computed from counts or sums with Decimal. Nothing in this package uses float arithmetic (a test scans for it).
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.schemas.reports import (
    Column,
    Completeness,
    Metric,
    ReportResult,
    Table,
)
from app.services.csv_safety import csv_safe
from app.services.reporting.catalogue import CATALOGUE, for_keys
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope

ZERO = Decimal("0.00")
HUNDRED = Decimal(100)


def dec(value: object) -> Decimal:
    return Decimal(0) if value is None else Decimal(str(value))


def money(value: object) -> str:
    return str(dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def count(value: object) -> str:
    return str(int(dec(value)))


def number(value: object, places: int = 2) -> str:
    return str(dec(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def ratio_percent(numerator: object, denominator: object) -> str | None:
    """numerator / denominator as a percentage with one decimal; None when the denominator is zero."""
    den = dec(denominator)
    if den == 0:
        return None
    return str((dec(numerator) * HUNDRED / den).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def ratio_per(numerator: object, denominator: object, places: int = 2) -> str | None:
    """numerator / denominator as a plain number; None when the denominator is zero."""
    den = dec(denominator)
    return None if den == 0 else number(dec(numerator) / den, places)


def ratio_money(numerator: object, denominator: object) -> str | None:
    """numerator / denominator as money; None when the denominator is zero."""
    den = dec(denominator)
    return None if den == 0 else money(dec(numerator) / den)


def change_percent(current: object, previous: object) -> str | None:
    """Relative change of current against previous in percent; None when there is nothing to compare."""
    prev = dec(previous)
    if prev == 0:
        return None
    return str(
        ((dec(current) - prev) * HUNDRED / prev).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    )


def local_date(column: str, tz: str) -> str:
    """SQL: the business date of a timestamp in the given branch time zone column."""
    return f"(({column}) AT TIME ZONE {tz})::date"


def run(session: Session, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    """Execute a read-only aggregation through the request session (forced RLS applies)."""
    return [tuple(row) for row in session.execute(text(sql), params).all()]


def utc_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """A UTC range that surely contains every instant whose local date, in ANY time zone, lies in [start, end].

    It is applied to the indexed timestamp column itself: such a plain comparison is evaluated BEFORE the row-level
    security policy (the policy calls a function per row), so only rows near the period pay for the policy. The exact
    local-date predicate still follows.
    """
    return (
        datetime.combine(start - timedelta(days=1), time.min, tzinfo=UTC),
        datetime.combine(end + timedelta(days=2), time.min, tzinfo=UTC),
    )


def params_for(scope: ReportScope, period: Period, *, previous: bool = False) -> dict[str, Any]:
    start, end = (
        (period.compare_start, period.compare_end) if previous else (period.start, period.end)
    )
    if start is None or end is None:
        raise ValueError("the period has no comparison range")
    t1, t2 = utc_bounds(start, end)
    return {"o": scope.organization_id, "b": scope.ids, "d1": start, "d2": end, "t1": t1, "t2": t2}


def col(key: str, label: str, kind: str = "text") -> Column:
    return Column(key=key, label=label, kind=kind)


def metric(
    key: str,
    value: str | None,
    kind: str = "money",
    *,
    basis: str | None = None,
    estimate: bool = False,
    note: str | None = None,
    change: str | None = None,
) -> Metric:
    return Metric(
        key=key,
        label=CATALOGUE[key].label,
        value=value,
        kind=kind,
        basis=basis,
        estimate=estimate,
        note=note,
        change=change,
    )


def warn(code: str, message: str) -> Completeness:
    return Completeness(code=code, severity="warning", message=message)


def info(code: str, message: str) -> Completeness:
    return Completeness(code=code, severity="info", message=message)


def table(
    key: str,
    title: str,
    columns: list[Column],
    rows: Sequence[Mapping[str, str | None]],
    *,
    note: str | None = None,
    chart: str | None = None,
    x: str | None = None,
    series: list[str] | None = None,
) -> Table:
    return Table(
        key=key,
        title=title,
        columns=columns,
        rows=[dict(r) for r in rows],
        note=note,
        chart=chart,
        x=x,
        series=series or [],
    )


def scope_notes(scope: ReportScope) -> list[Completeness]:
    notes: list[Completeness] = []
    for branch, reason in scope.excluded:
        notes.append(
            warn(
                "branch_excluded",
                f"{branch.name} is excluded: {reason}. Set the branch time zone to include it.",
            )
        )
    return notes


def envelope(
    *,
    report: str,
    title: str,
    basis: str,
    period: Period,
    scope: ReportScope,
    metrics: list[Metric],
    tables: list[Table],
    completeness: list[Completeness],
    keys: Sequence[str],
) -> ReportResult:
    """Assemble the standard envelope; definitions come from the catalogue for the keys the report shows."""
    shown = list(dict.fromkeys([*keys, *[m.key for m in metrics]]))
    return ReportResult(
        report=report,
        title=title,
        basis=basis,
        period=period.info(),
        branches=scope.refs(),
        excluded_branches=scope.excluded_refs(),
        metrics=metrics,
        tables=tables,
        completeness=[*scope_notes(scope), *completeness],
        definitions=for_keys(*shown),
    )


def month_label(day: date) -> str:
    return day.strftime("%Y-%m")


def uuids(values: Sequence[uuid.UUID]) -> list[str]:
    return [str(v) for v in values]


# ----------------------------------------------------------------------------------------- CSV safety
_NUMERIC_KINDS = ("money", "count", "percent", "number", "days")


def csv_cell(value: str | None, kind: str) -> object:
    """One report cell for a CSV file: numeric kinds are written as Decimal values, text goes through csv_safe."""
    if value is None:
        return ""
    if kind in _NUMERIC_KINDS:
        try:
            return Decimal(value)
        except Exception:
            return csv_safe(value)
    return csv_safe(value)

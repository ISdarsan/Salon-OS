"""Appointment reports (Stage 10.3).

Rules from the owner: only COMPLETED, CANCELLED and NO_SHOW are outcomes. A past appointment still PENDING, CONFIRMED
or IN_PROGRESS is a data-quality exception, never counted as an outcome. The actor of a cancellation is shown only
where the status history proves it; otherwise it is unknown. Weeks start on Monday. Dates are the branch's own local
dates; branches without a time zone are excluded and flagged.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.reports import Completeness, ReportResult, Table
from app.services.reporting.common import (
    col,
    count,
    envelope,
    info,
    metric,
    params_for,
    ratio_percent,
    run,
    table,
    utc_bounds,
    warn,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope, sub_scope

OUTCOMES = ("COMPLETED", "CANCELLED", "NO_SHOW")
OPEN = ("PENDING", "CONFIRMED", "IN_PROGRESS")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
BASIS = "Appointments by start time, in each branch's local business date"
_WINDOW = (
    "a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[])) "
    "AND (a.starts_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2"
)


def operations_scope(
    session: Session, ctx: AuthContext, org: uuid.UUID, branches: Sequence[uuid.UUID] | None
) -> ReportScope:
    return resolve_scope(session, ctx, org, Perm.REPORT_OPERATIONS, branches)


def summary(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = operations_scope(session, ctx, org, branches)
    names = scope.names()
    by_branch: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    by_source: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    open_past: dict[uuid.UUID, int] = defaultdict(int)
    resched_events = resched_appts = 0
    not_invoiced = 0
    invoiced_known = False
    if not scope.empty:
        p = params_for(scope, period)
        for branch_id, status, source, n in run(
            session,
            f"""
            SELECT a.branch_id, a.status, a.source, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE {_WINDOW} GROUP BY 1, 2, 3
            """,
            **p,
        ):
            by_branch[branch_id][status] += int(n)
            by_branch[branch_id]["total"] += int(n)
            by_source[source]["total"] += int(n)
            by_source[source][status] += int(n)
        for branch_id, n in run(
            session,
            f"""
            SELECT a.branch_id, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE {_WINDOW} AND a.status IN ('PENDING', 'CONFIRMED', 'IN_PROGRESS')
               AND (a.starts_at AT TIME ZONE br.timezone)::date < (now() AT TIME ZONE br.timezone)::date
             GROUP BY 1
            """,
            **p,
        ):
            open_past[branch_id] = int(n)
        row = run(
            session,
            """
            SELECT count(DISTINCT h.appointment_id), count(*)
              FROM salonos.appointment_status_history h JOIN salonos.branches br ON br.id = h.branch_id
             WHERE h.organization_id = :o AND h.branch_id = ANY(CAST(:b AS uuid[]))
               AND h.event_type = 'rescheduled'
               AND (h.created_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND h.created_at >= :t1 AND h.created_at < :t2
            """,
            **p,
        )[0]
        resched_appts, resched_events = int(row[0]), int(row[1])
        inv_scope = sub_scope(session, ctx, org, Perm.INVOICE_READ, scope, need_timezone=True)
        if not inv_scope.empty:
            invoiced_known = True
            not_invoiced = int(
                run(
                    session,
                    f"""
                    SELECT count(*) FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
                     WHERE {_WINDOW.replace(":b", ":ib")} AND a.status = 'COMPLETED'
                       AND NOT EXISTS (SELECT 1 FROM salonos.invoices i
                                        WHERE i.organization_id = a.organization_id AND i.appointment_id = a.id
                                          AND i.status = 'issued')
                    """,
                    o=org,
                    ib=inv_scope.ids,
                    d1=period.start,
                    d2=period.end,
                    t1=utc_bounds(period.start, period.end)[0],
                    t2=utc_bounds(period.start, period.end)[1],
                )[0][0]
            )

    def total(key: str) -> int:
        return sum(v[key] for v in by_branch.values())

    completed, cancelled, no_show = total("COMPLETED"), total("CANCELLED"), total("NO_SHOW")
    closed = completed + cancelled + no_show
    open_past_total = sum(open_past.values())
    metrics = [
        metric("appointments_total", count(total("total")), "count"),
        metric("appointments_completed", count(completed), "count"),
        metric("appointments_cancelled", count(cancelled), "count"),
        metric("appointments_no_show", count(no_show), "count"),
        metric(
            "appointments_rescheduled",
            count(resched_appts),
            "count",
            note=f"{resched_events} reschedule event(s) in total.",
        ),
        metric(
            "completion_rate",
            ratio_percent(completed, closed),
            "percent",
            basis=f"{closed} appointments with an outcome",
        ),
        metric("cancellation_rate", ratio_percent(cancelled, closed), "percent"),
        metric("no_show_rate", ratio_percent(no_show, closed), "percent"),
        metric(
            "appointments_open_past",
            count(open_past_total),
            "count",
            note="Excluded from the rates.",
        ),
    ]
    if invoiced_known:
        metrics.append(metric("completed_not_invoiced", count(not_invoiced), "count"))
    rows = []
    for branch in scope.branches:
        d = by_branch.get(branch.id, defaultdict(int))
        c = d["COMPLETED"] + d["CANCELLED"] + d["NO_SHOW"]
        rows.append(
            {
                "branch": names[branch.id],
                "total": count(d["total"]),
                "completed": count(d["COMPLETED"]),
                "cancelled": count(d["CANCELLED"]),
                "no_show": count(d["NO_SHOW"]),
                "open_past": count(open_past.get(branch.id, 0)),
                "completion_rate": ratio_percent(d["COMPLETED"], c),
                "cancellation_rate": ratio_percent(d["CANCELLED"], c),
                "no_show_rate": ratio_percent(d["NO_SHOW"], c),
            }
        )
    source_label = {"internal": "Internal", "customer": "Customer", "walk_in": "Walk-in"}
    tables = [
        table(
            "by_branch",
            "By branch",
            [
                col("branch", "Branch"),
                col("total", "Total", "count"),
                col("completed", "Completed", "count"),
                col("cancelled", "Cancelled", "count"),
                col("no_show", "No-show", "count"),
                col("open_past", "Unresolved past", "count"),
                col("completion_rate", "Completion %", "percent"),
                col("cancellation_rate", "Cancellation %", "percent"),
                col("no_show_rate", "No-show %", "percent"),
            ],
            rows,
            chart="stacked",
            x="branch",
            series=["completed", "cancelled", "no_show"],
        ),
        table(
            "sources",
            "Appointment sources",
            [
                col("source", "Source"),
                col("total", "Appointments", "count"),
                col("completed", "Completed", "count"),
                col("cancelled", "Cancelled", "count"),
                col("no_show", "No-show", "count"),
            ],
            [
                {
                    "source": source_label.get(s, s),
                    "total": count(v["total"]),
                    "completed": count(v["COMPLETED"]),
                    "cancelled": count(v["CANCELLED"]),
                    "no_show": count(v["NO_SHOW"]),
                }
                for s, v in sorted(by_source.items())
            ],
            chart="bar",
            x="source",
            series=["total"],
        ),
    ]
    if not scope.empty:
        tables.append(_cancel_attribution(session, scope, period))
    completeness: list[Completeness] = []
    if open_past_total:
        completeness.append(
            warn(
                "open_past",
                f"{open_past_total} past appointment(s) are still pending, confirmed or in progress. They are "
                "data-quality exceptions and are not counted as completed, cancelled or no-show.",
            )
        )
    if not invoiced_known:
        completeness.append(
            info(
                "not_invoiced_hidden",
                "'Completed, not invoiced' needs invoice access and is not shown.",
            )
        )
    return envelope(
        report="appointments.summary",
        title="Appointments",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=completeness,
        keys=["appointment_sources", "cancel_attribution"],
    )


def _cancel_attribution(session: Session, scope: ReportScope, period: Period) -> Table:
    counts: dict[str, int] = defaultdict(int)
    for actor, n in run(
        session,
        f"""
        SELECT CASE
                 WHEN h.changed_by IS NULL THEN 'unknown'
                 WHEN c.id IS NOT NULL AND c.user_profile_id = h.changed_by THEN 'customer'
                 WHEN c.id IS NOT NULL THEN 'salon'
                 ELSE 'unknown' END,
               count(*)
          FROM salonos.appointments a
          JOIN salonos.branches br ON br.id = a.branch_id
          LEFT JOIN LATERAL (
               SELECT x.changed_by FROM salonos.appointment_status_history x
                WHERE x.organization_id = a.organization_id AND x.appointment_id = a.id AND x.to_status = 'CANCELLED'
                ORDER BY x.created_at DESC LIMIT 1) h ON true
          LEFT JOIN salonos.customers c ON c.organization_id = a.organization_id AND c.id = a.customer_id
         WHERE {_WINDOW} AND a.status = 'CANCELLED'
         GROUP BY 1
        """,
        **params_for(scope, period),
    ):
        counts[actor] += int(n)
    labels = {
        "customer": "Cancelled by the customer",
        "salon": "Cancelled by the salon",
        "unknown": "Unknown",
    }
    return table(
        "cancel_attribution",
        "Who cancelled (only where the history proves it)",
        [col("actor", "Cancelled by"), col("count", "Appointments", "count")],
        [
            {"actor": labels[k], "count": count(counts.get(k, 0))}
            for k in ("customer", "salon", "unknown")
        ],
        note="Unknown means the status history does not prove who cancelled.",
    )


def peak_times(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = operations_scope(session, ctx, org, branches)
    weekday = [0] * 7
    hour = [0] * 24
    heat: dict[tuple[int, int], int] = defaultdict(int)
    if not scope.empty:
        for dow, hr, n in run(
            session,
            f"""
            SELECT extract(isodow FROM (a.starts_at AT TIME ZONE br.timezone))::int,
                   extract(hour FROM (a.starts_at AT TIME ZONE br.timezone))::int, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE {_WINDOW} AND a.status <> 'CANCELLED'
             GROUP BY 1, 2
            """,
            **params_for(scope, period),
        ):
            weekday[dow - 1] += int(n)
            hour[hr] += int(n)
            heat[(dow - 1, hr)] += int(n)
    busiest = max(range(7), key=lambda i: weekday[i]) if any(weekday) else None
    peak_hour = max(range(24), key=lambda i: hour[i]) if any(hour) else None
    return envelope(
        report="appointments.peak_times",
        title="Peak booking periods",
        basis=BASIS + "; cancelled appointments excluded",
        period=period,
        scope=scope,
        metrics=[
            metric(
                "peak_times",
                count(sum(weekday)),
                "count",
                note=(
                    f"Busiest weekday: {WEEKDAYS[busiest]}; busiest hour: {peak_hour:02d}:00."
                    if busiest is not None and peak_hour is not None
                    else "No appointments in the period."
                ),
            )
        ],
        tables=[
            table(
                "by_weekday",
                "By weekday (Monday first)",
                [col("weekday", "Weekday"), col("count", "Appointments", "count")],
                [{"weekday": WEEKDAYS[i], "count": count(weekday[i])} for i in range(7)],
                chart="bar",
                x="weekday",
                series=["count"],
            ),
            table(
                "by_hour",
                "By hour of the day",
                [col("hour", "Hour"), col("count", "Appointments", "count")],
                [{"hour": f"{h:02d}:00", "count": count(hour[h])} for h in range(24)],
                chart="bar",
                x="hour",
                series=["count"],
            ),
            table(
                "weekday_hour",
                "Weekday and hour",
                [
                    col("weekday", "Weekday"),
                    col("hour", "Hour"),
                    col("count", "Appointments", "count"),
                ],
                [
                    {"weekday": WEEKDAYS[d], "hour": f"{h:02d}:00", "count": count(n)}
                    for (d, h), n in sorted(heat.items())
                ],
            ),
        ],
        completeness=[info("counts_only", "These are booking counts, not staff utilisation.")],
        keys=["peak_times"],
    )


def exceptions(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = operations_scope(session, ctx, org, branches)
    rows: list[dict[str, str | None]] = []
    names = scope.names()
    total = 0
    if not scope.empty:
        for branch_id, status, n, oldest in run(
            session,
            f"""
            SELECT a.branch_id, a.status, count(*), min((a.starts_at AT TIME ZONE br.timezone)::date)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE {_WINDOW} AND a.status IN ('PENDING', 'CONFIRMED', 'IN_PROGRESS')
               AND (a.starts_at AT TIME ZONE br.timezone)::date < (now() AT TIME ZONE br.timezone)::date
             GROUP BY 1, 2 ORDER BY 1, 2
            """,
            **params_for(scope, period),
        ):
            total += int(n)
            rows.append(
                {
                    "branch": names[branch_id],
                    "status": status,
                    "count": count(n),
                    "oldest": oldest.isoformat(),
                }
            )
    return envelope(
        report="appointments.exceptions",
        title="Unresolved past appointments (data-quality exceptions)",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[metric("appointments_open_past", count(total), "count")],
        tables=[
            table(
                "open_past",
                "Past appointments without an outcome",
                [
                    col("branch", "Branch"),
                    col("status", "Status"),
                    col("count", "Appointments", "count"),
                    col("oldest", "Oldest start date", "date"),
                ],
                rows,
            )
        ],
        completeness=[
            info(
                "excluded_from_rates",
                "These appointments are excluded from the completion, cancellation and no-show rates.",
            )
        ],
        keys=[],
    )


def outcome_counts(session: Session, scope: ReportScope, period: Period) -> dict[str, int]:
    """Completed, cancelled and no-show appointments (the only outcomes) in the period."""
    out = {s: 0 for s in OUTCOMES}
    if scope.empty:
        return out
    for status, n in run(
        session,
        f"""
        SELECT a.status, count(*)
          FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
         WHERE {_WINDOW} AND a.status IN ('COMPLETED', 'CANCELLED', 'NO_SHOW') GROUP BY a.status
        """,
        **params_for(scope, period),
    ):
        out[status] = int(n)
    return out

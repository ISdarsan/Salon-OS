"""Customer experience (Stage 10.5): ratings, review distribution, complaint volume, resolution time, trends.

Management population for ratings: all non-withdrawn, non-REJECTED reviews (moderation affects what is shown, not what
is analysed). No review or complaint text and no customer identifier appears in any figure: counts and ratings only.
A complaint is an allegation, not a finding; no service-level target exists, so no breach figure is shown.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.reports import Completeness, ReportResult
from app.services.reporting.common import (
    ZERO,
    col,
    count,
    dec,
    envelope,
    info,
    metric,
    number,
    params_for,
    ratio_percent,
    run,
    table,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope, sub_scope

BASIS = "Reviews and complaints by their own date, in each branch's local business date"
REVIEW_POPULATION = "Ratings use non-withdrawn, non-rejected reviews (management view). Staff see only their own published reviews."
_REVIEW = (
    "r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[])) AND r.withdrawn_at IS NULL "
    "AND r.status <> 'REJECTED' AND (r.created_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND r.created_at >= :t1 AND r.created_at < :t2"
)
_COMPLAINT = (
    "c.organization_id = :o AND c.branch_id = ANY(CAST(:b AS uuid[])) "
    "AND (c.submitted_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND c.submitted_at >= :t1 AND c.submitted_at < :t2"
)
_CLOSED_STATES = "('RESOLVED', 'REJECTED', 'CLOSED')"


def experience_scope(
    session: Session, ctx: AuthContext, org: uuid.UUID, branches: Sequence[uuid.UUID] | None
) -> ReportScope:
    return resolve_scope(session, ctx, org, (Perm.REVIEW_READ, Perm.COMPLAINT_READ), branches)


def _reviews(
    session: Session, scope: ReportScope, period: Period
) -> dict[uuid.UUID, dict[int, int]]:
    out: dict[uuid.UUID, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    if scope.empty:
        return out
    for branch_id, rating, n in run(
        session,
        f"""
        SELECT r.branch_id, r.rating, count(*)
          FROM salonos.reviews r JOIN salonos.branches br ON br.id = r.branch_id
         WHERE {_REVIEW} GROUP BY 1, 2
        """,
        **params_for(scope, period),
    ):
        out[branch_id][int(rating)] += int(n)
    return out


def _mean(dist: dict[int, int]) -> tuple[int, str | None]:
    n = sum(dist.values())
    return n, (number(Decimal(sum(k * v for k, v in dist.items())) / n, 2) if n else None)


def _completed(
    session: Session, ctx: AuthContext, org: uuid.UUID, scope: ReportScope, period: Period
) -> dict[uuid.UUID, int] | None:
    """Completed appointments per branch, or None when the caller may not read appointments."""
    appt_scope = sub_scope(session, ctx, org, Perm.APPOINTMENT_READ, scope, need_timezone=True)
    if appt_scope.empty or len(appt_scope.branches) < len(scope.branches):
        return None
    return {
        r[0]: int(r[1])
        for r in run(
            session,
            """
            SELECT a.branch_id, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[])) AND a.status = 'COMPLETED'
               AND (a.starts_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
             GROUP BY a.branch_id
            """,
            **params_for(scope, period),
        )
    }


def summary(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = experience_scope(session, ctx, org, branches)
    names = scope.names()
    by_branch = _reviews(session, scope, period)
    total_dist: dict[int, int] = defaultdict(int)
    for dist in by_branch.values():
        for k, v in dist.items():
            total_dist[k] += v
    n_reviews, mean = _mean(total_dist)
    completed = _completed(session, ctx, org, scope, period)
    complaints = [0, 0, 0]  # submitted, reopened, still open
    if not scope.empty:
        r = run(
            session,
            f"""
            SELECT count(*), count(*) FILTER (WHERE c.reopen_count > 0),
                   count(*) FILTER (WHERE c.status NOT IN {_CLOSED_STATES})
              FROM salonos.complaints c JOIN salonos.branches br ON br.id = c.branch_id
             WHERE {_COMPLAINT}
            """,
            **params_for(scope, period),
        )[0]
        complaints = [int(r[0]), int(r[1]), int(r[2])]
    rows = []
    for branch in scope.branches:
        n, m = _mean(by_branch.get(branch.id, {}))
        rows.append(
            {
                "branch": names[branch.id],
                "reviews": count(n),
                "avg_rating": m,
                "review_rate": ratio_percent(n, completed.get(branch.id, 0))
                if completed is not None
                else None,
            }
        )
    completeness: list[Completeness] = [info("population", REVIEW_POPULATION)]
    if completed is None:
        completeness.append(
            info("rate_hidden", "The review rate needs appointment access and is not shown.")
        )
    metrics = [
        metric("avg_rating", mean, "number", basis=f"{n_reviews} review(s)"),
        metric("complaint_volume", count(complaints[0]), "count"),
        metric(
            "complaint_reopen_rate",
            ratio_percent(complaints[1], complaints[0]),
            "percent",
            basis=f"{complaints[1]} reopened",
        ),
    ]
    return envelope(
        report="experience.summary",
        title="Customer experience",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=metrics,
        tables=[
            table(
                "distribution",
                "Review distribution",
                [col("rating", "Rating"), col("reviews", "Reviews", "count")],
                [{"rating": str(r), "reviews": count(total_dist.get(r, 0))} for r in range(1, 6)],
                chart="bar",
                x="rating",
                series=["reviews"],
            ),
            table(
                "by_branch",
                "By branch",
                [
                    col("branch", "Branch"),
                    col("reviews", "Reviews", "count"),
                    col("avg_rating", "Average rating", "number"),
                    col("review_rate", "Review rate %", "percent"),
                ],
                rows,
                chart="bar",
                x="branch",
                series=["avg_rating"],
            ),
        ],
        completeness=completeness,
        keys=["review_distribution", "review_response_rate"],
    )


def complaints(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = experience_scope(session, ctx, org, branches)
    by_category: dict[str, int] = defaultdict(int)
    by_priority: dict[str, int] = defaultdict(int)
    by_channel: dict[str, int] = defaultdict(int)
    by_branch: dict[uuid.UUID, int] = defaultdict(int)
    resolution = (None, None, 0)
    oldest_open_days = None
    open_n = reopened = total = 0
    if not scope.empty:
        p = params_for(scope, period)
        for branch_id, category, priority, channel, n in run(
            session,
            f"""
            SELECT c.branch_id, coalesce(cat.name, 'Uncategorised'), c.priority, c.submitted_via, count(*)
              FROM salonos.complaints c
              JOIN salonos.branches br ON br.id = c.branch_id
              LEFT JOIN salonos.complaint_categories cat ON cat.organization_id = c.organization_id
                                                         AND cat.id = c.category_id
             WHERE {_COMPLAINT} GROUP BY 1, 2, 3, 4
            """,
            **p,
        ):
            by_branch[branch_id] += int(n)
            by_category[category] += int(n)
            by_priority[priority] += int(n)
            by_channel[channel] += int(n)
            total += int(n)
        r = run(
            session,
            f"""
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM c.resolved_at - c.submitted_at) / 3600),
                   percentile_cont(0.9) WITHIN GROUP (ORDER BY extract(epoch FROM c.resolved_at - c.submitted_at) / 3600),
                   count(*)
              FROM salonos.complaints c JOIN salonos.branches br ON br.id = c.branch_id
             WHERE {_COMPLAINT} AND c.resolved_at IS NOT NULL
            """,
            **p,
        )[0]
        resolution = (r[0], r[1], int(r[2]))
        r2 = run(
            session,
            f"""
            SELECT count(*) FILTER (WHERE c.status NOT IN {_CLOSED_STATES}),
                   count(*) FILTER (WHERE c.reopen_count > 0),
                   max(CAST(now() AT TIME ZONE br.timezone AS date) - (c.submitted_at AT TIME ZONE br.timezone)::date)
                       FILTER (WHERE c.status NOT IN {_CLOSED_STATES})
              FROM salonos.complaints c JOIN salonos.branches br ON br.id = c.branch_id
             WHERE {_COMPLAINT}
            """,
            **p,
        )[0]
        open_n, reopened, oldest_open_days = int(r2[0]), int(r2[1]), r2[2]
    names = scope.names()
    metrics = [
        metric("complaint_volume", count(total), "count"),
        metric(
            "complaint_resolution",
            number(resolution[0], 1) if resolution[0] is not None else None,
            "number",
            basis=f"median hours, {resolution[2]} resolved",
            note=f"90th percentile: {number(resolution[1], 1)} hours."
            if resolution[1] is not None
            else None,
        ),
        metric(
            "complaint_reopen_rate",
            ratio_percent(reopened, total),
            "percent",
            basis=f"{reopened} reopened",
        ),
    ]
    tables = [
        table(
            "by_category",
            "By category",
            [col("category", "Category"), col("count", "Complaints", "count")],
            [
                {"category": k, "count": count(v)}
                for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])
            ],
            chart="bar",
            x="category",
            series=["count"],
        ),
        table(
            "by_priority",
            "By priority",
            [col("priority", "Priority"), col("count", "Complaints", "count")],
            [{"priority": k, "count": count(v)} for k, v in sorted(by_priority.items())],
        ),
        table(
            "by_channel",
            "By channel",
            [col("channel", "Submitted via"), col("count", "Complaints", "count")],
            [{"channel": k, "count": count(v)} for k, v in sorted(by_channel.items())],
        ),
        table(
            "by_branch",
            "By branch",
            [col("branch", "Branch"), col("count", "Complaints", "count")],
            [
                {"branch": names[b.id], "count": count(by_branch.get(b.id, 0))}
                for b in scope.branches
            ],
        ),
    ]
    return envelope(
        report="experience.complaints",
        title="Complaints",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=[
            info("no_text", "Complaint text never appears in a report; these are counts only."),
            info("no_sla", "No service-level target exists, so no breach figure is shown."),
            info(
                "open_now",
                f"{open_n} of these complaints are still open"
                + (
                    f" (the oldest for {oldest_open_days} days)."
                    if oldest_open_days is not None
                    else "."
                ),
            ),
        ],
        keys=["complaint_reopen_rate"],
    )


def trends(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = experience_scope(session, ctx, org, branches)
    names = scope.names()
    rating: dict[tuple[str, uuid.UUID], tuple[int, Decimal]] = {}
    complaints_n: dict[tuple[str, uuid.UUID], int] = {}
    completed: dict[tuple[str, uuid.UUID], int] = {}
    appt_scope = sub_scope(session, ctx, org, Perm.APPOINTMENT_READ, scope, need_timezone=True)
    if not scope.empty:
        p = params_for(scope, period)
        for branch_id, month, n, total in run(
            session,
            f"""
            SELECT r.branch_id, to_char(date_trunc('month', (r.created_at AT TIME ZONE br.timezone)), 'YYYY-MM'),
                   count(*), coalesce(sum(r.rating), 0)
              FROM salonos.reviews r JOIN salonos.branches br ON br.id = r.branch_id
             WHERE {_REVIEW} GROUP BY 1, 2
            """,
            **p,
        ):
            rating[(month, branch_id)] = (int(n), dec(total))
        for branch_id, month, n in run(
            session,
            f"""
            SELECT c.branch_id, to_char(date_trunc('month', (c.submitted_at AT TIME ZONE br.timezone)), 'YYYY-MM'),
                   count(*)
              FROM salonos.complaints c JOIN salonos.branches br ON br.id = c.branch_id
             WHERE {_COMPLAINT} GROUP BY 1, 2
            """,
            **p,
        ):
            complaints_n[(month, branch_id)] = int(n)
    if not appt_scope.empty:
        for branch_id, month, n in run(
            session,
            """
            SELECT a.branch_id, to_char(date_trunc('month', (a.starts_at AT TIME ZONE br.timezone)), 'YYYY-MM'),
                   count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[])) AND a.status = 'COMPLETED'
               AND (a.starts_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
             GROUP BY 1, 2
            """,
            **params_for(appt_scope, period),
        ):
            completed[(month, branch_id)] = int(n)
    keys = sorted(set(rating) | set(complaints_n), key=lambda k: (k[0], names.get(k[1], "")))
    rows = []
    for month, branch_id in keys:
        n, total = rating.get((month, branch_id), (0, ZERO))
        c = complaints_n.get((month, branch_id), 0)
        done = completed.get((month, branch_id))
        rows.append(
            {
                "month": month,
                "branch": names.get(branch_id, ""),
                "reviews": count(n),
                "avg_rating": number(total / n, 2) if n else None,
                "complaints": count(c),
                "complaints_per_100": number(Decimal(c) * 100 / done, 1) if done else None,
            }
        )
    return envelope(
        report="experience.trends",
        title="Satisfaction trends by branch",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[],
        tables=[
            table(
                "monthly",
                "Monthly rating and complaints per branch",
                [
                    col("month", "Month"),
                    col("branch", "Branch"),
                    col("reviews", "Reviews", "count"),
                    col("avg_rating", "Average rating", "number"),
                    col("complaints", "Complaints", "count"),
                    col(
                        "complaints_per_100", "Complaints per 100 completed appointments", "number"
                    ),
                ],
                rows,
                chart="line",
                x="month",
                series=["avg_rating"],
            )
        ],
        completeness=[
            info("population", REVIEW_POPULATION),
            info(
                "small_numbers",
                "Small branches give noisy months; the counts are shown beside every average.",
            ),
        ],
        keys=["satisfaction_trend"],
    )

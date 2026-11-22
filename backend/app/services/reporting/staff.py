"""Staff performance (Stage 10.5): management view and the personal "My performance" report.

Owner rules kept here:
  * revenue is attributed ONLY through invoice_lines.staff_id, billed ex-GST; lines without a staff member stay in an
    "Unassigned" row and are never distributed;
  * no ranking, leaderboard or composite score; rows are listed alphabetically;
  * no salary or payroll line appears anywhere in this module;
  * customer ratings: management population = non-withdrawn, non-rejected reviews; an average is shown only from five
    reviews (the count and the distribution are always shown); no review text is ever returned;
  * attendance rate only where a schedule exists, otherwise counts only;
  * the personal report never shows revenue, customers, other staff or salary (own_service_counts() returns counts only).
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import NotFoundError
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
    money,
    number,
    params_for,
    ratio_money,
    ratio_percent,
    run,
    table,
    warn,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope, sub_scope

MIN_REVIEWS_FOR_AVERAGE = 5
PRESENT_STATUSES = ("PRESENT", "LATE", "HALF_DAY")
BASIS = (
    "Staff attributed through invoice lines and appointments, in each branch's local business date"
)
Unassigned = None


def staff_scope(
    session: Session, ctx: AuthContext, org: uuid.UUID, branches: Sequence[uuid.UUID] | None
) -> ReportScope:
    return resolve_scope(session, ctx, org, Perm.REPORT_STAFF, branches)


def _rating(n: int, total: Decimal) -> str | None:
    """The mean rating, shown only from five reviews."""
    if n < MIN_REVIEWS_FOR_AVERAGE:
        return None
    return number(total / n, 2)


def _staff_names(session: Session, org: uuid.UUID) -> dict[uuid.UUID, str]:
    return {
        r[0]: (r[2] or r[1])
        for r in run(
            session,
            "SELECT id, full_name, display_name FROM salonos.staff_members WHERE organization_id = :o",
            o=org,
        )
    }


def _assigned_staff(session: Session, scope: ReportScope) -> set[uuid.UUID]:
    if scope.empty:
        return set()
    return {
        r[0]
        for r in run(
            session,
            """
            SELECT DISTINCT staff_id FROM salonos.staff_branch_assignments
             WHERE organization_id = :o AND branch_id = ANY(CAST(:b AS uuid[])) AND status = 'active'
            """,
            o=scope.organization_id,
            b=scope.ids,
        )
    }


def _scheduled_days(session: Session, scope: ReportScope, period: Period) -> dict[uuid.UUID, int]:
    if scope.empty:
        return {}
    return {
        r[0]: int(r[1])
        for r in run(
            session,
            """
            SELECT s.staff_id, count(DISTINCT g.day::date)
              FROM salonos.staff_schedules s
              JOIN salonos.branches br ON br.id = s.branch_id
              JOIN LATERAL generate_series(
                       GREATEST(CAST(:d1 AS date), s.effective_from),
                       LEAST(CAST(:d2 AS date), coalesce(s.effective_to, CAST(:d2 AS date)),
                             (now() AT TIME ZONE br.timezone)::date),
                       interval '1 day') AS g(day) ON extract(isodow FROM g.day)::int = s.weekday
              LEFT JOIN salonos.staff_schedule_overrides o
                     ON o.organization_id = s.organization_id AND o.staff_id = s.staff_id
                    AND o.branch_id = s.branch_id AND o.on_date = g.day::date
                    AND o.kind = 'day_off' AND o.status = 'active'
             WHERE s.organization_id = :o AND s.branch_id = ANY(CAST(:b AS uuid[])) AND s.status = 'active'
               AND o.id IS NULL
             GROUP BY s.staff_id
            """,
            **params_for(scope, period),
        )
    }


def performance(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = staff_scope(session, ctx, org, branches)
    rev_scope = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, scope, need_timezone=True)
    att_scope = sub_scope(session, ctx, org, Perm.ATTENDANCE_READ, scope, need_timezone=True)
    rev_review = sub_scope(session, ctx, org, Perm.REVIEW_READ, scope, need_timezone=True)
    cmp_scope = sub_scope(session, ctx, org, Perm.COMPLAINT_READ, scope, need_timezone=True)
    completeness: list[Completeness] = []

    appts: dict[uuid.UUID, int] = defaultdict(int)
    services: dict[uuid.UUID, int] = defaultdict(int)
    svc_rev: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    prod_rev: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    unassigned = ZERO
    att: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    hours: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    leave: dict[uuid.UUID, int] = defaultdict(int)
    reviews: dict[uuid.UUID, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    complaints: dict[uuid.UUID, int] = defaultdict(int)

    if not scope.empty:
        for staff_id, n in run(
            session,
            """
            SELECT a.staff_id, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[])) AND a.status = 'COMPLETED'
               AND a.staff_id IS NOT NULL
               AND (a.starts_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
             GROUP BY a.staff_id
            """,
            **params_for(scope, period),
        ):
            appts[staff_id] = int(n)
    if not rev_scope.empty:
        for staff_id, line_type, n, taxable in run(
            session,
            """
            SELECT l.staff_id, l.line_type, count(*), coalesce(sum(l.taxable_amount), 0)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
               AND l.line_type IN ('service', 'product')
               AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
             GROUP BY l.staff_id, l.line_type
            """,
            **params_for(rev_scope, period),
        ):
            if staff_id is None:
                unassigned += dec(taxable)
            elif line_type == "service":
                services[staff_id] += int(n)
                svc_rev[staff_id] += dec(taxable)
            else:
                prod_rev[staff_id] += dec(taxable)
    else:
        completeness.append(
            info(
                "revenue_hidden",
                "Revenue and service counts need financial report access and are not shown.",
            )
        )
    sched: dict[uuid.UUID, int] = {}
    if not att_scope.empty:
        for staff_id, status, n, hrs in run(
            session,
            """
            SELECT r.staff_id, r.status, count(*),
                   coalesce(sum(extract(epoch FROM (r.punched_out_at - r.punched_in_at)) / 3600), 0)
              FROM salonos.attendance_records r
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.attendance_date BETWEEN :d1 AND :d2
             GROUP BY r.staff_id, r.status
            """,
            **params_for(att_scope, period),
        ):
            att[staff_id][status] += int(n)
            hours[staff_id] += dec(hrs)
        sched = _scheduled_days(session, att_scope, period)
    else:
        completeness.append(
            info("attendance_hidden", "Attendance needs attendance access and is not shown.")
        )
    for staff_id, days in run(
        session,
        """
        SELECT lr.staff_id,
               coalesce(sum(LEAST(lr.end_date, CAST(:d2 AS date)) - GREATEST(lr.start_date, CAST(:d1 AS date)) + 1), 0)
          FROM salonos.leave_requests lr
         WHERE lr.organization_id = :o AND lr.status = 'APPROVED'
           AND lr.start_date <= :d2 AND lr.end_date >= :d1
         GROUP BY lr.staff_id
        """,
        o=org,
        d1=period.start,
        d2=period.end,
    ):
        leave[staff_id] = int(days)
    if not rev_review.empty:
        for staff_id, rating, n in run(
            session,
            """
            SELECT r.staff_id, r.rating, count(*)
              FROM salonos.reviews r JOIN salonos.branches br ON br.id = r.branch_id
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.staff_id IS NOT NULL AND r.withdrawn_at IS NULL AND r.status <> 'REJECTED'
               AND (r.created_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND r.created_at >= :t1 AND r.created_at < :t2
             GROUP BY r.staff_id, r.rating
            """,
            **params_for(rev_review, period),
        ):
            reviews[staff_id][int(rating)] += int(n)
    if not cmp_scope.empty:
        for staff_id, n in run(
            session,
            """
            SELECT x.sid, count(DISTINCT x.id) FROM (
                SELECT c.id, coalesce(c.assigned_staff_id, a.staff_id) AS sid
                  FROM salonos.complaints c
                  JOIN salonos.branches br ON br.id = c.branch_id
                  LEFT JOIN salonos.appointments a ON a.organization_id = c.organization_id AND a.id = c.appointment_id
                 WHERE c.organization_id = :o AND c.branch_id = ANY(CAST(:b AS uuid[]))
                   AND (c.submitted_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND c.submitted_at >= :t1 AND c.submitted_at < :t2
                UNION
                SELECT c.id, a.staff_id
                  FROM salonos.complaints c
                  JOIN salonos.branches br ON br.id = c.branch_id
                  JOIN salonos.appointments a ON a.organization_id = c.organization_id AND a.id = c.appointment_id
                 WHERE c.organization_id = :o AND c.branch_id = ANY(CAST(:b AS uuid[]))
                   AND (c.submitted_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND c.submitted_at >= :t1 AND c.submitted_at < :t2) x
             WHERE x.sid IS NOT NULL GROUP BY x.sid
            """,
            **params_for(cmp_scope, period),
        ):
            complaints[staff_id] = int(n)

    names = _staff_names(session, org)
    staff_ids = (
        _assigned_staff(session, scope)
        | set(appts)
        | set(services)
        | set(svc_rev)
        | set(prod_rev)
        | set(att)
        | set(reviews)
    )
    rows: list[dict[str, str | None]] = []
    suppressed = 0
    for sid in sorted(staff_ids, key=lambda s: (names.get(s, "~").lower(), str(s))):
        dist = reviews.get(sid, {})
        n_reviews = sum(dist.values())
        total_rating = Decimal(sum(k * v for k, v in dist.items()))
        if 0 < n_reviews < MIN_REVIEWS_FOR_AVERAGE:
            suppressed += 1
        present = sum(att[sid][s] for s in PRESENT_STATUSES) if sid in att else 0
        scheduled = sched.get(sid)
        revenue = svc_rev.get(sid, ZERO) + prod_rev.get(sid, ZERO)
        rows.append(
            {
                "staff": names.get(sid, "Staff member"),
                "appointments": count(appts.get(sid, 0)),
                "services": count(services.get(sid, 0)) if not rev_scope.empty else None,
                "revenue": money(revenue) if not rev_scope.empty else None,
                "avg_service_value": ratio_money(svc_rev.get(sid, ZERO), services.get(sid, 0))
                if not rev_scope.empty
                else None,
                "days_present": count(present) if not att_scope.empty else None,
                "days_late": count(att[sid]["LATE"])
                if sid in att
                else ("0" if not att_scope.empty else None),
                "absent": count(att[sid]["ABSENT"])
                if sid in att
                else ("0" if not att_scope.empty else None),
                "hours": number(hours.get(sid, ZERO), 1) if not att_scope.empty else None,
                "attendance_rate": ratio_percent(present, scheduled) if scheduled else None,
                "leave_days": count(leave.get(sid, 0)),
                "reviews": count(n_reviews) if not rev_review.empty else None,
                "avg_rating": _rating(n_reviews, total_rating) if not rev_review.empty else None,
                "r1": count(dist.get(1, 0)),
                "r2": count(dist.get(2, 0)),
                "r3": count(dist.get(3, 0)),
                "r4": count(dist.get(4, 0)),
                "r5": count(dist.get(5, 0)),
                "complaints": count(complaints.get(sid, 0)) if not cmp_scope.empty else None,
            }
        )
    if not rev_scope.empty:
        rows.append(
            {
                "staff": "Unassigned (no staff on the invoice line)",
                "appointments": None,
                "services": None,
                "revenue": money(unassigned),
                "avg_service_value": None,
                "days_present": None,
                "days_late": None,
                "absent": None,
                "hours": None,
                "attendance_rate": None,
                "leave_days": None,
                "reviews": None,
                "avg_rating": None,
                "r1": None,
                "r2": None,
                "r3": None,
                "r4": None,
                "r5": None,
                "complaints": None,
            }
        )
    if suppressed:
        completeness.append(
            info(
                "rating_suppressed",
                f"A rating average is shown only from {MIN_REVIEWS_FOR_AVERAGE} reviews; {suppressed} staff member(s) "
                "have fewer (count and distribution are shown).",
            )
        )
    completeness += [
        info(
            "review_population",
            "Ratings use non-withdrawn, non-rejected reviews (management view). A staff member's own page shows "
            "published reviews only, so the numbers can differ.",
        ),
        info("no_ranking", "Staff are listed alphabetically. There is no ranking or score."),
        info(
            "attendance_rate",
            "Attendance rate is shown only for staff with a schedule; otherwise counts only.",
        ),
        info("complaint_meaning", "A complaint is an allegation, not a finding."),
    ]
    if unassigned > 0:
        completeness.append(
            warn(
                "unassigned_revenue",
                f"{money(unassigned)} of billed revenue has no staff member on the line.",
            )
        )
    cols = [
        col("staff", "Staff member"),
        col("appointments", "Appointments handled", "count"),
        col("services", "Services completed", "count"),
        col("revenue", "Attributed revenue (billed ex-GST)", "money"),
        col("avg_service_value", "Average service value", "money"),
        col("days_present", "Days present", "count"),
        col("days_late", "Late", "count"),
        col("absent", "Absent", "count"),
        col("hours", "Punched hours", "number"),
        col("attendance_rate", "Attendance rate %", "percent"),
        col("leave_days", "Leave days", "count"),
        col("reviews", "Reviews", "count"),
        col("avg_rating", "Average rating", "number"),
        col("r1", "1 star", "count"),
        col("r2", "2 stars", "count"),
        col("r3", "3 stars", "count"),
        col("r4", "4 stars", "count"),
        col("r5", "5 stars", "count"),
        col("complaints", "Complaints involving", "count"),
    ]
    return envelope(
        report="staff.performance",
        title="Staff performance",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[
            metric(
                "staff_unassigned_revenue",
                money(unassigned) if not rev_scope.empty else None,
                basis="billed ex-GST",
            ),
        ],
        tables=[table("staff", "Staff performance (alphabetical; no ranking)", cols, rows)],
        completeness=completeness,
        keys=[
            "staff_appointments",
            "staff_services",
            "staff_revenue",
            "staff_avg_service_value",
            "staff_attendance",
            "attendance_rate",
            "staff_leave",
            "staff_rating",
            "staff_review_distribution",
            "staff_complaints",
        ],
    )


def trends(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    """Monthly services, attended days and services per attended day, per staff member (context, not a score)."""
    scope = staff_scope(session, ctx, org, branches)
    rev_scope = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, scope, need_timezone=True)
    att_scope = sub_scope(session, ctx, org, Perm.ATTENDANCE_READ, scope, need_timezone=True)
    services: dict[tuple[str, uuid.UUID], int] = defaultdict(int)
    attended: dict[tuple[str, uuid.UUID], int] = defaultdict(int)
    if not rev_scope.empty:
        for staff_id, month, n in run(
            session,
            """
            SELECT l.staff_id, to_char(date_trunc('month', (i.issued_at AT TIME ZONE br.timezone)), 'YYYY-MM'),
                   count(*)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
               AND l.line_type = 'service' AND l.staff_id IS NOT NULL
               AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
             GROUP BY 1, 2
            """,
            **params_for(rev_scope, period),
        ):
            services[(month, staff_id)] = int(n)
    if not att_scope.empty:
        for staff_id, month, n in run(
            session,
            """
            SELECT r.staff_id, to_char(date_trunc('month', r.attendance_date), 'YYYY-MM'), count(DISTINCT r.attendance_date)
              FROM salonos.attendance_records r
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.status IN ('PRESENT', 'LATE', 'HALF_DAY') AND r.attendance_date BETWEEN :d1 AND :d2
             GROUP BY 1, 2
            """,
            **params_for(att_scope, period),
        ):
            attended[(month, staff_id)] = int(n)
    names = _staff_names(session, org)
    keys = sorted(set(services) | set(attended), key=lambda k: (k[0], names.get(k[1], "~").lower()))
    rows = [
        {
            "month": m,
            "staff": names.get(s, "Staff member"),
            "services": count(services.get((m, s), 0)),
            "attended_days": count(attended.get((m, s), 0)),
            "services_per_day": ratio_money(services.get((m, s), 0), attended.get((m, s), 0)),
        }
        for m, s in keys
    ]
    for r in rows:
        if r["services_per_day"] is not None:
            r["services_per_day"] = number(Decimal(r["services_per_day"]), 2)
    return envelope(
        report="staff.trends",
        title="Staff trends (context for a manager, not a score)",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[],
        tables=[
            table(
                "monthly",
                "Services, attended days and services per attended day by month",
                [
                    col("month", "Month"),
                    col("staff", "Staff member"),
                    col("services", "Services", "count"),
                    col("attended_days", "Attended days", "count"),
                    col("services_per_day", "Services per attended day", "number"),
                ],
                rows,
                chart="line",
                x="month",
                series=["services"],
            )
        ],
        completeness=[
            info(
                "not_a_score",
                "These figures are context for a manager. They are not a score or ranking and must not be used as the sole basis of any decision about a person.",
            ),
            info(
                "needs_complete_data",
                "Meaningful only where attendance and invoice-line staff are recorded completely.",
            ),
        ],
        keys=["staff_trend"],
    )


# --------------------------------------------------------------------------------------------- personal report
def my_performance(
    session: Session, ctx: AuthContext, org: uuid.UUID, period: Period
) -> ReportResult:
    """The caller's own activity: counts, attendance, leave and published reviews. No revenue, customers or salary."""
    scope = resolve_scope(session, ctx, org, Perm.REPORT_READ_OWN, None)
    own = [
        r[0]
        for r in run(
            session,
            "SELECT id FROM salonos.staff_members WHERE organization_id = :o AND user_profile_id = :me",
            o=org,
            me=ctx.profile_id,
        )
    ]
    if not own:
        raise NotFoundError()
    me = [str(x) for x in own]
    p = {**params_for(scope, period), "me": me}
    service_rows: list[tuple[str, str, int]] = []
    if not scope.empty:
        for _branch_id, service_id, month, n in run(
            session,
            "SELECT branch_id, service_id, month, line_count FROM salonos_private.own_service_counts(:o, :d1, :d2)",
            o=org,
            d1=period.start,
            d2=period.end,
        ):
            service_rows.append((str(service_id), month.strftime("%Y-%m"), int(n)))
    service_names = {
        str(r[0]): r[1]
        for r in run(
            session, "SELECT id, name FROM salonos.services WHERE organization_id = :o", o=org
        )
    }
    appt: dict[str, int] = defaultdict(int)
    att: dict[str, int] = defaultdict(int)
    leave_days = 0
    dist: dict[int, int] = defaultdict(int)
    if not scope.empty:
        for status, n in run(
            session,
            """
            SELECT a.status, count(*)
              FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
             WHERE a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[]))
               AND a.staff_id = ANY(CAST(:me AS uuid[]))
               AND (a.starts_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
             GROUP BY a.status
            """,
            **p,
        ):
            appt[status] = int(n)
        for status, n in run(
            session,
            """
            SELECT r.status, count(*) FROM salonos.attendance_records r
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.staff_id = ANY(CAST(:me AS uuid[])) AND r.attendance_date BETWEEN :d1 AND :d2
             GROUP BY r.status
            """,
            **p,
        ):
            att[status] = int(n)
        for rating, n in run(
            session,
            """
            SELECT r.rating, count(*)
              FROM salonos.reviews r JOIN salonos.branches br ON br.id = r.branch_id
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.staff_id = ANY(CAST(:me AS uuid[])) AND r.status = 'PUBLISHED' AND r.withdrawn_at IS NULL
               AND (r.created_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND r.created_at >= :t1 AND r.created_at < :t2
             GROUP BY r.rating
            """,
            **p,
        ):
            dist[int(rating)] = int(n)
    leave_days = int(
        run(
            session,
            """
            SELECT coalesce(sum(LEAST(lr.end_date, CAST(:d2 AS date)) - GREATEST(lr.start_date, CAST(:d1 AS date)) + 1), 0)
              FROM salonos.leave_requests lr
             WHERE lr.organization_id = :o AND lr.staff_id = ANY(CAST(:me AS uuid[])) AND lr.status = 'APPROVED'
               AND lr.start_date <= :d2 AND lr.end_date >= :d1
            """,
            o=org,
            me=me,
            d1=period.start,
            d2=period.end,
        )[0][0]
    )
    n_reviews = sum(dist.values())
    total_services = sum(n for _s, _m, n in service_rows)
    by_service: dict[str, int] = defaultdict(int)
    for service_id, _month, n in service_rows:
        by_service[service_names.get(service_id, "Service")] += n
    metrics = [
        metric(
            "my_services", count(total_services), "count", basis="service lines attributed to you"
        ),
        metric("my_appointments", count(appt.get("COMPLETED", 0)), "count", basis="completed"),
        metric(
            "my_attendance",
            count(sum(att.get(s, 0) for s in PRESENT_STATUSES)),
            "count",
            basis="days present, late or half day",
        ),
        metric("my_leave", count(leave_days), "count", basis="approved leave days"),
        metric(
            "my_reviews",
            count(n_reviews),
            "count",
            basis="published reviews",
            note=(
                f"Average {number(Decimal(sum(k * v for k, v in dist.items())) / n_reviews, 2)}"
                if n_reviews >= MIN_REVIEWS_FOR_AVERAGE
                else f"An average is shown from {MIN_REVIEWS_FOR_AVERAGE} reviews."
            ),
        ),
    ]
    return envelope(
        report="me.performance",
        title="My performance",
        basis="Your own activity only, in each branch's local business date",
        period=period,
        scope=scope,
        metrics=metrics,
        tables=[
            table(
                "my_services",
                "Services you completed",
                [col("service", "Service"), col("count", "Count", "count")],
                [{"service": k, "count": count(v)} for k, v in sorted(by_service.items())],
            ),
            table(
                "my_appointments",
                "Your appointments by status",
                [col("status", "Status"), col("count", "Appointments", "count")],
                [{"status": k, "count": count(v)} for k, v in sorted(appt.items())],
            ),
            table(
                "my_attendance",
                "Your attendance by status",
                [col("status", "Status"), col("count", "Days", "count")],
                [{"status": k, "count": count(v)} for k, v in sorted(att.items())],
            ),
            table(
                "my_review_distribution",
                "Your published reviews by rating",
                [col("rating", "Rating"), col("count", "Reviews", "count")],
                [{"rating": str(r), "count": count(dist.get(r, 0))} for r in range(1, 6)],
                chart="bar",
                x="rating",
                series=["count"],
            ),
        ],
        completeness=[
            info(
                "own_data_only",
                "This page shows only your own activity. It does not show revenue, customers, other staff or pay.",
            ),
            info(
                "published_only",
                "Reviews shown are published reviews about you; management also sees unpublished ones.",
            ),
        ],
        keys=["my_services", "my_appointments", "my_attendance", "my_leave", "my_reviews"],
    )


def period_productivity(
    session: Session, rev_scope: ReportScope, att_scope: ReportScope, period: Period
) -> dict[uuid.UUID, tuple[int, int]]:
    """Per staff member: (service lines, attended days) in the period."""
    services: dict[uuid.UUID, int] = defaultdict(int)
    days: dict[uuid.UUID, int] = defaultdict(int)
    if not rev_scope.empty:
        for staff_id, n in run(
            session,
            """
            SELECT l.staff_id, count(*)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
               AND l.line_type = 'service' AND l.staff_id IS NOT NULL
               AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
             GROUP BY l.staff_id
            """,
            **params_for(rev_scope, period),
        ):
            services[staff_id] = int(n)
    if not att_scope.empty:
        for staff_id, n in run(
            session,
            """
            SELECT r.staff_id, count(DISTINCT r.attendance_date)
              FROM salonos.attendance_records r
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.status IN ('PRESENT', 'LATE', 'HALF_DAY') AND r.attendance_date BETWEEN :d1 AND :d2
             GROUP BY r.staff_id
            """,
            **params_for(att_scope, period),
        ):
            days[staff_id] = int(n)
    return {s: (services.get(s, 0), days.get(s, 0)) for s in set(services) | set(days)}

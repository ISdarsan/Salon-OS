"""Customer reports (Stage 10.3): new and returning customers, 90-day retention, visit frequency, spend, membership.

A "new customer" is a customer whose FIRST COMPLETED visit falls in the period. Retention uses a 90-day window; a
customer whose first visit is less than 90 days old cannot have had the chance to return, so those customers are
excluded from the rate and the period is marked incomplete (right-censored). No customer name, phone or identifier is
ever returned: every figure is an aggregate.
"""

import uuid
from collections.abc import Sequence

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
    money,
    params_for,
    ratio_money,
    ratio_per,
    ratio_percent,
    run,
    table,
    warn,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope, sub_scope

RETENTION_DAYS = 90
BASIS = "Completed visits and issued invoices, in each branch's local business date"
_VISIT = (
    "a.organization_id = :o AND a.branch_id = ANY(CAST(:b AS uuid[])) AND a.status = 'COMPLETED'"
)
_LOCAL_START = "(a.starts_at AT TIME ZONE br.timezone)::date"
_DUPLICATES = (
    "Customer identity: duplicate customer records inflate new-customer counts, and visits are seen only in the "
    "branches you may report on."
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
    new = returning = active = visits = 0
    distribution: dict[str, int] = {"1": 0, "2": 0, "3+": 0}
    if not scope.empty:
        p = params_for(scope, period)
        row = run(
            session,
            f"""
            WITH firsts AS (
                SELECT a.customer_id, min({_LOCAL_START}) AS first_day
                  FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
                 WHERE {_VISIT} AND {_LOCAL_START} <= :d2 AND a.starts_at < :t2
                 GROUP BY a.customer_id),
            inperiod AS (
                SELECT a.customer_id, count(*) AS n
                  FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
                 WHERE {_VISIT} AND {_LOCAL_START} BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
                 GROUP BY a.customer_id)
            SELECT count(*) FILTER (WHERE f.first_day >= :d1), count(*) FILTER (WHERE f.first_day < :d1),
                   count(*), coalesce(sum(i.n), 0)
              FROM inperiod i JOIN firsts f ON f.customer_id = i.customer_id
            """,
            **p,
        )[0]
        new, returning, active, visits = int(row[0]), int(row[1]), int(row[2]), int(row[3])
        for bucket, n in run(
            session,
            f"""
            SELECT CASE WHEN c.n >= 3 THEN '3+' ELSE c.n::text END, count(*)
              FROM (SELECT a.customer_id, count(*) AS n
                      FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
                     WHERE {_VISIT} AND {_LOCAL_START} BETWEEN :d1 AND :d2 AND a.starts_at >= :t1 AND a.starts_at < :t2
                     GROUP BY a.customer_id) c
             GROUP BY 1
            """,
            **p,
        ):
            distribution[bucket] = int(n)
    spend_scope = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, scope, need_timezone=True)
    spend, bill_count, spend_customers = ZERO, 0, 0
    if not spend_scope.empty:
        r = run(
            session,
            """
            SELECT coalesce(sum(l.taxable_amount), 0), count(DISTINCT i.id), count(DISTINCT i.customer_id)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
               AND l.line_type IN ('service', 'product')
               AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
            """,
            **params_for(spend_scope, period),
        )[0]
        spend, bill_count, spend_customers = dec(r[0]), int(r[1]), int(r[2])
    metrics = [
        metric("new_customers", count(new), "count", basis="first completed visit in the period"),
        metric("returning_customers", count(returning), "count"),
        metric(
            "visit_frequency",
            ratio_per(visits, active),
            "number",
            note="Completed visits per customer.",
        ),
    ]
    completeness: list[Completeness] = [info("identity", _DUPLICATES)]
    if spend_scope.empty:
        completeness.append(
            info("spend_hidden", "Spend figures need financial report access and are not shown.")
        )
    else:
        metrics += [
            metric(
                "avg_spend_per_customer", ratio_money(spend, spend_customers), basis="billed ex-GST"
            ),
            metric("avg_bill", ratio_money(spend, bill_count), basis="billed ex-GST"),
        ]
    tables = [
        table(
            "visit_distribution",
            "Visits per customer in the period",
            [col("visits", "Visits"), col("customers", "Customers", "count")],
            [{"visits": k, "customers": count(v)} for k, v in distribution.items()],
            chart="bar",
            x="visits",
            series=["customers"],
        ),
        table(
            "new_vs_returning",
            "New and returning customers",
            [col("kind", "Customers"), col("count", "Count", "count")],
            [
                {"kind": "New", "count": count(new)},
                {"kind": "Returning", "count": count(returning)},
            ],
            chart="bar",
            x="kind",
            series=["count"],
        ),
    ]
    return envelope(
        report="customers.summary",
        title="Customers",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=completeness,
        keys=["avg_spend_per_customer", "avg_bill"],
    )


def retention(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = operations_scope(session, ctx, org, branches)
    cohort = mature = retained_mature = retained_all = 0
    if not scope.empty:
        row = run(
            session,
            f"""
            WITH firsts AS (
                SELECT DISTINCT ON (a.customer_id) a.customer_id, {_LOCAL_START} AS first_day, br.timezone AS tz
                  FROM salonos.appointments a JOIN salonos.branches br ON br.id = a.branch_id
                 WHERE {_VISIT} AND {_LOCAL_START} <= :d2 AND a.starts_at < :t2
                 ORDER BY a.customer_id, a.starts_at),
            cohort AS (
                SELECT f.*, EXISTS (
                    SELECT 1 FROM salonos.appointments a2
                      JOIN salonos.branches br2 ON br2.id = a2.branch_id
                     WHERE a2.organization_id = :o AND a2.branch_id = ANY(CAST(:b AS uuid[]))
                       AND a2.status = 'COMPLETED' AND a2.customer_id = f.customer_id
                       AND (a2.starts_at AT TIME ZONE br2.timezone)::date > f.first_day
                       AND (a2.starts_at AT TIME ZONE br2.timezone)::date <= f.first_day + {RETENTION_DAYS}
                ) AS came_back,
                f.first_day + {RETENTION_DAYS} <= (now() AT TIME ZONE f.tz)::date AS is_mature
                  FROM firsts f WHERE f.first_day BETWEEN :d1 AND :d2)
            SELECT count(*), count(*) FILTER (WHERE is_mature),
                   count(*) FILTER (WHERE is_mature AND came_back), count(*) FILTER (WHERE came_back)
              FROM cohort
            """,
            **params_for(scope, period),
        )[0]
        cohort, mature, retained_mature, retained_all = (int(x) for x in row)
    immature = cohort - mature
    completeness: list[Completeness] = [info("identity", _DUPLICATES)]
    if immature:
        completeness.append(
            warn(
                "retention_incomplete",
                f"{immature} of {cohort} new customers had their first visit less than {RETENTION_DAYS} days ago. "
                "They are excluded from the retention rate; this period is incomplete (right-censored).",
            )
        )
    return envelope(
        report="customers.retention",
        title=f"Customer retention ({RETENTION_DAYS} days)",
        basis=f"Of customers whose first completed visit is in the period: share with another completed visit "
        f"within {RETENTION_DAYS} days",
        period=period,
        scope=scope,
        metrics=[
            metric(
                "new_customers", count(cohort), "count", basis="first completed visit in the period"
            ),
            metric(
                "retention_rate",
                ratio_percent(retained_mature, mature),
                "percent",
                basis=f"{mature} customers old enough to measure",
                note="Incomplete" if immature else None,
            ),
        ],
        tables=[
            table(
                "cohort",
                "Retention of the period's new customers",
                [col("measure", "Measure"), col("customers", "Customers", "count")],
                [
                    {"measure": "New customers", "customers": count(cohort)},
                    {
                        "measure": f"Old enough to measure ({RETENTION_DAYS} days)",
                        "customers": count(mature),
                    },
                    {
                        "measure": "Returned within 90 days (old enough)",
                        "customers": count(retained_mature),
                    },
                    {
                        "measure": "Returned so far (all, provisional)",
                        "customers": count(retained_all),
                    },
                ],
            )
        ],
        completeness=completeness,
        keys=["returning_customers"],
    )


def membership(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = operations_scope(session, ctx, org, branches)
    issued = revoked = 0
    card_scope = sub_scope(session, ctx, org, Perm.MEMBERSHIP_READ, scope, need_timezone=True)
    if not card_scope.empty:
        r = run(
            session,
            """
            SELECT count(*) FILTER (WHERE (m.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND m.issued_at >= :t1 AND m.issued_at < :t2),
                   count(*) FILTER (WHERE m.revoked_at IS NOT NULL
                                      AND (m.revoked_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND m.revoked_at >= :t1 AND m.revoked_at < :t2)
              FROM salonos.membership_cards m JOIN salonos.branches br ON br.id = m.issued_branch_id
             WHERE m.organization_id = :o AND m.issued_branch_id = ANY(CAST(:b AS uuid[]))
            """,
            **params_for(card_scope, period),
        )[0]
        issued, revoked = int(r[0]), int(r[1])
    fin_scope = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, scope, need_timezone=True)
    fees = ZERO
    rows: list[dict[str, str | None]] = []
    if not fin_scope.empty:
        fees = dec(
            run(
                session,
                """
                SELECT coalesce(sum(i.total), 0)
                  FROM salonos.invoices i JOIN salonos.branches br ON br.id = i.branch_id
                 WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
                   AND i.kind = 'membership'
                   AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
                """,
                **params_for(fin_scope, period),
            )[0][0]
        )
        for member, n, spend in run(
            session,
            """
            SELECT i.member_pricing_applied, count(DISTINCT i.id), coalesce(sum(l.taxable_amount), 0)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
               AND l.line_type IN ('service', 'product')
               AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2
             GROUP BY i.member_pricing_applied
            """,
            **params_for(fin_scope, period),
        ):
            rows.append(
                {
                    "group": "Member pricing applied" if member else "Regular pricing",
                    "invoices": count(n),
                    "average_bill": ratio_money(spend, n),
                    "total": money(spend),
                }
            )
    completeness = [
        info(
            "membership_limits",
            "Cards are lifetime (no renewal or churn). Member savings cannot be computed because the regular price "
            "is not stored on a member-priced line.",
        )
    ]
    if card_scope.empty:
        completeness.append(
            info("cards_hidden", "Card counts need membership access and are not shown.")
        )
    if fin_scope.empty:
        completeness.append(
            info(
                "fees_hidden",
                "Fee revenue and bills need financial report access and are not shown.",
            )
        )
    return envelope(
        report="customers.membership",
        title="Membership performance",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[
            metric(
                "membership_cards", count(issued), "count", note=f"{revoked} revoked in the period."
            ),
            metric("membership_fees", money(fees), basis="billed"),
        ],
        tables=[
            table(
                "member_vs_non_member",
                "Members and non-members (service and product bills, ex-GST)",
                [
                    col("group", "Pricing"),
                    col("invoices", "Invoices", "count"),
                    col("average_bill", "Average bill", "money"),
                    col("total", "Total", "money"),
                ],
                sorted(rows, key=lambda r: str(r["group"])),
            )
        ],
        completeness=completeness,
        keys=["member_vs_non_member"],
    )

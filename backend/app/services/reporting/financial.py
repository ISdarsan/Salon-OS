"""Financial reports (Stage 10.2): billed, collected, refunds, outstanding, GST, expenses, payroll, operating margin.

The separations the owner asked for are kept strictly:
  * billed   = issued invoices by issue date (GST-inclusive, ex-GST and GST shown separately);
  * collected = payment ledger rows minus refund ledger rows by the day they were recorded;
  * outstanding = a point-in-time balance (invoice total - payments), identical to the billing module's balance;
  * refunds reverse revenue; their GST is an ESTIMATE apportioned pro rata per refund row;
  * a cancelled invoice is removed from billed in every period and reported separately by cancellation date.
Appointment values never enter a money figure. The margin is a management estimate with a mandatory completeness panel.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.models import PayrollRun
from app.schemas.reports import Completeness, ReportResult
from app.services.payroll_service import money_state
from app.services.reporting import stockcost
from app.services.reporting.common import (
    ZERO,
    change_percent,
    col,
    count,
    dec,
    envelope,
    info,
    metric,
    money,
    params_for,
    run,
    table,
    warn,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope, sub_scope

FINALIZED = ("FINALIZED", "PARTIALLY_PAID", "PAID")
STOCK_LIKE_CATEGORIES = ("Product Purchases", "Salon Supplies")
BASIS = "Billed = issued invoices; collected = payments minus refunds; all in the branch's local business dates"

_ISSUED_WINDOW = (
    "i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued' "
    "AND (i.issued_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.issued_at >= :t1 AND i.issued_at < :t2"
)


def financial_scope(
    session: Session, ctx: AuthContext, org: uuid.UUID, branches: Sequence[uuid.UUID] | None
) -> ReportScope:
    return resolve_scope(session, ctx, org, Perm.REPORT_FINANCIAL, branches)


# ------------------------------------------------------------------------------------------------ queries
def billing_totals(
    session: Session, scope: ReportScope, period: Period, *, previous: bool = False
) -> dict[str, dict[uuid.UUID, Decimal]]:
    """Per-branch billed, refund and collected figures for one period (the current or the comparison one)."""
    p = params_for(scope, period, previous=previous)
    out: dict[str, dict[uuid.UUID, Decimal]] = defaultdict(dict)
    if scope.empty:
        return out
    inv = run(
        session,
        f"""
        SELECT i.branch_id, count(*), coalesce(sum(i.subtotal), 0), coalesce(sum(i.discount_total), 0),
               coalesce(sum(i.total), 0), coalesce(sum(i.taxable_total), 0), coalesce(sum(i.tax_total), 0),
               coalesce(sum(i.total) FILTER (WHERE i.kind = 'membership'), 0)
          FROM salonos.invoices i JOIN salonos.branches br ON br.id = i.branch_id
         WHERE {_ISSUED_WINDOW}
         GROUP BY i.branch_id
        """,
        **p,
    )
    names = ("invoices", "gross", "discounts", "billed", "taxable", "gst", "membership")
    for row in inv:
        for key, value in zip(names, row[1:], strict=True):
            out[key][row[0]] = dec(value)
    pay = run(
        session,
        """
        SELECT pm.branch_id,
               coalesce(sum(pm.amount) FILTER (WHERE pm.kind = 'payment'), 0),
               coalesce(sum(pm.amount) FILTER (WHERE pm.kind = 'refund'), 0)
          FROM salonos.payments pm JOIN salonos.branches br ON br.id = pm.branch_id
         WHERE pm.organization_id = :o AND pm.branch_id = ANY(CAST(:b AS uuid[]))
           AND (pm.recorded_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND pm.recorded_at >= :t1 AND pm.recorded_at < :t2
         GROUP BY pm.branch_id
        """,
        **p,
    )
    for branch_id, received, refunded in pay:
        out["received"][branch_id] = dec(received)
        out["refunds"][branch_id] = dec(refunded)
        out["collected"][branch_id] = dec(received) - dec(refunded)
    est = run(
        session,
        """
        SELECT pm.branch_id,
               coalesce(sum(round(pm.amount * i.taxable_total / nullif(i.total, 0), 2))
                        FILTER (WHERE i.status = 'issued'), 0),
               coalesce(sum(pm.amount) FILTER (WHERE i.status = 'cancelled'), 0)
          FROM salonos.payments pm
          JOIN salonos.invoices i ON i.organization_id = pm.organization_id AND i.id = pm.invoice_id
          JOIN salonos.branches br ON br.id = pm.branch_id
         WHERE pm.kind = 'refund' AND pm.organization_id = :o AND pm.branch_id = ANY(CAST(:b AS uuid[]))
           AND (pm.recorded_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND pm.recorded_at >= :t1 AND pm.recorded_at < :t2
         GROUP BY pm.branch_id
        """,
        **p,
    )
    for branch_id, estimate, on_cancelled in est:
        out["refund_est"][branch_id] = dec(estimate)
        out["refund_on_cancelled"][branch_id] = dec(on_cancelled)
    for branch_id, taxable in out["taxable"].items():
        out["net_revenue"][branch_id] = taxable - out["refund_est"].get(branch_id, ZERO)
    for branch_id in out["refund_est"]:
        out["net_revenue"].setdefault(branch_id, ZERO - out["refund_est"][branch_id])
    return out


def _sum(values: dict[uuid.UUID, Decimal] | None) -> Decimal:
    return sum((values or {}).values(), ZERO)


def _tot(data: dict[str, dict[uuid.UUID, Decimal]], key: str) -> Decimal:
    return _sum(data.get(key))


# ------------------------------------------------------------------------------------------------ summary
def summary(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    cur = billing_totals(session, scope, period)
    prev = (
        billing_totals(session, scope, period, previous=True)
        if period.compare_start is not None
        else None
    )

    def chg(key: str) -> str | None:
        return change_percent(_tot(cur, key), _tot(prev, key)) if prev is not None else None

    est_total = _tot(cur, "refund_est")
    outstanding = _outstanding(session, scope, period)
    metrics = [
        metric("billed_ex_gst", money(_tot(cur, "taxable")), basis="billed", change=chg("taxable")),
        metric("billed_incl_gst", money(_tot(cur, "billed")), basis="billed", change=chg("billed")),
        metric("gst", money(_tot(cur, "gst")), basis="billed", change=chg("gst")),
        metric("gross_billed", money(_tot(cur, "gross")), basis="billed"),
        metric("discounts", money(_tot(cur, "discounts")), basis="billed"),
        metric(
            "refunds",
            money(_tot(cur, "refunds")),
            basis="cash, by refund date",
            change=chg("refunds"),
        ),
        metric(
            "refunds_ex_gst_estimate",
            money(est_total),
            basis="estimate",
            estimate=True,
            note="GST is apportioned pro rata per refund row; refunds carry no tax split.",
        ),
        metric(
            "net_revenue_ex_gst",
            money(_tot(cur, "net_revenue")),
            basis="billed less refund reversal (estimate)",
            estimate=True,
            change=chg("net_revenue"),
        ),
        metric("payments_received", money(_tot(cur, "received")), basis="cash"),
        metric(
            "collected",
            money(_tot(cur, "collected")),
            basis="cash, by payment date",
            change=chg("collected"),
        ),
        metric("membership_fees", money(_tot(cur, "membership")), basis="billed"),
        metric(
            "outstanding",
            money(sum((v[1] for v in outstanding.values()), ZERO)),
            basis=f"as of {period.end.isoformat()}",
        ),
    ]
    rows = []
    names = scope.names()
    for branch in scope.branches:
        b = branch.id
        rows.append(
            {
                "branch": names[b],
                "billed_ex_gst": money(cur["taxable"].get(b)),
                "gst": money(cur["gst"].get(b)),
                "billed_incl_gst": money(cur["billed"].get(b)),
                "discounts": money(cur["discounts"].get(b)),
                "refunds": money(cur["refunds"].get(b)),
                "collected": money(cur["collected"].get(b)),
                "net_revenue_ex_gst": money(cur["net_revenue"].get(b)),
                "outstanding": money(outstanding.get(b, (0, ZERO))[1]),
            }
        )
    tables = [
        table(
            "by_branch",
            "By branch",
            [
                col("branch", "Branch"),
                col("billed_ex_gst", "Billed ex-GST", "money"),
                col("gst", "GST", "money"),
                col("billed_incl_gst", "Billed incl. GST", "money"),
                col("discounts", "Discounts", "money"),
                col("refunds", "Refunds", "money"),
                col("collected", "Collected", "money"),
                col("net_revenue_ex_gst", "Net revenue ex-GST (est.)", "money"),
                col("outstanding", "Outstanding", "money"),
            ],
            rows,
            chart="bar",
            x="branch",
            series=["billed_ex_gst", "collected"],
        )
    ]
    completeness: list[Completeness] = [
        info(
            "refund_gst_estimate",
            "GST on refunds is an estimate (pro rata per refund row, up to 0.01 rounding per row).",
        ),
        info(
            "not_a_gst_return",
            "GST figures are reporting estimates from the tax snapshot of each invoice, not a statutory GST return.",
        ),
    ]
    on_cancelled = _tot(cur, "refund_on_cancelled")
    if on_cancelled > 0:
        completeness.append(
            info(
                "refunds_on_cancelled",
                f"Refunds of {money(on_cancelled)} belong to invoices that were later cancelled; they are in the "
                "cash figures but not deducted from revenue again (the invoice is already excluded from billed).",
            )
        )
    return envelope(
        report="financial.summary",
        title="Financial summary",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=completeness,
        keys=["ageing", "cancelled_invoices"],
    )


# ------------------------------------------------------------------------------------------------ receivables
def _outstanding(
    session: Session, scope: ReportScope, period: Period
) -> dict[uuid.UUID, tuple[int, Decimal]]:
    """Per branch: (invoices with a balance, outstanding amount) as of the last day of the period."""
    out: dict[uuid.UUID, tuple[int, Decimal]] = {}
    if scope.empty:
        return out
    for branch_id, n, amount in run(
        session,
        _OUTSTANDING_SQL.replace(
            "{select}", "inv.branch_id, count(*), sum(inv.total - coalesce(paid.amt, 0))"
        )
        .replace("{bucket}", "")
        .replace("{group}", "GROUP BY inv.branch_id"),
        **params_for(scope, period),
    ):
        out[branch_id] = (int(n), dec(amount))
    return out


_OUTSTANDING_SQL = """
    WITH inv AS (
        SELECT i.id, i.branch_id, i.total,
               (i.issued_at AT TIME ZONE br.timezone)::date AS issued_on
          FROM salonos.invoices i JOIN salonos.branches br ON br.id = i.branch_id
         WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'issued'
           AND (i.issued_at AT TIME ZONE br.timezone)::date <= :d2 AND i.issued_at < :t2),
    paid AS (
        SELECT pm.invoice_id, sum(pm.amount) AS amt
          FROM salonos.payments pm JOIN salonos.branches br ON br.id = pm.branch_id
         WHERE pm.organization_id = :o AND pm.branch_id = ANY(CAST(:b AS uuid[])) AND pm.kind = 'payment'
           AND (pm.recorded_at AT TIME ZONE br.timezone)::date <= :d2 AND pm.recorded_at < :t2
         GROUP BY pm.invoice_id)
    SELECT {select}{bucket}
      FROM inv LEFT JOIN paid ON paid.invoice_id = inv.id
     WHERE inv.total - coalesce(paid.amt, 0) > 0
     {group}
"""

BUCKETS = ("0-7", "8-30", "31-60", "61+")


def receivables(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    aged: dict[tuple[uuid.UUID, str], tuple[int, Decimal]] = {}
    if not scope.empty:
        sql = (
            _OUTSTANDING_SQL.replace(
                "{select}",
                "inv.branch_id, CASE WHEN CAST(:d2 AS date) - inv.issued_on <= 7 THEN '0-7' "
                "WHEN CAST(:d2 AS date) - inv.issued_on <= 30 THEN '8-30' "
                "WHEN CAST(:d2 AS date) - inv.issued_on <= 60 THEN '31-60' ELSE '61+' END, "
                "count(*), sum(inv.total - coalesce(paid.amt, 0))",
            )
            .replace("{bucket}", "")
            .replace("{group}", "GROUP BY 1, 2")
        )
        for branch_id, bucket, n, amount in run(session, sql, **params_for(scope, period)):
            aged[(branch_id, bucket)] = (int(n), dec(amount))
    # The per-branch totals are the sum of the buckets: one pass over the (RLS-filtered) invoices and payments, not two.
    totals: dict[uuid.UUID, tuple[int, Decimal]] = {}
    for (branch_id, _bucket), (n, amount) in aged.items():
        count_so_far, amount_so_far = totals.get(branch_id, (0, ZERO))
        totals[branch_id] = (count_so_far + n, amount_so_far + amount)
    names = scope.names()
    rows = []
    for branch in scope.branches:
        row: dict[str, str | None] = {"branch": names[branch.id]}
        for bucket in BUCKETS:
            row[f"b_{bucket}"] = money(aged.get((branch.id, bucket), (0, ZERO))[1])
        row["total"] = money(totals.get(branch.id, (0, ZERO))[1])
        row["invoices"] = count(totals.get(branch.id, (0, ZERO))[0])
        rows.append(row)
    total_amount = sum((v[1] for v in totals.values()), ZERO)
    by_bucket = {b: sum((v[1] for (br, bk), v in aged.items() if bk == b), ZERO) for b in BUCKETS}
    tables = [
        table(
            "ageing_total",
            "Ageing (all selected branches)",
            [col("bucket", "Days since issue"), col("amount", "Outstanding", "money")],
            [{"bucket": b, "amount": money(by_bucket[b])} for b in BUCKETS],
            chart="bar",
            x="bucket",
            series=["amount"],
        ),
        table(
            "ageing_by_branch",
            "Ageing by branch",
            [
                col("branch", "Branch"),
                *[col(f"b_{b}", f"{b} days", "money") for b in BUCKETS],
                col("total", "Total", "money"),
                col("invoices", "Invoices", "count"),
            ],
            rows,
        ),
    ]
    return envelope(
        report="financial.receivables",
        title="Outstanding receivables and ageing",
        basis=f"Point in time: as of {period.end.isoformat()}",
        period=period,
        scope=scope,
        metrics=[
            metric("outstanding", money(total_amount), basis=f"as of {period.end.isoformat()}"),
        ],
        tables=tables,
        completeness=[],
        keys=["ageing"],
    )


# ------------------------------------------------------------------------------------------------ payments
def payments(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    rows_by: dict[tuple[uuid.UUID, str], tuple[Decimal, Decimal]] = {}
    if not scope.empty:
        for branch_id, method, received, refunded in run(
            session,
            """
            SELECT pm.branch_id, pm.method,
                   coalesce(sum(pm.amount) FILTER (WHERE pm.kind = 'payment'), 0),
                   coalesce(sum(pm.amount) FILTER (WHERE pm.kind = 'refund'), 0)
              FROM salonos.payments pm JOIN salonos.branches br ON br.id = pm.branch_id
             WHERE pm.organization_id = :o AND pm.branch_id = ANY(CAST(:b AS uuid[]))
               AND (pm.recorded_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND pm.recorded_at >= :t1 AND pm.recorded_at < :t2
             GROUP BY pm.branch_id, pm.method
            """,
            **params_for(scope, period),
        ):
            rows_by[(branch_id, method)] = (dec(received), dec(refunded))
    names = scope.names()
    method_rows: list[dict[str, str | None]] = []
    branch_rows: list[dict[str, str | None]] = []
    for method in ("cash", "upi", "card"):
        rec = sum((v[0] for (b, m), v in rows_by.items() if m == method), ZERO)
        ref = sum((v[1] for (b, m), v in rows_by.items() if m == method), ZERO)
        method_rows.append(
            {
                "method": method.upper() if method == "upi" else method.capitalize(),
                "received": money(rec),
                "refunded": money(ref),
                "net": money(rec - ref),
            }
        )
    for branch in scope.branches:
        for method in ("cash", "upi", "card"):
            rec, ref = rows_by.get((branch.id, method), (ZERO, ZERO))
            branch_rows.append(
                {
                    "branch": names[branch.id],
                    "method": method,
                    "received": money(rec),
                    "refunded": money(ref),
                    "net": money(rec - ref),
                }
            )
    received = sum((v[0] for v in rows_by.values()), ZERO)
    refunded = sum((v[1] for v in rows_by.values()), ZERO)
    return envelope(
        report="financial.payments",
        title="Payments by method",
        basis="Cash: payment ledger rows by the day they were recorded",
        period=period,
        scope=scope,
        metrics=[
            metric("payments_received", money(received), basis="cash"),
            metric("refunds", money(refunded), basis="cash"),
            metric("collected", money(received - refunded), basis="cash"),
        ],
        tables=[
            table(
                "by_method",
                "Payment methods",
                [
                    col("method", "Method"),
                    col("received", "Received", "money"),
                    col("refunded", "Refunded", "money"),
                    col("net", "Net", "money"),
                ],
                method_rows,
                chart="bar",
                x="method",
                series=["received", "refunded"],
            ),
            table(
                "by_branch_method",
                "By branch and method",
                [
                    col("branch", "Branch"),
                    col("method", "Method"),
                    col("received", "Received", "money"),
                    col("refunded", "Refunded", "money"),
                    col("net", "Net", "money"),
                ],
                branch_rows,
            ),
        ],
        completeness=[],
        keys=[],
    )


# ------------------------------------------------------------------------------------------------ revenue by service
def revenue_by_service(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    service_rows: list[dict[str, str | None]] = []
    type_rows: list[dict[str, str | None]] = []
    totals: dict[str, Decimal] = {"service": ZERO, "product": ZERO, "membership": ZERO}
    if not scope.empty:
        p = params_for(scope, period)
        for line_type, n, gross, disc, net, taxable in run(
            session,
            f"""
            SELECT l.line_type, count(*), coalesce(sum(l.gross_amount), 0), coalesce(sum(l.discount_amount), 0),
                   coalesce(sum(l.net_amount), 0), coalesce(sum(l.taxable_amount), 0)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
             WHERE {_ISSUED_WINDOW}
             GROUP BY l.line_type ORDER BY l.line_type
            """,
            **p,
        ):
            totals[line_type] = dec(taxable)
            type_rows.append(
                {
                    "type": line_type,
                    "lines": count(n),
                    "gross": money(gross),
                    "discounts": money(disc),
                    "net": money(net),
                    "taxable": money(taxable),
                }
            )
        for name, n, qty, gross, disc, net, taxable in run(
            session,
            f"""
            SELECT coalesce(s.name, 'Unknown service'), count(*), coalesce(sum(l.quantity), 0),
                   coalesce(sum(l.gross_amount), 0), coalesce(sum(l.discount_amount), 0),
                   coalesce(sum(l.net_amount), 0), coalesce(sum(l.taxable_amount), 0)
              FROM salonos.invoice_lines l
              JOIN salonos.invoices i ON i.organization_id = l.organization_id AND i.id = l.invoice_id
              JOIN salonos.branches br ON br.id = i.branch_id
              LEFT JOIN salonos.services s ON s.organization_id = l.organization_id AND s.id = l.service_id
             WHERE {_ISSUED_WINDOW} AND l.line_type = 'service'
             GROUP BY s.name ORDER BY sum(l.taxable_amount) DESC, s.name LIMIT 200
            """,
            **p,
        ):
            service_rows.append(
                {
                    "service": name,
                    "lines": count(n),
                    "quantity": count(qty),
                    "gross": money(gross),
                    "discounts": money(disc),
                    "net": money(net),
                    "taxable": money(taxable),
                }
            )
    return envelope(
        report="financial.revenue_by_service",
        title="Revenue by service",
        basis="Billed ex-GST by invoice line; issued invoices only",
        period=period,
        scope=scope,
        metrics=[
            metric("product_revenue", money(totals["product"]), basis="billed ex-GST"),
            metric("membership_fees", money(totals["membership"]), basis="billed ex-GST"),
            metric(
                "revenue_by_service",
                money(totals["service"]),
                basis="billed ex-GST (service lines)",
            ),
        ],
        tables=[
            table(
                "services",
                "Service revenue",
                [
                    col("service", "Service"),
                    col("lines", "Lines", "count"),
                    col("quantity", "Quantity", "count"),
                    col("gross", "Gross", "money"),
                    col("discounts", "Discounts", "money"),
                    col("net", "Net incl. GST", "money"),
                    col("taxable", "Ex-GST", "money"),
                ],
                service_rows,
                note="Top 200 services by ex-GST revenue.",
                chart="bar",
                x="service",
                series=["taxable"],
            ),
            table(
                "line_types",
                "By line type",
                [
                    col("type", "Line type"),
                    col("lines", "Lines", "count"),
                    col("gross", "Gross", "money"),
                    col("discounts", "Discounts", "money"),
                    col("net", "Net incl. GST", "money"),
                    col("taxable", "Ex-GST", "money"),
                ],
                type_rows,
            ),
        ],
        completeness=[],
        keys=[],
    )


# ------------------------------------------------------------------------------------------------ tax
def tax(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    rows: list[dict[str, str | None]] = []
    if not scope.empty:
        names = scope.names()
        for branch_id, rate, n, taxable, gst, total in run(
            session,
            f"""
            SELECT i.branch_id, i.tax_rate_percent, count(*), coalesce(sum(i.taxable_total), 0),
                   coalesce(sum(i.tax_total), 0), coalesce(sum(i.total), 0)
              FROM salonos.invoices i JOIN salonos.branches br ON br.id = i.branch_id
             WHERE {_ISSUED_WINDOW}
             GROUP BY i.branch_id, i.tax_rate_percent ORDER BY i.branch_id, i.tax_rate_percent
            """,
            **params_for(scope, period),
        ):
            rows.append(
                {
                    "branch": names[branch_id],
                    "rate": str(dec(rate)),
                    "invoices": count(n),
                    "taxable": money(taxable),
                    "gst": money(gst),
                    "total": money(total),
                }
            )
    cur = billing_totals(session, scope, period)
    return envelope(
        report="financial.tax",
        title="GST billed (reporting estimate)",
        basis="From the tax snapshot stored on each issued invoice",
        period=period,
        scope=scope,
        metrics=[
            metric("billed_ex_gst", money(_tot(cur, "taxable")), basis="billed"),
            metric("gst", money(_tot(cur, "gst")), basis="billed"),
            metric("billed_incl_gst", money(_tot(cur, "billed")), basis="billed"),
        ],
        tables=[
            table(
                "by_rate",
                "By branch and tax rate (rate at the time of issue)",
                [
                    col("branch", "Branch"),
                    col("rate", "Rate %", "number"),
                    col("invoices", "Invoices", "count"),
                    col("taxable", "Taxable value", "money"),
                    col("gst", "GST", "money"),
                    col("total", "Total", "money"),
                ],
                rows,
            )
        ],
        completeness=[
            info(
                "not_a_gst_return",
                "These figures are reporting estimates, not a statutory GST return.",
            ),
            info("membership_no_gst", "Membership invoices carry no GST (shown at a 0% rate)."),
        ],
        keys=[],
    )


# ------------------------------------------------------------------------------------------------ cancellations
def cancellations(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = financial_scope(session, ctx, org, branches)
    rows: list[dict[str, str | None]] = []
    total_n, total_amount = 0, ZERO
    if not scope.empty:
        names = scope.names()
        for branch_id, n, amount in run(
            session,
            """
            SELECT i.branch_id, count(*), coalesce(sum(i.total), 0)
              FROM salonos.invoices i JOIN salonos.branches br ON br.id = i.branch_id
             WHERE i.organization_id = :o AND i.branch_id = ANY(CAST(:b AS uuid[])) AND i.status = 'cancelled'
               AND (i.cancelled_at AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2 AND i.cancelled_at >= :t1 AND i.cancelled_at < :t2
             GROUP BY i.branch_id
            """,
            **params_for(scope, period),
        ):
            total_n += int(n)
            total_amount += dec(amount)
            rows.append({"branch": names[branch_id], "invoices": count(n), "total": money(amount)})
    return envelope(
        report="financial.cancellations",
        title="Cancelled invoices",
        basis="By cancellation date; cancelled invoices are excluded from billed in every period",
        period=period,
        scope=scope,
        metrics=[
            metric(
                "cancelled_invoices",
                count(total_n),
                "count",
                basis="by cancellation date",
                note=f"Total value {money(total_amount)}.",
            ),
        ],
        tables=[
            table(
                "by_branch",
                "By branch",
                [
                    col("branch", "Branch"),
                    col("invoices", "Invoices", "count"),
                    col("total", "Value", "money"),
                ],
                rows,
            )
        ],
        completeness=[],
        keys=[],
    )


# ------------------------------------------------------------------------------------------------ margin
def _expenses(
    session: Session, scope: ReportScope, period: Period
) -> tuple[dict[uuid.UUID, Decimal], Decimal, dict[str, Decimal], list[tuple[str, Decimal, str]]]:
    """(operating by branch, pending total, operating by category, [(category, amount, status)])."""
    operating: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    by_category: dict[str, Decimal] = defaultdict(lambda: ZERO)
    pending = ZERO
    detail: list[tuple[str, Decimal, str]] = []
    if scope.empty:
        return operating, pending, by_category, detail
    for branch_id, category, status, amount in run(
        session,
        """
        SELECT e.branch_id, c.name, e.status, coalesce(sum(e.amount), 0)
          FROM salonos.expenses e
          JOIN salonos.expense_categories c ON c.organization_id = e.organization_id AND c.id = e.category_id
         WHERE e.organization_id = :o AND e.branch_id = ANY(CAST(:b AS uuid[]))
           AND e.expense_date BETWEEN :d1 AND :d2 AND e.status IN ('VERIFIED', 'PAID', 'SUBMITTED')
         GROUP BY e.branch_id, c.name, e.status
        """,
        **params_for(scope, period),
    ):
        detail.append((category, dec(amount), status))
        if status == "SUBMITTED":
            pending += dec(amount)
        else:
            operating[branch_id] += dec(amount)
            by_category[category] += dec(amount)
    return operating, pending, by_category, detail


def _payroll(session: Session, scope: ReportScope, period: Period) -> dict[str, object]:
    """Accrual cost, dated cash payments, legacy settled and outstanding for the runs of the period."""
    cost: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    out: dict[str, object] = {
        "cost": cost,
        "paid": ZERO,
        "legacy": ZERO,
        "outstanding": ZERO,
        "payable": ZERO,
        "unfinalized": 0,
    }
    if scope.empty:
        return out
    p = params_for(scope, period)
    for branch_id, amount in run(
        session,
        """
        SELECT r.branch_id,
               coalesce(sum(l.gross_earnings - l.unpaid_deduction
                            + coalesce((SELECT sum(a.amount) FROM salonos.payroll_adjustments a
                                         WHERE a.organization_id = l.organization_id AND a.line_id = l.id), 0)), 0)
          FROM salonos.payroll_lines l
          JOIN salonos.payroll_runs r ON r.organization_id = l.organization_id AND r.id = l.run_id
         WHERE l.organization_id = :o AND l.status = 'included'
           AND r.status IN ('FINALIZED', 'PARTIALLY_PAID', 'PAID')
           AND r.branch_id = ANY(CAST(:b AS uuid[])) AND r.period_start BETWEEN :d1 AND :d2
         GROUP BY r.branch_id
        """,
        **p,
    ):
        cost[branch_id] = dec(amount)
    paid = run(
        session,
        """
        SELECT coalesce(sum(pp.amount), 0) FROM salonos.payroll_payments pp
         WHERE pp.organization_id = :o AND pp.branch_id = ANY(CAST(:b AS uuid[]))
           AND pp.payment_date BETWEEN :d1 AND :d2
        """,
        **p,
    )
    out["paid"] = dec(paid[0][0])
    legacy = run(
        session,
        """
        SELECT coalesce(sum(l.net_payable), 0)
          FROM salonos.payroll_lines l
          JOIN salonos.payroll_runs r ON r.organization_id = l.organization_id AND r.id = l.run_id
         WHERE l.organization_id = :o AND l.status = 'included' AND r.paid_before_payment_records
           AND r.branch_id = ANY(CAST(:b AS uuid[])) AND r.period_start BETWEEN :d1 AND :d2
        """,
        **p,
    )
    out["legacy"] = dec(legacy[0][0])
    run_ids = list(
        session.scalars(
            select(PayrollRun.id).where(
                PayrollRun.organization_id == scope.organization_id,
                PayrollRun.branch_id.in_([b.id for b in scope.branches]),
                PayrollRun.status.in_(FINALIZED),
                PayrollRun.period_start.between(period.start, period.end),
            )
        )
    )
    state = money_state(session, scope.organization_id, run_ids)
    out["payable"] = sum((dec(x["payable"]) for x in state.values()), ZERO)
    out["outstanding"] = sum((dec(x["outstanding"]) for x in state.values()), ZERO)
    out["unfinalized"] = int(
        run(
            session,
            """
            SELECT count(*) FROM salonos.payroll_runs r
             WHERE r.organization_id = :o AND r.branch_id = ANY(CAST(:b AS uuid[]))
               AND r.status IN ('DRAFT', 'REVIEWED', 'APPROVED') AND r.period_start BETWEEN :d1 AND :d2
            """,
            **p,
        )[0][0]
    )
    return out


def profitability(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    """Operating margin (management estimate). Needs report.financial, expense.read and payroll.read per branch."""
    base = financial_scope(session, ctx, org, branches)
    exp_scope = sub_scope(session, ctx, org, Perm.EXPENSE_READ, base)
    pay_scope = sub_scope(session, ctx, org, Perm.PAYROLL_READ, base)
    both = {b.id for b in exp_scope.branches} & {b.id for b in pay_scope.branches}
    scope = ReportScope(
        org,
        tuple(b for b in base.branches if b.id in both),
        base.excluded,
    )
    completeness: list[Completeness] = []
    hidden = [b.name for b in base.branches if b.id not in both]
    if hidden:
        completeness.append(
            warn(
                "margin_permissions",
                "The margin needs revenue, expense and payroll access for a branch; not shown for: "
                + ", ".join(hidden),
            )
        )
    stock_scope = sub_scope(session, ctx, org, Perm.INVENTORY_REPORT, scope, need_timezone=True)
    cur = billing_totals(session, scope, period)
    operating, pending, by_category, detail = _expenses(session, scope, period)
    pay = _payroll(session, scope, period)
    usage = stockcost.usage_cost(session, stock_scope, period)
    stock_ids = {b.id for b in stock_scope.branches}
    names = scope.names()
    rows: list[dict[str, str | None]] = []
    total_margin = ZERO
    sums = {"rev": ZERO, "stock": ZERO, "payroll": ZERO, "exp": ZERO}
    payroll_cost = cast("dict[uuid.UUID, Decimal]", pay["cost"])
    for branch in scope.branches:
        b = branch.id
        rev = cur["net_revenue"].get(b, ZERO)
        stock = usage.cost_by_branch.get(b, ZERO)
        payroll = payroll_cost.get(b, ZERO)
        exp = operating.get(b, ZERO)
        margin = rev - stock - payroll - exp
        total_margin += margin
        for k, v in (("rev", rev), ("stock", stock), ("payroll", payroll), ("exp", exp)):
            sums[k] += v
        rows.append(
            {
                "branch": names[b],
                "net_revenue_ex_gst": money(rev),
                "stock_cost": money(stock),
                "payroll_cost": money(payroll),
                "operating_expenses": money(exp),
                "margin": money(margin),
                "stock_cost_included": "yes" if b in stock_ids else "no (no inventory access)",
            }
        )
    completeness += [
        warn(
            "not_audited",
            "Operating margin (management estimate) is NOT audited profit and is not net profit.",
        ),
        warn(
            "uncosted_stock",
            "Direct stock cost covers costed products only. "
            f"{usage.uncosted_products} product(s) used or sold in the period have no cost and are not valued; "
            f"{usage.partial_products} product(s) are valued on part of their receipts."
            + ("" if stock_ids else " No stock cost is included (no inventory report access)."),
        ),
        warn(
            "employer_costs",
            "Employer-side payroll costs (contributions, bonuses, incentives) are not in the data.",
        ),
        warn("no_overhead", "No head-office or shared overhead is allocated between branches."),
        warn(
            "unmodelled",
            "GST payable and input credit, depreciation, interest, taxes, owner drawings and payment-gateway fees "
            "are not modelled.",
        ),
        warn(
            "pending_items",
            f"Not included: {money(pending)} of expenses awaiting approval and {pay['unfinalized']} payroll run(s) "
            "not yet finalized in this period.",
        ),
        info(
            "refund_estimate",
            "Revenue is reduced by the refund GST estimate (pro rata per refund row).",
        ),
    ]
    stock_like = [
        (c, a) for c, a, s in detail if c in STOCK_LIKE_CATEGORIES and s in ("VERIFIED", "PAID")
    ]
    if stock_like:
        listed = "; ".join(f"{c}: {money(a)}" for c, a in stock_like)
        completeness.append(
            warn(
                "stock_purchase_expenses",
                f"Approved or paid expenses exist in stock-like categories ({listed}). If these purchases are also "
                "recorded as stock receipts, their cost may be counted twice. Nothing was excluded or reclassified.",
            )
        )
    metrics = [
        metric(
            "net_revenue_ex_gst",
            money(sums["rev"]),
            basis="billed less refund reversal (estimate)",
            estimate=True,
        ),
        metric("stock_cost", money(sums["stock"]), basis="costed products only"),
        metric("payroll_cost", money(sums["payroll"]), basis="accrual, finalized runs"),
        metric(
            "expenses_operating", money(sum(operating.values(), ZERO)), basis="verified and paid"
        ),
        metric("expenses_pending", money(pending), basis="awaiting approval, not included"),
        metric(
            "operating_margin",
            money(total_margin) if not scope.empty else None,
            basis="management estimate",
            estimate=True,
            note="Not audited profit.",
        ),
        metric("payroll_paid", money(pay["paid"]), basis="cash, dated payments"),
        metric("payroll_outstanding", money(pay["outstanding"]), basis="finalized runs"),
        metric(
            "payroll_legacy_settled",
            money(pay["legacy"]),
            basis="Legacy settled",
            note="Legacy settled",
        ),
    ]
    tables = [
        table(
            "margin_by_branch",
            "Operating margin (management estimate) by branch",
            [
                col("branch", "Branch"),
                col("net_revenue_ex_gst", "Net revenue ex-GST", "money"),
                col("stock_cost", "Direct stock cost", "money"),
                col("payroll_cost", "Payroll cost", "money"),
                col("operating_expenses", "Operating expenses", "money"),
                col("margin", "Operating margin (management estimate)", "money"),
                col("stock_cost_included", "Stock cost included"),
            ],
            rows,
            chart="bar",
            x="branch",
            series=["net_revenue_ex_gst", "margin"],
        ),
        table(
            "expenses_by_category",
            "Operating expenses by category (verified and paid)",
            [col("category", "Category"), col("amount", "Amount", "money")],
            [
                {"category": c, "amount": money(a)}
                for c, a in sorted(by_category.items(), key=lambda kv: -kv[1])
            ],
            chart="bar",
            x="category",
            series=["amount"],
        ),
    ]
    return envelope(
        report="financial.profitability",
        title="Operating margin (management estimate)",
        basis="Mixed bases, each stated; not audited profit",
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=completeness,
        keys=["operating_margin", "stock_cost", "payroll_cost"],
    )


def materials_margin(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    """Branch revenue less the cost of materials used. It reads NO payroll and NO expense data, so a Manager may see it.

    Needs report.financial (revenue) and inventory.report (stock cost) per branch; a branch lacking either is listed as hidden,
    never shown with a partial number."""
    base = financial_scope(session, ctx, org, branches)
    stock_scope = sub_scope(session, ctx, org, Perm.INVENTORY_REPORT, base, need_timezone=True)
    shown = {b.id for b in stock_scope.branches}
    scope = ReportScope(org, tuple(b for b in base.branches if b.id in shown), base.excluded)
    completeness: list[Completeness] = []
    hidden = [b.name for b in base.branches if b.id not in shown]
    if hidden:
        completeness.append(
            warn(
                "materials_permissions",
                "The materials margin needs revenue and inventory report access for a branch; not shown for: "
                + ", ".join(hidden),
            )
        )
    cur = billing_totals(session, scope, period)
    usage = stockcost.usage_cost(session, stock_scope, period)
    names = scope.names()
    rows: list[dict[str, str | None]] = []
    sums = {"rev": ZERO, "stock": ZERO}
    for branch in scope.branches:
        b = branch.id
        rev = cur["net_revenue"].get(b, ZERO)
        stock = usage.cost_by_branch.get(b, ZERO)
        sums["rev"] += rev
        sums["stock"] += stock
        rows.append(
            {
                "branch": names[b],
                "net_revenue_ex_gst": money(rev),
                "material_cost": money(stock),
                "materials_margin": money(rev - stock),
            }
        )
    completeness += [
        warn(
            "not_profit",
            "This is revenue less the cost of materials only. It is NOT profit: staff pay, expenses and overhead are not in it.",
        ),
        warn(
            "uncosted_stock",
            "Material cost covers costed products only. "
            f"{usage.uncosted_products} product(s) used or sold in the period have no cost and are not valued; "
            f"{usage.partial_products} product(s) are valued on part of their receipts.",
        ),
        info(
            "refund_estimate",
            "Revenue is reduced by the refund GST estimate (pro rata per refund row).",
        ),
    ]
    metrics = [
        metric(
            "net_revenue_ex_gst",
            money(sums["rev"]),
            basis="billed less refund reversal (estimate)",
            estimate=True,
        ),
        metric("stock_cost", money(sums["stock"]), basis="costed products only"),
        metric(
            "materials_margin",
            money(sums["rev"] - sums["stock"]) if not scope.empty else None,
            basis="revenue less material cost",
            estimate=True,
            note="Not profit.",
        ),
    ]
    tables = [
        table(
            "materials_margin_by_branch",
            "Revenue and material cost by branch",
            [
                col("branch", "Branch"),
                col("net_revenue_ex_gst", "Net revenue ex-GST", "money"),
                col("material_cost", "Material cost", "money"),
                col("materials_margin", "Revenue less material cost", "money"),
            ],
            rows,
            chart="bar",
            x="branch",
            series=["net_revenue_ex_gst", "materials_margin"],
        ),
    ]
    return envelope(
        report="financial.materials_margin",
        title="Revenue less material cost",
        basis="Billed revenue and costed stock usage; not profit",
        period=period,
        scope=scope,
        metrics=metrics,
        tables=tables,
        completeness=completeness,
        keys=["materials_margin", "net_revenue_ex_gst", "stock_cost"],
    )


__all__ = [
    "billing_totals",
    "cancellations",
    "financial_scope",
    "materials_margin",
    "payments",
    "profitability",
    "receivables",
    "revenue_by_service",
    "summary",
    "tax",
]


def expense_stats_by_category(
    session: Session, scope: ReportScope, period: Period
) -> dict[str, tuple[Decimal, int]]:
    """Operating expenses (verified and paid) per category: (amount, number of expenses)."""
    if scope.empty:
        return {}
    return {
        r[0]: (dec(r[1]), int(r[2]))
        for r in run(
            session,
            """
            SELECT c.name, coalesce(sum(e.amount), 0), count(*)
              FROM salonos.expenses e
              JOIN salonos.expense_categories c ON c.organization_id = e.organization_id AND c.id = e.category_id
             WHERE e.organization_id = :o AND e.branch_id = ANY(CAST(:b AS uuid[]))
               AND e.expense_date BETWEEN :d1 AND :d2 AND e.status IN ('VERIFIED', 'PAID')
             GROUP BY c.name
            """,
            **params_for(scope, period),
        )
    }

"""Inventory reports (Stage 10.4): partial stock value, consumption, wastage, damage, expiry write-offs, reorder list.

Owner decisions: stock is valued at the weighted average cost of COSTED goods receipts; an uncosted product is listed
and never valued at zero silently. A reversal counts on its ORIGINAL movement's type and date, so a reversed
movement nets to zero and is never counted twice. No reorder quantity and no expiry-alert window is invented: only the
below-minimum list and the batches already past their expiry date are reported.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.schemas.reports import Completeness, ReportResult
from app.services.reporting import stockcost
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
    run,
    table,
    warn,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope, resolve_scope

BASIS = "Stock ledger by movement date in each branch's local business date; reversals net against their original"
CONSUMED_TYPES = ("consumption", "outward")
LOSS_TYPES = ("wastage", "damage", "expiry_writeoff")


def inventory_scope(
    session: Session, ctx: AuthContext, org: uuid.UUID, branches: Sequence[uuid.UUID] | None
) -> ReportScope:
    return resolve_scope(session, ctx, org, Perm.INVENTORY_REPORT, branches)


def _movements(
    session: Session, scope: ReportScope, period: Period
) -> list[tuple[uuid.UUID, uuid.UUID, str, str, str, str, Decimal, int]]:
    """(branch, product, name, unit, effective type, month, net signed units, movement count)."""
    if scope.empty:
        return []
    rows = run(
        session,
        """
        SELECT m.branch_id, m.product_id, p.name, p.base_unit,
               coalesce(o.movement_type, m.movement_type),
               to_char(date_trunc('month', (coalesce(o.occurred_at, m.occurred_at) AT TIME ZONE br.timezone)), 'YYYY-MM'),
               coalesce(sum(m.quantity), 0),
               count(*) FILTER (WHERE m.movement_type <> 'reversal')
          FROM salonos.stock_movements m
          LEFT JOIN salonos.stock_movements o ON o.id = m.reverses_movement_id
          JOIN salonos.branches br ON br.id = m.branch_id
          JOIN salonos.products p ON p.organization_id = m.organization_id AND p.id = m.product_id
         WHERE m.organization_id = :o AND m.branch_id = ANY(CAST(:b AS uuid[]))
           AND (coalesce(o.occurred_at, m.occurred_at) AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2
           AND m.occurred_at >= :t1 AND (m.occurred_at < :t2 OR m.reverses_movement_id IS NOT NULL)
         GROUP BY 1, 2, 3, 4, 5, 6
        """,
        **params_for(scope, period),
    )
    return [(r[0], r[1], r[2], r[3], r[4], r[5], dec(r[6]), int(r[7])) for r in rows]


def _value(
    units: Decimal, product_id: uuid.UUID, costs: dict[uuid.UUID, stockcost.ProductCost]
) -> Decimal | None:
    pc = costs.get(product_id)
    if pc is None or pc.per_base_unit is None:
        return None
    return units * pc.per_base_unit


def _stock_levels(
    session: Session, scope: ReportScope
) -> list[tuple[uuid.UUID, uuid.UUID, str, str, Decimal, Decimal | None, str | None]]:
    if scope.empty:
        return []
    rows = run(
        session,
        """
        SELECT sl.branch_id, sl.product_id, p.name, p.base_unit, sl.quantity, bs.min_stock, su.name
          FROM salonos.stock_levels sl
          JOIN salonos.products p ON p.organization_id = sl.organization_id AND p.id = sl.product_id
          LEFT JOIN salonos.branch_stock_settings bs
                 ON bs.organization_id = sl.organization_id AND bs.branch_id = sl.branch_id
                AND bs.product_id = sl.product_id
          LEFT JOIN salonos.product_inventory_profiles pr
                 ON pr.organization_id = sl.organization_id AND pr.product_id = sl.product_id
          LEFT JOIN salonos.suppliers su
                 ON su.organization_id = pr.organization_id AND su.id = pr.default_supplier_id
         WHERE sl.organization_id = :o AND sl.branch_id = ANY(CAST(:b AS uuid[]))
        """,
        o=scope.organization_id,
        b=scope.ids,
    )
    return [
        (r[0], r[1], r[2], r[3], dec(r[4]), None if r[5] is None else dec(r[5]), r[6]) for r in rows
    ]


def summary(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = inventory_scope(session, ctx, org, branches)
    costs = stockcost.average_costs(session, org)
    levels = _stock_levels(session, scope)
    names = scope.names()
    per_branch: dict[uuid.UUID, dict[str, Decimal | int]] = defaultdict(
        lambda: {"value": ZERO, "full": 0, "partial": 0, "uncosted": 0, "low": 0}
    )
    for branch_id, product_id, _name, _unit, qty, minimum, _supplier in levels:
        row = per_branch[branch_id]
        if minimum is not None and qty <= minimum:
            row["low"] = int(row["low"]) + 1
        if qty <= 0:
            continue
        pc = costs.get(product_id)
        if pc is None or pc.per_base_unit is None:
            row["uncosted"] = int(row["uncosted"]) + 1
            continue
        key = "full" if pc.coverage == "full" else "partial"
        row[key] = int(row[key]) + 1
        row["value"] = dec(row["value"]) + qty * pc.per_base_unit
    expired: dict[uuid.UUID, int] = {}
    if not scope.empty:
        for branch_id, n in run(
            session,
            """
            SELECT x.branch_id, count(*) FROM (
                SELECT b.id, b.branch_id, coalesce(sum(m.quantity), 0) AS q
                  FROM salonos.stock_batches b
                  JOIN salonos.branches br ON br.id = b.branch_id
                  LEFT JOIN salonos.stock_movements m ON m.organization_id = b.organization_id AND m.batch_id = b.id
                 WHERE b.organization_id = :o AND b.branch_id = ANY(CAST(:b AS uuid[]))
                   AND b.expiry_date < (now() AT TIME ZONE br.timezone)::date
                 GROUP BY b.id, b.branch_id) x
             WHERE x.q > 0 GROUP BY x.branch_id
            """,
            o=org,
            b=scope.ids,
        ):
            expired[branch_id] = int(n)
    rows = []
    for branch in scope.branches:
        d = per_branch.get(branch.id)
        rows.append(
            {
                "branch": names[branch.id],
                "value": money(d["value"] if d else ZERO),
                "fully_costed": count(d["full"] if d else 0),
                "partially_costed": count(d["partial"] if d else 0),
                "uncosted": count(d["uncosted"] if d else 0),
                "below_minimum": count(d["low"] if d else 0),
                "expired_not_written_off": count(expired.get(branch.id, 0)),
            }
        )
    total_value = sum((dec(r["value"]) for r in rows), ZERO)
    uncosted = sum(int(r["uncosted"] or 0) for r in rows)
    partial = sum(int(r["partially_costed"] or 0) for r in rows)
    completeness: list[Completeness] = [
        info(
            "cost_reading",
            "A goods-receipt unit cost is read as the price per entered unit; the cost per base unit is the "
            "weighted average of the costed receipts.",
        )
    ]
    if uncosted or partial:
        completeness.append(
            warn(
                "stock_value_partial",
                f"Stock value is partial: {uncosted} product(s) with stock have no cost and are not valued; "
                f"{partial} product(s) are valued on part of their receipts.",
            )
        )
    movement_rows = _movements(session, scope, period)
    trend: dict[tuple[str, str], list[object]] = {}
    for _b, product_id, _n, _u, mtype, month, units, n in movement_rows:
        entry = trend.setdefault((month, mtype), [0, ZERO])
        entry[0] = int(str(entry[0])) + n
        value = _value(abs(units), product_id, costs)
        if value is not None:
            entry[1] = dec(entry[1]) + value
    return envelope(
        report="inventory.summary",
        title="Inventory",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[
            metric("stock_value", money(total_value), basis="partial, costed products only"),
            metric(
                "below_minimum", count(sum(int(r["below_minimum"] or 0) for r in rows)), "count"
            ),
            metric("expired_not_written_off", count(sum(expired.values())), "count"),
        ],
        tables=[
            table(
                "stock_by_branch",
                "Stock value and coverage by branch",
                [
                    col("branch", "Branch"),
                    col("value", "Stock value (partial)", "money"),
                    col("fully_costed", "Fully costed products", "count"),
                    col("partially_costed", "Partially costed", "count"),
                    col("uncosted", "Uncosted", "count"),
                    col("below_minimum", "Below minimum", "count"),
                    col("expired_not_written_off", "Expired, not written off", "count"),
                ],
                rows,
                chart="bar",
                x="branch",
                series=["value"],
            ),
            table(
                "movement_trend",
                "Stock movements by type and month",
                [
                    col("month", "Month"),
                    col("type", "Movement type"),
                    col("movements", "Movements", "count"),
                    col("value", "Costed value", "money"),
                ],
                [
                    {"month": m, "type": t, "movements": count(v[0]), "value": money(v[1])}
                    for (m, t), v in sorted(trend.items())
                ],
                note="Costed value covers costed products only; quantities of different products are not added.",
            ),
        ],
        completeness=completeness,
        keys=["movement_by_type", "product_movers"],
    )


def consumption(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = inventory_scope(session, ctx, org, branches)
    costs = stockcost.average_costs(session, org)
    agg: dict[tuple[uuid.UUID, str, str], dict[str, Decimal]] = {}
    for _b, product_id, name, unit, mtype, _month, units, _n in _movements(session, scope, period):
        entry = agg.setdefault((product_id, name, unit), {"consumed": ZERO, "sold": ZERO})
        if mtype in CONSUMED_TYPES:
            entry["consumed"] += -units
        elif mtype == "sale":
            entry["sold"] += -units
    rows = []
    total_value, uncosted = ZERO, 0
    for (product_id, name, unit), v in sorted(
        agg.items(), key=lambda kv: -(kv[1]["consumed"] + kv[1]["sold"])
    ):
        if v["consumed"] == 0 and v["sold"] == 0:
            continue
        value = _value(v["consumed"] + v["sold"], product_id, costs)
        if value is None:
            uncosted += 1
        else:
            total_value += value
        rows.append(
            {
                "product": name,
                "unit": unit,
                "consumed": number(v["consumed"], 3),
                "sold": number(v["sold"], 3),
                "value": money(value) if value is not None else None,
            }
        )
    completeness = [
        info(
            "confirmed_only",
            "Only confirmed consumptions are in the ledger; services never confirmed show no usage.",
        )
    ]
    if uncosted:
        completeness.append(
            warn("uncosted_usage", f"{uncosted} product(s) used have no cost and are not valued.")
        )
    return envelope(
        report="inventory.consumption",
        title="Stock consumption and movers",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[metric("stock_consumption", money(total_value), basis="costed products only")],
        tables=[
            table(
                "products",
                "Consumed and sold by product (net of reversals)",
                [
                    col("product", "Product"),
                    col("unit", "Unit"),
                    col("consumed", "Consumed", "number"),
                    col("sold", "Sold", "number"),
                    col("value", "Costed value", "money"),
                ],
                rows[:200],
                note="Top 200 products by quantity. Units differ between products; quantities are not added.",
                chart="bar",
                x="product",
                series=["consumed"],
            )
        ],
        completeness=completeness,
        keys=["product_movers"],
    )


def wastage(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = inventory_scope(session, ctx, org, branches)
    costs = stockcost.average_costs(session, org)
    agg: dict[tuple[uuid.UUID, str, str], dict[str, Decimal]] = {}
    totals = {t: ZERO for t in LOSS_TYPES}
    uncosted: set[uuid.UUID] = set()
    for _b, product_id, name, unit, mtype, _month, units, _n in _movements(session, scope, period):
        if mtype not in LOSS_TYPES:
            continue
        entry = agg.setdefault((product_id, name, unit), {t: ZERO for t in LOSS_TYPES})
        entry[mtype] += -units
        value = _value(-units, product_id, costs)
        if value is None:
            if units != 0:
                uncosted.add(product_id)
        else:
            totals[mtype] += value
    rows = [
        {
            "product": n,
            "unit": u,
            "wastage": number(v["wastage"], 3),
            "damage": number(v["damage"], 3),
            "expiry_writeoff": number(v["expiry_writeoff"], 3),
        }
        for (_p, n, u), v in sorted(agg.items(), key=lambda kv: kv[0][1])
    ]
    completeness = [
        info(
            "no_expiry_window", "No 'expiring soon' window is applied: it has not been configured."
        )
    ]
    if uncosted:
        completeness.append(
            warn(
                "uncosted_loss", f"{len(uncosted)} product(s) lost have no cost and are not valued."
            )
        )
    return envelope(
        report="inventory.wastage",
        title="Wastage, damage and expiry write-offs",
        basis=BASIS,
        period=period,
        scope=scope,
        metrics=[
            metric("wastage", money(totals["wastage"]), basis="costed products only"),
            metric("damage", money(totals["damage"]), basis="costed products only"),
            metric(
                "expiry_writeoff", money(totals["expiry_writeoff"]), basis="costed products only"
            ),
        ],
        tables=[
            table(
                "losses",
                "Units lost by product (net of reversals)",
                [
                    col("product", "Product"),
                    col("unit", "Unit"),
                    col("wastage", "Wastage", "number"),
                    col("damage", "Damage", "number"),
                    col("expiry_writeoff", "Expiry write-off", "number"),
                ],
                rows,
            )
        ],
        completeness=completeness,
        keys=[],
    )


def reorder(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> ReportResult:
    scope = inventory_scope(session, ctx, org, branches)
    names = scope.names()
    rows = [
        {
            "branch": names[b],
            "product": name,
            "unit": unit,
            "quantity": number(qty, 3),
            "minimum": number(minimum, 3),
            "supplier": supplier,
            "negative": "yes" if qty < 0 else "no",
        }
        for b, _p, name, unit, qty, minimum, supplier in sorted(
            _stock_levels(session, scope), key=lambda r: (names[r[0]], r[2])
        )
        if minimum is not None and qty <= minimum
    ]
    return envelope(
        report="inventory.reorder",
        title="Below-minimum stock",
        basis="Stock on hand now against the branch minimum",
        period=period,
        scope=scope,
        metrics=[metric("below_minimum", count(len(rows)), "count")],
        tables=[
            table(
                "below_minimum",
                "Products at or below the minimum",
                [
                    col("branch", "Branch"),
                    col("product", "Product"),
                    col("unit", "Unit"),
                    col("quantity", "On hand", "number"),
                    col("minimum", "Minimum", "number"),
                    col("supplier", "Default supplier"),
                    col("negative", "Negative stock"),
                ],
                rows,
            )
        ],
        completeness=[
            info(
                "no_quantities",
                "No order quantity is suggested: no par levels or lead times exist.",
            )
        ],
        keys=[],
    )

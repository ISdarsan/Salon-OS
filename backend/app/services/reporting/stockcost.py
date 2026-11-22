"""Stock costing for reports: weighted average cost of COSTED goods receipts, per base unit.

Owner decision (D9): stock is valued at the weighted average cost of the costed goods receipts. A product that never
had a cost entered is `none` (never valued at zero silently); a product with both costed and uncosted receipt lines is
`partial` (valued on its costed lines only, and flagged). The unit cost of a receipt line is read as the price per
entered unit, so the line cost is quantity x unit_cost and the cost per base unit is the sum of line costs divided by
the sum of base quantities of the costed lines.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy.orm import Session

from app.services.reporting.common import dec, run, utc_bounds
from app.services.reporting.periods import Period
from app.services.reporting.scope import ReportScope

Coverage = Literal["full", "partial", "none"]


@dataclass(frozen=True)
class ProductCost:
    per_base_unit: Decimal | None
    coverage: Coverage


def average_costs(session: Session, org: uuid.UUID) -> dict[uuid.UUID, ProductCost]:
    """Cost per base unit and coverage for every product with goods receipts visible to the caller."""
    rows = run(
        session,
        """
        SELECT g.product_id,
               coalesce(sum(g.quantity * g.unit_cost) FILTER (WHERE g.unit_cost IS NOT NULL), 0),
               coalesce(sum(g.base_quantity) FILTER (WHERE g.unit_cost IS NOT NULL), 0),
               count(*), count(*) FILTER (WHERE g.unit_cost IS NOT NULL)
          FROM salonos.goods_receipt_lines g
         WHERE g.organization_id = :o
         GROUP BY g.product_id
        """,
        o=org,
    )
    out: dict[uuid.UUID, ProductCost] = {}
    for product_id, cost, base, lines, costed in rows:
        if costed == 0 or dec(base) == 0:
            out[product_id] = ProductCost(None, "none")
        else:
            out[product_id] = ProductCost(
                dec(cost) / dec(base), "full" if costed == lines else "partial"
            )
    return out


@dataclass(frozen=True)
class UsageCost:
    cost_by_branch: dict[uuid.UUID, Decimal]
    uncosted_products: int  # products used or sold in the period that have no cost
    partial_products: int  # products valued on part of their receipts only


def usage_cost(session: Session, scope: ReportScope, period: Period) -> UsageCost:
    """Cost of consumption and sale movements in the period (net of reversals), valued at weighted average cost.

    A reversal counts on its ORIGINAL movement's date and type, so a reversed consumption nets to zero.
    """
    if scope.empty:
        return UsageCost({}, 0, 0)
    costs = average_costs(session, scope.organization_id)
    rows = run(
        session,
        """
        SELECT m.branch_id, m.product_id, -coalesce(sum(m.quantity), 0)
          FROM salonos.stock_movements m
          LEFT JOIN salonos.stock_movements o ON o.id = m.reverses_movement_id
          JOIN salonos.branches br ON br.id = m.branch_id
         WHERE m.organization_id = :o AND m.branch_id = ANY(CAST(:b AS uuid[]))
           AND coalesce(o.movement_type, m.movement_type) IN ('consumption', 'sale')
           AND (coalesce(o.occurred_at, m.occurred_at) AT TIME ZONE br.timezone)::date BETWEEN :d1 AND :d2
           AND m.occurred_at >= :t1 AND (m.occurred_at < :t2 OR m.reverses_movement_id IS NOT NULL)
         GROUP BY m.branch_id, m.product_id
        """,
        o=scope.organization_id,
        b=scope.ids,
        d1=period.start,
        d2=period.end,
        t1=utc_bounds(period.start, period.end)[0],
        t2=utc_bounds(period.start, period.end)[1],
    )
    by_branch: dict[uuid.UUID, Decimal] = {}
    uncosted: set[uuid.UUID] = set()
    partial: set[uuid.UUID] = set()
    for branch_id, product_id, units in rows:
        pc = costs.get(product_id)
        if pc is None or pc.per_base_unit is None:
            if dec(units) != 0:
                uncosted.add(product_id)
            continue
        if pc.coverage == "partial":
            partial.add(product_id)
        by_branch[branch_id] = by_branch.get(branch_id, Decimal(0)) + dec(units) * pc.per_base_unit
    return UsageCost(by_branch, len(uncosted), len(partial))

"""Inventory Agent: reads ONE branch's stock, flags low / unusual stock and proposes a reorder REVIEW.

It never changes stock, creates a purchase order or reorders anything. It does not invent a reorder quantity: the
repository holds no supplier lead time and no consumption-based target, so a quantity is always left to the human.
Thresholds are the owner's existing `branch_stock_settings.min_stock`; a product without one is reported as
"no threshold" rather than judged against a guess. (This agent is unrelated to the Phase 11 shelf-detector prototype.)
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select

from app.core.permissions import Perm
from app.models import StockMovement
from app.services import inventory_service
from app.services.agents.business.case_support import CASE_TOOL_KEY, propose_for_case
from app.services.agents.business.common import (
    MAX_ITEMS,
    AgentReport,
    Confidence,
    Freshness,
    ItemAnalysis,
    Limitation,
    Strict,
    dec,
    limit_items,
    now,
    tool_or_limitation,
)
from app.services.agents.business.llm_step import (
    Candidate,
    Reasoned,
    ToolSelection,
    attach_and_order,
    plan_tools,
    reason,
)
from app.services.agents.registry import (
    ActionSpec,
    AgentDefinition,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime

KEY = "inventory"
USAGE_TYPES = ("consumption", "sale", "wastage", "damage", "expiry_writeoff")
MIN_MOVEMENT_DAYS = (
    14  # fewer days of history than this is too little to call a usage rate reliable
)
MIN_MOVEMENTS = 5
MAX_PRODUCTS = 300


# ----------------------------------------------------------------------------------------------- tools (read only)
def stock_snapshot(call: ToolInvocation) -> dict[str, Any]:
    rows, total = inventory_service.list_levels(
        call.session,
        call.organization_id,
        branch_id=call.branch_id,
        include_zero=True,
        limit=MAX_PRODUCTS,
        offset=0,
    )
    return {
        "as_of": now().isoformat(),
        "total_products": total,
        "truncated": total > len(rows),
        "products": [
            {
                "product_id": str(r.product_id),
                "name": r.product_name,
                "unit": r.base_unit,
                "quantity": str(r.quantity),
                "min_stock": None if r.min_stock is None else str(r.min_stock),
                "is_available": r.is_available,
                "is_low": r.is_low,
                "is_negative": r.is_negative,
                "expired_quantity": str(r.expired_quantity),
            }
            for r in rows
            if r.is_available
        ],
    }


def movement_summary(call: ToolInvocation) -> dict[str, Any]:
    days = int(call.arguments.get("window_days", 30))
    days = max(1, min(days, 90))
    since = now() - timedelta(days=days)
    usage = func.coalesce(
        func.sum(-StockMovement.quantity).filter(StockMovement.movement_type.in_(USAGE_TYPES)), 0
    )
    received = func.coalesce(
        func.sum(StockMovement.quantity).filter(StockMovement.movement_type == "inward"), 0
    )
    adjust_n = func.count().filter(StockMovement.movement_type.in_(("adjustment", "reversal")))
    wastage = func.coalesce(
        func.sum(-StockMovement.quantity).filter(
            StockMovement.movement_type.in_(("wastage", "damage", "expiry_writeoff"))
        ),
        0,
    )
    first = func.min(StockMovement.occurred_at)
    rows = call.session.execute(
        select(
            StockMovement.product_id,
            usage,
            received,
            adjust_n,
            wastage,
            func.count(),
            first,
        )
        .where(
            StockMovement.organization_id == call.organization_id,
            StockMovement.branch_id == call.branch_id,
            StockMovement.occurred_at >= since,
        )
        .group_by(StockMovement.product_id)
        .limit(MAX_PRODUCTS)
    ).all()
    return {
        "window_days": days,
        "window_start": since.isoformat(),
        "products": [
            {
                "product_id": str(r[0]),
                "usage": str(Decimal(r[1])),
                "received": str(Decimal(r[2])),
                "adjustments": int(r[3]),
                "wastage": str(Decimal(r[4])),
                "movements": int(r[5]),
                "first_movement_at": r[6].isoformat() if r[6] else None,
            }
            for r in rows
        ],
    }


TOOLS = (
    ToolDefinition(
        "inventory.stock_snapshot",
        "Current stock levels and thresholds for the run's branch (read-only).",
        Perm.INVENTORY_READ,
        stock_snapshot,
    ),
    ToolDefinition(
        "inventory.movement_summary",
        "Aggregated stock movements for the run's branch over a window (read-only).",
        Perm.INVENTORY_READ,
        movement_summary,
    ),
)


# ----------------------------------------------------------------------------------------------- models
class InventoryInput(Strict):
    case_id: uuid.UUID | None = None  # set when the run belongs to a scenario case
    window_days: int = Field(default=30, ge=7, le=90)
    include_unusual_stock: bool = True
    question: str | None = Field(default=None, max_length=300)


Recommendation = Literal[
    "review_reorder", "set_threshold", "investigate_discrepancy", "review_expired_stock"
]


class InventoryItem(Strict):
    product_id: str
    product_name: str
    branch_id: str
    current_stock: str
    unit: str
    threshold: str | None
    recommendation: Recommendation
    evidence: list[str]
    confidence: Confidence
    uncertainty: str | None = None
    supporting_data: dict[str, Any] = Field(default_factory=dict)
    proposed_next_action: str
    analysis: ItemAnalysis | None = (
        None  # the model's validated judgement (priority, why, uncertainty)
    )


class InventoryOutput(AgentReport):
    agent: str = KEY
    products_examined: int
    low_stock: list[InventoryItem]
    unusual_stock: list[InventoryItem]
    no_threshold_count: int
    truncated: bool = False
    proposal_ids: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- handler
def _usage_rate(move: dict[str, Any] | None, window_days: int) -> tuple[str | None, str]:
    """(units per day or None, why). Only claimed when there is enough history to be reliable."""
    if move is None:
        return None, "No stock movements were recorded in the window."
    if move["movements"] < MIN_MOVEMENTS or window_days < MIN_MOVEMENT_DAYS:
        return None, "Too few movements to estimate a usage rate reliably."
    used = dec(move["usage"]) or Decimal(0)
    if used <= 0:
        return None, "No usage was recorded in the window."
    return str((used / window_days).quantize(Decimal("0.001"))), "Based on recorded usage."


ORDER_QUANTITY = re.compile(
    r"\b(re-?order|order|buy|purchase|stock up)\w*\s+(?:about\s+|around\s+|at least\s+|up to\s+)?\d",
    re.I,
)
ROLE = "Inventory Agent"
DEFAULT_TASK = "Review this branch's stock and decide which products a person should look at first."


def _severity(item: InventoryItem) -> tuple[int, float]:
    """Most urgent first: code decides which items the model reviews, so a long list cannot push out the worst."""
    if item.recommendation == "investigate_discrepancy" and item.confidence == "high":
        return (0, 0.0)
    days = item.supporting_data.get("estimated_days_of_stock")
    if item.recommendation == "review_reorder":
        return (1, float(days) if days is not None else 1e6)
    if item.recommendation == "review_expired_stock":
        return (2, 0.0)
    return (3, 0.0)


def _reason_about(
    rt: AgentRuntime,
    params: InventoryInput,
    tools: ToolSelection,
    low: list[InventoryItem],
    unusual: list[InventoryItem],
    products_examined: int,
    no_threshold: int,
) -> tuple[Reasoned, dict[int, str]]:
    items = sorted([*low, *unusual], key=_severity)
    refs = {f"c{i + 1}": item for i, item in enumerate(items)}
    candidates = [
        Candidate(
            ref=ref,
            kind=item.recommendation,
            facts={
                "product": item.product_name,
                "stock": item.current_stock,
                "unit": item.unit,
                "threshold": item.threshold,
                "usage_per_day": item.supporting_data.get("usage_per_day"),
                "est_days_of_stock": item.supporting_data.get("estimated_days_of_stock"),
                "movements_in_window": item.supporting_data.get("movements_in_window"),
                "code_finding": item.evidence[0],
            },
            baseline=item.evidence[0],
            code_confidence=item.confidence,
            can_propose=item.recommendation == "review_reorder",
        )
        for ref, item in refs.items()
    ]
    reasoned = reason(
        rt,
        role=ROLE,
        task=params.question or DEFAULT_TASK,
        context={
            "window_days": params.window_days,
            "products_examined": products_examined,
            "low_stock_total": len(low),
            "unusual_stock_total": len(unusual),
            "products_without_threshold": no_threshold,
            "no_supplier_lead_time_or_reorder_target_recorded": True,
        },
        candidates=candidates,
        sensitivity="none",
        extra_rules=(
            "You are an inventory analyst. NEVER suggest an order quantity, a supplier or a price: the data has "
            "none. Recommend only that a person with purchasing rights review it."
        ),
        forbidden=[ORDER_QUANTITY],
        tools=tools,
    )
    return reasoned, {id(item): ref for ref, item in refs.items()}


def run(rt: AgentRuntime) -> dict[str, Any]:
    params = rt.typed_params(InventoryInput)
    limitations: list[Limitation] = [
        Limitation(
            code="no_supplier_lead_time",
            message="Supplier lead times and reorder targets are not recorded, so no reorder quantity is suggested.",
        )
    ]
    # The MODEL decides which optional tools the question needs; the code always keeps the required one.
    tools = plan_tools(
        rt,
        role=ROLE,
        question=params.question,
        required={"inventory.stock_snapshot"},
        optional={
            "inventory.movement_summary": "stock movements (usage, receipts, adjustments) over the window; "
            "needed for usage rates and unusual adjustments"
        },
    )
    snapshot = tool_or_limitation(rt, "inventory.stock_snapshot", {}, limitations)
    movements_wanted = "inventory.movement_summary" in tools.selected
    movements = (
        tool_or_limitation(
            rt, "inventory.movement_summary", {"window_days": params.window_days}, limitations
        )
        if movements_wanted
        else None
    )
    if not movements_wanted:
        limitations.append(
            Limitation(
                code="movements_not_requested",
                message="Usage rates were not needed for this question, so no movement data was read.",
            )
        )
    read_at = now()
    freshness = Freshness(
        data_read_at=read_at,
        window_start=read_at - timedelta(days=params.window_days),
        window_end=read_at,
        note="Stock levels are as of the read time; movements cover the window.",
    )
    branch = str(rt.branch_id)
    if snapshot is None:
        return InventoryOutput(
            branch_id=branch,
            summary="Stock could not be read, so no inventory analysis was produced.",
            products_examined=0,
            low_stock=[],
            unusual_stock=[],
            no_threshold_count=0,
            limitations=limitations,
            freshness=freshness,
            status="no_data",
        ).model_dump(mode="json")

    by_product: dict[str, dict[str, Any]] = {
        m["product_id"]: m for m in (movements or {}).get("products", [])
    }
    if movements is None and movements_wanted:
        limitations.append(
            Limitation(code="no_movement_data", message="Usage analysis is unavailable.")
        )
    products: list[dict[str, Any]] = snapshot["products"]
    low: list[InventoryItem] = []
    unusual: list[InventoryItem] = []
    no_threshold = 0
    for p in products:
        move = by_product.get(p["product_id"])
        quantity = dec(p["quantity"]) or Decimal(0)
        threshold = p["min_stock"]
        rate, rate_note = _usage_rate(move, params.window_days)
        base: dict[str, Any] = {
            "product_id": p["product_id"],
            "product_name": p["name"],
            "branch_id": branch,
            "current_stock": p["quantity"],
            "unit": p["unit"],
            "threshold": threshold,
        }
        support: dict[str, Any] = {
            "usage_per_day": rate,
            "usage_note": rate_note,
            "movements_in_window": 0 if move is None else move["movements"],
        }
        if threshold is None:
            no_threshold += 1
        if p["is_low"]:
            days_left = None
            if rate is not None and (dec(rate) or Decimal(0)) > 0:
                days_left = str((quantity / Decimal(rate)).quantize(Decimal("0.1")))
                support["estimated_days_of_stock"] = days_left
            low.append(
                InventoryItem(
                    **base,
                    recommendation="review_reorder",
                    evidence=[
                        f"Current stock {p['quantity']} {p['unit']} is at or below the configured threshold {threshold}.",
                        *(
                            [f"At the recent usage rate this is about {days_left} days of stock."]
                            if days_left
                            else []
                        ),
                    ],
                    confidence="high" if rate is not None else "medium",
                    uncertainty=None
                    if rate is not None
                    else f"{rate_note} Only the threshold was used.",
                    supporting_data=support,
                    proposed_next_action="A person with purchasing rights should decide whether and how much to order.",
                )
            )
        if not params.include_unusual_stock:
            continue
        if p["is_negative"]:
            unusual.append(
                InventoryItem(
                    **base,
                    recommendation="investigate_discrepancy",
                    evidence=[
                        "The recorded quantity is negative, which a physical stock cannot be."
                    ],
                    confidence="high",
                    supporting_data=support,
                    proposed_next_action="Check recent movements and recount this product.",
                )
            )
        elif (dec(p["expired_quantity"]) or Decimal(0)) > 0:
            unusual.append(
                InventoryItem(
                    **base,
                    recommendation="review_expired_stock",
                    evidence=[
                        f"{p['expired_quantity']} {p['unit']} is in a batch past its expiry date."
                    ],
                    confidence="high",
                    supporting_data=support,
                    proposed_next_action="Review the expired batch for write-off by an authorized person.",
                )
            )
        elif move is not None and move["adjustments"] >= 3:
            unusual.append(
                InventoryItem(
                    **base,
                    recommendation="investigate_discrepancy",
                    evidence=[
                        f"{move['adjustments']} manual adjustments/reversals in {params.window_days} days."
                    ],
                    confidence="low",
                    uncertainty="Adjustments can be routine corrections; this is a prompt to look, not a finding.",
                    supporting_data=support,
                    proposed_next_action="Review the adjustment reasons for this product.",
                )
            )
    if no_threshold:
        limitations.append(
            Limitation(
                code="missing_thresholds",
                message=f"{no_threshold} product(s) have no minimum stock configured and cannot be judged low.",
            )
        )
    if snapshot.get("truncated"):
        limitations.append(
            Limitation(code="truncated", message="Only the first products were examined.")
        )
    low_out, low_cut = limit_items(low)
    unusual_out, unusual_cut = limit_items(unusual)
    reasoned, item_ref = _reason_about(
        rt, params, tools, low_out, unusual_out, len(products), no_threshold
    )
    proposal_ids: list[str] = list(propose_for_case(rt, params.case_id))
    for item in low_out:
        if item_ref.get(id(item)) not in reasoned.proposals:
            continue  # a proposal needs the model's validated judgement that a person should act
        proposal = rt.propose(
            "inventory.reorder_review",
            f"Review reorder of {item.product_name} (stock {item.current_stock} {item.unit}, threshold {item.threshold})",
            {
                "product_id": item.product_id,
                "current_stock": item.current_stock,
                "threshold": item.threshold,
                "quantity": None,  # deliberately empty: the agent does not invent quantities
            },
            dedupe_key=item.product_id,
        )
        proposal_ids.append(str(proposal.id))
    summary = reasoned.summary or (
        f"{len(low)} of {len(products)} products are at or below their threshold; "
        f"{len(unusual)} show unusual stock; {no_threshold} have no threshold."
    )
    limitations.extend(reasoned.limitations)
    return InventoryOutput(
        branch_id=branch,
        summary=summary,
        products_examined=len(products),
        low_stock=attach_and_order(low_out, item_ref, reasoned),
        unusual_stock=attach_and_order(unusual_out, item_ref, reasoned),
        no_threshold_count=no_threshold,
        truncated=low_cut or unusual_cut or len(low) + len(unusual) > 2 * MAX_ITEMS,
        limitations=limitations,
        freshness=freshness,
        status="partial" if (movements is None and movements_wanted) else "ok",
        proposal_ids=proposal_ids,
        reasoning=reasoned.meta,
    ).model_dump(mode="json")


AGENT = AgentDefinition(
    key=KEY,
    name="Inventory Agent",
    description=(
        "Reads this branch's stock and thresholds, flags low or unusual stock and proposes a reorder review. "
        "Read-only: it never changes stock or places orders."
    ),
    version="1.0.0",
    handler=run,
    allowed_tools=frozenset({t.key for t in TOOLS} | {CASE_TOOL_KEY}),
    data_permissions=(Perm.INVENTORY_READ,),
    input_model=InventoryInput,
    output_model=InventoryOutput,
    proposable_actions={
        "inventory.shelf_recount": ActionSpec(Perm.INVENTORY_ADJUST, "consequential"),
        "inventory.reorder_review": ActionSpec(Perm.INVENTORY_PURCHASE_CREATE, "consequential"),
    },
)

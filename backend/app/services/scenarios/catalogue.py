"""The five cross-agent scenarios (master section 5) as data: which agents are RELEVANT to each, and why.

Routing is a fixed table in code. An event never starts "all agents": only the agents listed for its scenario are called,
each for a stated reason that is stored on the step and shown to the person. The model never chooses the route.

S1 is coordinated by the Orchestrator agent, which starts the Inventory and Quality agents as its children (goal
`shelf_discrepancy`). The other scenarios call their two agents directly, one after the other.
"""

from __future__ import annotations

from typing import Final

# event kind -> scenario
EVENT_SCENARIO: Final[dict[str, str]] = {
    "shelf_discrepancy": "S1",
    "stylist_unavailable": "S2",
    "low_rating": "S3",
    "product_shortfall": "S4",
    "churn_at_risk": "S5",
}

# scenario -> ordered (agent key, why it is relevant)
ROUTES: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    "S1": (
        (
            "orchestrator",
            "coordinates the stock check (Inventory) and the cause check (Quality) of a shelf count below the ledger",
        ),
    ),
    "S2": (
        ("scheduling", "finds who can take the affected bookings"),
        ("customer_experience", "the affected customers must be told, with care"),
    ),
    "S3": (
        ("quality", "places the low rating among recent complaints and reviews"),
        ("customer_experience", "prepares the follow-up on the opened complaint"),
    ),
    "S4": (
        ("scheduling", "knows which coming bookings need the product"),
        ("inventory", "knows the stock and what a reorder involves"),
    ),
    "S5": (
        ("customer_experience", "knows the customers, their consent and their history"),
        ("scheduling", "knows which slots are really open"),
    ),
}

# scenario -> the agent whose run proposes the action (see agents/business/case_support.py)
PROPOSER_STEP: Final[dict[str, str]] = {
    "S1": "orchestrator",
    "S2": "scheduling",
    "S3": "customer_experience",
    "S4": "inventory",
    "S5": "customer_experience",
}

TITLES: Final[dict[str, str]] = {
    "S1": "Shelf count below the ledger",
    "S2": "Stylist away with bookings",
    "S3": "Low rating opened a complaint",
    "S4": "Coming bookings need more product than in stock",
    "S5": "Customers at risk of churn",
}


def step_input(scenario: str, agent_key: str, case_id: str) -> dict[str, object]:
    """The input a step's run receives. Only the proposer gets the case id (and so can propose)."""
    if agent_key == "orchestrator":
        return {"goal": "shelf_discrepancy", "case_id": case_id}
    base: dict[str, object] = {"days": 3} if agent_key == "scheduling" else {}
    if PROPOSER_STEP[scenario] == agent_key:
        base["case_id"] = case_id
    return base

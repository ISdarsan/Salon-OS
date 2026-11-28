"""The five cross-agent scenarios (master section 5) as data: which agents are RELEVANT to each, and why.

Routing is a fixed table in code. An event never starts "all agents": only the agents listed for its scenario are called,
each for a stated reason that is stored on the step and shown to the person. The model never chooses the route.

Every scenario is coordinated by the Orchestrator agent, which starts the relevant agents as its children (goals
`shelf_discrepancy`, `case_s2` .. `case_s5`) and records routing, conflicts, escalations and a trace.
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

# scenario -> ordered (agent key, why it is relevant). Every scenario is ONE Orchestrator step: the Orchestrator routes the
# case to its relevant agents with a fixed table (agents/business/orchestrator.py GOALS), checks conflicts between them,
# escalates what needs a person and keeps a trace. Which agent proposes is decided in agents/business/case_support.py.
_WHY = "routes the case to the relevant agents, checks conflicts between them and escalates what needs a person"
ROUTES: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    s: (("orchestrator", _WHY),) for s in ("S1", "S2", "S3", "S4", "S5")
}
GOAL: Final[dict[str, str]] = {
    "S1": "shelf_discrepancy",
    "S2": "case_s2",
    "S3": "case_s3",
    "S4": "case_s4",
    "S5": "case_s5",
}

TITLES: Final[dict[str, str]] = {
    "S1": "Shelf count below the ledger",
    "S2": "Stylist away with bookings",
    "S3": "Low rating opened a complaint",
    "S4": "Coming bookings need more product than in stock",
    "S5": "Customers at risk of churn",
}


def step_input(scenario: str, agent_key: str, case_id: str) -> dict[str, object]:
    """The input of a step's run: the Orchestrator with the scenario's goal and the case."""
    return {"goal": GOAL[scenario], "case_id": case_id, "schedule_days": 3}

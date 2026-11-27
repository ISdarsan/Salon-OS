"""Scenario cases (Stage 10) as seen from inside an agent run.

A scenario case holds the findings that CODE computed when the event was detected (see `app/services/scenarios`). An agent
run started for a case gets the case id as input and reads the case through the read-only tool `scenario.case` (so the
read shows up in the run's tool-call trail). The ONE designated agent of the scenario then proposes the scenario's action
from those findings: code decides what to propose and with which ids, never the model. Every other agent in the case just
analyses and explains. The proposal is an ordinary proposal: a person with the right permission approves it and the
executor performs it once.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Final

from sqlalchemy import select

from app.core.errors import NotFoundError
from app.core.permissions import Perm
from app.models import ScenarioCase
from app.services.agents.business.case_reasoning import reason_about_case
from app.services.agents.registry import ToolDefinition, ToolInvocation
from app.services.agents.runtime import AgentRuntime

CASE_TOOL_KEY: Final = "scenario.case"
MAX_PROPOSALS_PER_CASE: Final = 10

# scenario -> (agent that proposes, action it may propose)
PROPOSER: Final[dict[str, tuple[str, str]]] = {
    "S1": ("inventory", "inventory.shelf_recount"),
    "S2": ("scheduling", "scheduling.reassign_booking"),
    "S3": ("customer_experience", "cx.complaint_followup"),
    "S4": ("inventory", "inventory.reorder_review"),
    "S5": ("customer_experience", "cx.winback_offer"),
}


def _case(call: ToolInvocation) -> dict[str, Any]:
    try:
        case_id = uuid.UUID(str(call.arguments.get("case_id")))
    except ValueError:
        raise NotFoundError() from None
    case = call.session.scalars(
        select(ScenarioCase).where(
            ScenarioCase.organization_id == call.organization_id,
            ScenarioCase.branch_id == call.branch_id,
            ScenarioCase.id == case_id,
        )
    ).first()
    if case is None:
        raise NotFoundError()
    return {
        "case_id": str(case.id),
        "scenario": case.scenario,
        "title": case.title,
        "findings": case.findings,
    }


CASE_TOOL = ToolDefinition(
    CASE_TOOL_KEY,
    "The code-computed findings of one scenario case of the run's branch (read-only).",
    Perm.AGENT_READ,
    _case,
)


def _proposals_for(
    scenario: str, findings: dict[str, Any]
) -> list[tuple[str, str, dict[str, Any], str]]:
    """(action, summary, payload, dedupe key) built from the findings alone."""
    action = PROPOSER[scenario][1]
    if scenario == "S1":
        return [
            (
                action,
                f"Shelf shows {findings['counted_units']} unit(s) of {findings['product_name']}; the ledger says "
                f"{findings['ledger_quantity']}. Verify the count, then adjust the ledger or ask for a recount.",
                {
                    "observation_id": findings["observation_id"],
                    "product_id": findings["product_id"],
                    "counted_units": findings["counted_units"],
                    "ledger_quantity": findings["ledger_quantity"],
                },
                f"shelf:{findings['observation_id']}",
            )
        ]
    if scenario == "S2":
        return [
            (
                action,
                f"Booking at {a['starts_at']} has no available stylist ({findings['reason']}); "
                f"{len(a['candidate_staff_ids'])} stylist(s) could take it.",
                {"appointment_id": a["id"], "candidate_staff_ids": a["candidate_staff_ids"]},
                f"reassign:{a['id']}",
            )
            for a in findings["appointments"][:MAX_PROPOSALS_PER_CASE]
            if a["candidate_staff_ids"]
        ]
    if scenario == "S3":
        return [
            (
                action,
                f"Follow up with the customer on complaint opened by a {findings['rating']}-star rating.",
                {"complaint_id": findings["complaint_id"]},
                f"followup:{findings['complaint_id']}",
            )
        ]
    if scenario == "S4":
        return [
            (
                action,
                f"{findings['product_name']}: the coming bookings need {findings['needed']} {findings['unit']} but "
                f"{findings['on_hand']} are in stock.",
                {
                    "product_id": findings["product_id"],
                    "needed": findings["needed"],
                    "on_hand": findings["on_hand"],
                    "unit": findings["unit"],
                },
                f"shortfall:{findings['product_id']}",
            )
        ]
    consented = [c["customer_id"] for c in findings["customers"] if c["marketing_consent"]]
    if not consented or not findings["open_slots"]:
        return []
    return [
        (
            action,
            f"Offer {len(findings['open_slots'])} open slot(s) to {len(consented)} consented customer(s) at risk of churn.",
            {"customer_ids": consented[:200], "slots": findings["open_slots"]},
            f"winback:{findings['batch']}",
        )
    ]


def _propose_from(rt: AgentRuntime, case: dict[str, Any]) -> list[str]:
    agent_key, _action = PROPOSER[case["scenario"]]
    if rt.agent_key != agent_key:
        return []
    return [
        str(rt.propose(action, summary, payload, dedupe_key=key).id)
        for action, summary, payload, key in _proposals_for(case["scenario"], case["findings"])
    ]


def propose_for_case(rt: AgentRuntime, case_id: uuid.UUID | None) -> list[str]:
    """Only the scenario's designated agent proposes."""
    if case_id is None:
        return []
    return _propose_from(rt, rt.call_tool(CASE_TOOL_KEY, {"case_id": str(case_id)}))


def with_case(
    handler: Callable[[AgentRuntime], dict[str, Any]], role: str
) -> Callable[[AgentRuntime], dict[str, Any]]:
    """Wrap an agent's own analysis. For a run started for a case, add (1) the code-built proposal when this agent is the
    designated one and (2) the model's ranking, explanation and drafts for the case. Both happen even when the agent's
    own analysis found nothing, because the case findings do not depend on the agent's own window."""

    def run(rt: AgentRuntime) -> dict[str, Any]:
        result = handler(rt)
        case_id = getattr(rt.params, "case_id", None)
        if case_id is None:
            return result
        case = rt.call_tool(CASE_TOOL_KEY, {"case_id": str(case_id)})
        existing = list(result.get("proposal_ids", []))
        result["proposal_ids"] = existing + [
            p for p in _propose_from(rt, case) if p not in existing
        ]
        result["case_reasoning"] = reason_about_case(rt, role, case)
        return result

    return run

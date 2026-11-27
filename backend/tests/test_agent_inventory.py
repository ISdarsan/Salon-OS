"""Inventory Agent: every evaluation scenario (see app/services/agents/evaluation.py). Synthetic data only."""

from typing import Any

from sqlalchemy import text

from app.services.agents import evaluation
from app.services.agents.evaluation import covers
from tests.agent_business_helpers import (
    break_tool,
    checked,
    movement,
    run_agent,
    snapshot,
    stocked,
)
from tests.agent_helpers import AG
from tests.api_helpers import error_code

A = "inventory"


def _by_name(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {i["product_name"]: i for i in items}


@covers(A, "normal")
def test_flags_low_stock_against_the_configured_threshold_with_evidence(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Low Shampoo", "20", "50", used="2")
    stocked(ag.admin, ag.world, "Plenty Conditioner", "500", "50")
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    low = _by_name(result["low_stock"])
    assert set(low) == {"Low Shampoo"}
    item = low["Low Shampoo"]
    assert item["current_stock"] == "8.000"  # 20 opening - 6 x 2 consumption
    assert item["threshold"] == "50.000"
    assert item["recommendation"] == "review_reorder"
    assert item["branch_id"] == str(ag.world.branch_a1)
    assert "threshold" in item["evidence"][0]
    assert item["confidence"] in {"high", "medium"}
    assert item["supporting_data"]["movements_in_window"] >= 6
    assert result["products_examined"] == 2
    assert result["freshness"]["data_read_at"]


def test_reorder_quantity_is_never_invented_and_the_lead_time_gap_is_stated(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Low Gel", "1", "10", used="0.1")
    run = run_agent(ag, ag.world.manager_a1, A)
    result = checked(run)
    assert "no_supplier_lead_time" in {lim["code"] for lim in result["limitations"]}
    proposal = run["proposals"][0]
    assert proposal["payload"]["quantity"] is None
    assert "order" in result["low_stock"][0]["proposed_next_action"].lower()


@covers(A, "missing_data")
def test_missing_thresholds_and_missing_history_are_reported_not_guessed(ag: AG) -> None:
    stocked(ag.admin, ag.world, "No Threshold Wax", "3", None)
    stocked(ag.admin, ag.world, "Low No History", "2", "10")  # threshold but no usage movements
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["no_threshold_count"] >= 1
    assert "missing_thresholds" in {lim["code"] for lim in result["limitations"]}
    assert "No Threshold Wax" not in _by_name(result["low_stock"])  # never judged against a guess
    low = _by_name(result["low_stock"])["Low No History"]
    assert low["confidence"] == "medium"  # threshold only: no reliable usage rate
    assert low["supporting_data"]["usage_per_day"] is None
    assert low["uncertainty"]


def test_branch_with_no_stock_data_says_so(ag: AG) -> None:
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["products_examined"] == 0 or result["low_stock"] == []
    assert result["proposal_ids"] == []


def test_unusual_stock_is_flagged_as_a_prompt_to_look(ag: AG) -> None:
    pid = stocked(ag.admin, ag.world, "Adjusted Dye", "10", "2")
    for _ in range(3):
        movement(ag.admin, ag.world, ag.world.branch_a1, pid, "adjustment", "1", days_ago=2)
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    unusual = _by_name(result["unusual_stock"])["Adjusted Dye"]
    assert unusual["recommendation"] == "investigate_discrepancy"
    assert unusual["confidence"] == "low"
    assert "routine" in unusual["uncertainty"]


@covers(A, "invalid_input")
def test_invalid_input_is_rejected_before_a_run_exists(ag: AG) -> None:
    before = ag.admin.execute(text("SELECT count(*) FROM salonos.agent_runs")).scalar_one()
    for bad in ({"window_days": 3}, {"window_days": "x"}, {"surprise": 1}, {"window_days": 500}):
        response = ag.create(ag.world.manager_a1, A, input_data=bad)
        assert response.status_code == 422 and error_code(response) == "invalid_agent_input", bad
    assert ag.admin.execute(text("SELECT count(*) FROM salonos.agent_runs")).scalar_one() == before


@covers(A, "unauthorized")
def test_people_without_the_permissions_cannot_run_it(ag: AG) -> None:
    for who in (ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        assert ag.create(who, A).status_code == 403
    # an accountant can read inventory but has no agent.run
    assert ag.create(ag.world.accountant_a_all, A).status_code == 403


@covers(A, "cross_branch")
def test_it_only_reads_the_runs_own_branch_and_not_another_managers(ag: AG) -> None:
    stocked(ag.admin, ag.world, "A1 Only Product", "1", "10")
    stocked(ag.admin, ag.world, "A2 Only Product", "1", "10", branch=ag.world.branch_a2)
    one = checked(run_agent(ag, ag.world.manager_a1, A))
    assert {i["product_name"] for i in one["low_stock"]} == {"A1 Only Product"}
    other = checked(run_agent(ag, ag.manager_a2, A, branch=ag.world.branch_a2))
    assert {i["product_name"] for i in other["low_stock"]} == {"A2 Only Product"}
    assert other["branch_id"] == str(ag.world.branch_a2)
    # the A2 manager has no rights at A1
    assert ag.create(ag.manager_a2, A, branch=ag.world.branch_a1).status_code in (403, 404)
    # and cannot read the A1 run
    run_id = one and ag.start(ag.world.manager_a1, A)["id"]
    assert ag.api.get(ag.manager_a2, f"/agent-runs/{run_id}").status_code == 404


@covers(A, "disabled")
def test_a_disabled_agent_does_not_run(ag: AG) -> None:
    ag.enable(A, enabled=False)
    response = ag.create(ag.world.manager_a1, A)
    assert response.status_code == 409 and error_code(response) == "agent_disabled"
    pending = ag.create(ag.world.manager_a1, "echo").json()  # unrelated agent still fine
    assert pending["status"] == "pending"


@covers(A, "tool_failure")
def test_when_stock_cannot_be_read_nothing_is_claimed(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Unreadable", "1", "10")
    break_tool(ag, "inventory.stock_snapshot")
    run = run_agent(ag, ag.world.manager_a1, A)
    result = checked(run)
    assert result["status"] == "no_data" and result["low_stock"] == []
    assert "tool_failed" in {lim["code"] for lim in result["limitations"]}
    assert run["proposals"] == []
    failed = [c for c in run["tool_calls"] if c["outcome"] == "failed"]
    assert failed and failed[0]["tool_key"] == "inventory.stock_snapshot"
    assert "hunter2" not in str(run)  # the outage message never reaches the run


@covers(A, "partial_failure")
def test_when_only_usage_data_fails_the_result_is_partial_and_says_so(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Partial Product", "1", "10", used="0.1")
    break_tool(ag, "inventory.movement_summary")
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["status"] == "partial"
    assert "no_movement_data" in {lim["code"] for lim in result["limitations"]}
    assert (
        _by_name(result["low_stock"])["Partial Product"]["supporting_data"]["usage_per_day"] is None
    )


@covers(A, "risk_classification")
def test_reorder_proposals_are_consequential_and_need_a_purchasing_right(ag: AG) -> None:
    agent = ag.registry.agent(A)
    assert agent is not None
    spec = agent.action("inventory.reorder_review")
    assert spec is not None
    assert (spec.risk, spec.required_permission) == ("consequential", "inventory.purchase.create")
    assert set(agent.proposable_actions) == {"inventory.reorder_review", "inventory.shelf_recount"}
    assert agent.allowed_tools == {
        "inventory.stock_snapshot",
        "inventory.movement_summary",
        "scenario.case",
    }


@covers(A, "proposal_approval")
def test_approving_a_reorder_records_a_decision_and_changes_no_stock(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Approve Me", "1", "10")
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A)
    proposal = run["proposals"][0]
    assert proposal["risk"] == "consequential" and proposal["status"] == "pending"
    # the requester cannot approve their own consequential proposal
    own = ag.api.post(ag.world.manager_a1, f"/agent-proposals/{proposal['id']}/approve", {})
    assert own.status_code == 403
    done = ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal['id']}/approve", {})
    assert done.status_code == 200 and done.json()["status"] == "approved"
    assert (
        snapshot(ag.admin) == before
    )  # a decision, not an execution: stock, orders and ledger untouched
    assert (
        ag.admin.execute(
            text("SELECT count(*) FROM salonos.purchase_orders WHERE organization_id = :o"),
            {"o": ag.world.org_a},
        ).scalar_one()
        == 0
    )


def test_the_quality_gate_itself_rejects_a_dishonest_result() -> None:
    bad = {"agent": "inventory", "summary": "x", "limitations": [], "freshness": {}, "status": "ok"}
    assert "missing freshness stamp" in evaluation.invariant_violations(bad)

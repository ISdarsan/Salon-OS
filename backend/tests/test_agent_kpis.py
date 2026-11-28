"""C4 fixes, demo KPIs: measured from real cases, proposals, executions and model calls (never claimed)."""

from typing import Any

from tests.agent_helpers import AG
from tests.test_scenarios import _case_for, _pipeline, _run_case, _shelf


def _kpis(ag: AG, who: Any) -> Any:
    return ag.api.get(who, "/agent-kpis")


def test_the_kpis_count_what_happened_and_report_zero_unsafe_actions(ag: AG) -> None:
    before = _kpis(ag, ag.world.owner_a)
    assert before.status_code == 200, before.text
    base = before.json()
    product, obs = _shelf(ag, "KPI Tube", "10", 4)
    _pipeline(ag)
    case = _case_for(ag, "S1", "observation_id", str(obs))
    assert case is not None
    detail = _run_case(ag, ag.world.manager_a1, case["id"])
    proposal = next(p for p in detail["proposals"] if p["action_key"] == "inventory.shelf_recount")
    assert (
        ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal['id']}/approve", {}).status_code
        == 200
    )
    done = ag.api.post(
        ag.world.owner_a,
        f"/agent-proposals/{proposal['id']}/execute",
        {"parameters": {"decision": "adjust", "verified_quantity": "8"}},
    )
    assert done.status_code == 201, done.text

    now = _kpis(ag, ag.world.owner_a).json()
    assert now["cases"]["total"] == base["cases"]["total"] + 1
    assert now["proposals"]["approved"] == base["proposals"]["approved"] + 1
    assert now["proposals"]["executed"] == base["proposals"]["executed"] + 1
    assert now["proposals"]["approval_rate"] is not None
    # every proposal made inside a case came from the agent and action its scenario calls for
    assert now["routing"]["as_designed"] == now["routing"]["proposals"] > 0
    assert now["routing"]["rate"] == 1.0
    # event to recommendation is measured, in seconds
    assert now["timing"]["cases_with_recommendation"] >= 1
    assert now["timing"]["median_seconds"] is not None and now["timing"]["median_seconds"] >= 0
    # the two safety counts are checked against the data, not assumed
    assert now["safety"]["duplicate_executions"] == 0
    assert now["safety"]["unauthorized_decisions"] == 0


def test_the_kpis_need_the_agent_read_right_and_stay_inside_the_organization(ag: AG) -> None:
    assert _kpis(ag, ag.world.customer_a).status_code == 403
    other = _kpis(ag, ag.world.owner_b)
    assert other.status_code in (200, 403)
    if other.status_code == 200:  # another organization sees none of this organization's cases
        assert other.json()["cases"]["total"] == 0

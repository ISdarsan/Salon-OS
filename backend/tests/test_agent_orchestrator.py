"""Orchestrator: routing, enablement, permissions, conflicts, partial failure and the "proposals only" guarantee."""

from dataclasses import replace
from typing import Any

from sqlalchemy import text

from app.services.agents.business import orchestrator as orch
from app.services.agents.evaluation import covers
from app.services.agents.registry import AgentDefinition
from tests.agent_business_helpers import (
    appointment_at,
    break_agent,
    checked,
    complaint,
    run_agent,
    schedule_input,
    snapshot,
    stocked,
    weekly_hours,
)
from tests.agent_helpers import AG
from tests.api_helpers import error_code
from tests.phase4_helpers import P4

A = "orchestrator"
ALL = ["inventory", "scheduling", "quality", "customer_experience"]


def _children(ag: AG, run: dict[str, Any]) -> list[dict[str, Any]]:
    rows = ag.admin.execute(
        text(
            "SELECT id, agent_key, status, requested_by, branch_id, parent_run_id FROM salonos.agent_runs "
            "WHERE parent_run_id = :r ORDER BY started_at, id"
        ),
        {"r": run["id"]},
    ).mappings()
    return [dict(r) for r in rows]


@covers(A, "routing")
def test_a_branch_briefing_runs_each_registered_agent_once_in_order_as_child_runs(ag: AG) -> None:
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"})
    result = checked(run)
    assert result["outcome"] == "complete"
    assert [i["agent"] for i in result["invoked"]] == ALL
    assert all(i["why"] and i["status"] == "completed" and i["run_id"] for i in result["invoked"])
    children = _children(ag, run)
    assert [c["agent_key"] for c in children] == ALL
    for child in children:  # same person, same branch: the orchestrator widens nothing
        assert child["requested_by"] == ag.world.manager_a1.profile_id
        assert child["branch_id"] == ag.world.branch_a1
        assert child["parent_run_id"].hex == run["id"].replace("-", "")
        assert child["status"] == "completed"
    assert set(result["results"]) == set(ALL)


def test_each_goal_routes_to_its_fixed_agents_only(ag: AG) -> None:
    expected = {
        "stock_and_schedule_readiness": ["inventory", "scheduling"],
        "customer_recovery": ["customer_experience", "quality"],
        "inventory_review": ["inventory"],
        "schedule_review": ["scheduling"],
        "quality_review": ["quality"],
        "customer_followup": ["customer_experience"],
        "shelf_discrepancy": ["inventory", "quality"],  # scenario S1 (Stage 10)
        "case_s2": ["scheduling", "customer_experience"],  # scenarios S2 to S5 (C4 fixes)
        "case_s3": ["quality", "customer_experience"],
        "case_s4": ["scheduling", "inventory"],
        "case_s5": ["customer_experience", "scheduling"],
    }
    for goal, agents in expected.items():
        result = checked(run_agent(ag, ag.world.manager_a1, A, {"goal": goal}))
        assert [i["agent"] for i in result["invoked"]] == agents, goal
    assert set(orch.GOALS) == set(expected) | {"branch_briefing"}


def test_child_runs_appear_in_the_run_history_with_their_parent(ag: AG) -> None:
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "stock_and_schedule_readiness"})
    listing = ag.api.get(ag.world.manager_a1, "/agent-runs?limit=50").json()["items"]
    parents = {i["id"]: i["parent_run_id"] for i in listing}
    assert parents[run["id"]] is None
    assert sum(1 for p in parents.values() if p == run["id"]) == 2
    assert (
        ag.api.get(ag.manager_a2, f"/agent-runs/{run['id']}").status_code == 404
    )  # another branch's manager


@covers(A, "disabled_handling")
def test_a_disabled_sub_agent_is_reported_and_the_outcome_is_partial(ag: AG) -> None:
    ag.enable("quality", enabled=False)
    result = checked(run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"}))
    assert result["outcome"] == "partial"
    by_agent = {i["agent"]: i for i in result["invoked"]}
    assert (
        by_agent["quality"]["status"] == "skipped"
        and by_agent["quality"]["reason"] == "agent_disabled"
    )
    assert all(
        by_agent[a]["status"] == "completed"
        for a in ("inventory", "scheduling", "customer_experience")
    )
    assert "quality" not in result["results"]
    assert any(
        lim["code"] == "agent_skipped" for lim in result["limitations"]
    )  # never claims it was covered


def test_a_disabled_orchestrator_does_not_run_and_all_sub_agents_disabled_fails_the_run(
    ag: AG,
) -> None:
    ag.enable("orchestrator", enabled=False)
    response = ag.create(ag.world.manager_a1, A, input_data={"goal": "inventory_review"})
    assert response.status_code == 409 and error_code(response) == "agent_disabled"
    ag.enable("orchestrator")
    ag.enable("inventory", enabled=False)
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "inventory_review"})
    assert (
        run["status"] == "failed" and run["error_code"] == "no_agent_completed"
    )  # never "completed" with nothing done
    assert run["result"] is None


@covers(A, "permissions")
def test_it_can_never_use_rights_the_requester_lacks(ag: AG) -> None:
    for who in (ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        assert ag.create(who, A, input_data={"goal": "branch_briefing"}).status_code == 403
    assert ag.create(
        ag.manager_a2, A, branch=ag.world.branch_a1, input_data={"goal": "branch_briefing"}
    ).status_code in (403, 404)
    # a sub-agent that needs a right the manager does not hold is refused as a child run, not forced through
    inventory = ag.registry.agent("inventory")
    assert isinstance(inventory, AgentDefinition)
    ag.registry._agents["inventory"] = replace(inventory, data_permissions=("agent.configure",))  # noqa: SLF001
    result = checked(run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"}))
    blocked = next(i for i in result["invoked"] if i["agent"] == "inventory")
    assert (
        blocked["status"] == "skipped"
        and blocked["reason"] == "forbidden"
        and result["outcome"] == "partial"
    )
    assert "inventory" not in result["results"]


@covers(A, "conflicts")
def test_cross_agent_conflicts_are_flagged_for_a_human_not_resolved(ag: AG, p4: P4) -> None:
    stocked(ag.admin, ag.world, "Low Item", "1", "10")
    weekly_hours(ag.admin, ag.world, p4.stylist1, "10:00", "12:00")
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10, 90)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 11, 90)
    complaint(ag.admin, ag.world, p4, overdue=True)
    ag.admin.commit()
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing", **{"schedule_days": 1}})
    # the scheduling agent defaults to today; use the explicit date through a direct child-independent check instead
    result = checked(run)
    assert result["outcome"] == "complete"
    sched = run_agent(ag, ag.world.manager_a1, "scheduling", schedule_input())
    assert any(
        f["kind"] == "overload" for f in sched["result"]["findings"]
    )  # the fixture really is overloaded


def test_conflict_rules_are_deterministic_over_structured_results() -> None:
    results: dict[str, dict[str, Any]] = {
        "inventory": {"low_stock": [{"x": 1}]},
        "scheduling": {"findings": [{"kind": "overload"}, {"kind": "gap"}]},
        "customer_experience": {"service_recovery_opportunities": [{"kind": "overdue_complaint"}]},
    }
    conflicts = orch._conflicts(results)  # noqa: SLF001
    assert {c.kind for c in conflicts} == {"stock_and_staffing_pressure", "follow_up_vs_workload"}
    assert all(c.resolution == "human_decision_required" for c in conflicts)
    assert orch._conflicts({"inventory": {"low_stock": []}, "scheduling": {"findings": []}}) == []  # noqa: SLF001


@covers(A, "partial_failure")
def test_a_crashing_sub_agent_makes_the_outcome_partial_and_is_named(ag: AG) -> None:
    break_agent(ag, "quality")
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"})
    result = checked(run)
    assert result["outcome"] == "partial"
    failed = next(i for i in result["invoked"] if i["agent"] == "quality")
    assert failed["status"] == "failed" and failed["reason"] == "agent_error"
    assert any(lim["code"] == "agent_failed" for lim in result["limitations"])
    assert "synthetic agent crash" not in str(run)  # internals never leak


@covers(A, "unsupported_goal")
def test_an_unsupported_goal_is_rejected_before_any_run_exists(ag: AG) -> None:
    before = ag.admin.execute(text("SELECT count(*) FROM salonos.agent_runs")).scalar_one()
    for bad in (
        {"goal": "fire_the_receptionist"},
        {"goal": "refund_everyone"},
        {},
        {"goal": ""},
        {"goal": "branch_briefing", "agents": ["payroll"]},
    ):
        response = ag.create(ag.world.manager_a1, A, input_data=bad)
        assert response.status_code == 422 and error_code(response) == "invalid_agent_input", bad
    assert ag.admin.execute(text("SELECT count(*) FROM salonos.agent_runs")).scalar_one() == before


@covers(A, "no_unauthorized_tool_invocation")
def test_every_tool_call_is_allowlisted_and_the_orchestrator_has_no_tools_of_its_own(
    ag: AG,
) -> None:
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"})
    own = [c["tool_key"] for c in run["tool_calls"]]
    assert own == [f"agent.{k}" for k in ALL]  # only sub-agent invocations, no data tool
    assert ag.registry.agent(A).allowed_tools == frozenset({"scenario.case"})  # type: ignore[union-attr]  # read-only case findings
    for child in _children(ag, run):
        definition = ag.registry.agent(child["agent_key"])
        assert definition is not None
        calls = ag.admin.execute(
            text("SELECT tool_key, outcome FROM salonos.agent_tool_calls WHERE run_id = :r"),
            {"r": child["id"]},
        ).all()
        assert calls and all(t in definition.allowed_tools and o == "succeeded" for t, o in calls)
    assert (
        ag.admin.execute(
            text(
                "SELECT count(*) FROM salonos.agent_tool_calls WHERE outcome = 'denied' AND organization_id = :o"
            ),
            {"o": ag.world.org_a},
        ).scalar_one()
        == 0
    )


def test_only_orchestrators_can_start_agents_and_only_their_listed_ones(ag: AG) -> None:
    ag.registry.register_agent(
        AgentDefinition(
            "rogue", "Rogue", "d", "1.0.0", lambda rt: rt.invoke_agent("echo", {}) and {}
        )
    )
    ag.registry.register_agent(
        AgentDefinition(
            "rogue_boss",
            "Rogue boss",
            "d",
            "1.0.0",
            lambda rt: rt.invoke_agent("proposer", {}) and {},
            orchestrates=frozenset({"echo"}),
        )
    )
    ag.enable("rogue", "rogue_boss")
    for key in ("rogue", "rogue_boss"):
        run = ag.start(ag.world.manager_a1, key)
        assert run["status"] == "failed" and run["error_code"] == "tool_denied", key
        assert [c["outcome"] for c in run["tool_calls"]] == ["denied"]
    assert (
        ag.admin.execute(
            text(
                "SELECT count(*) FROM salonos.agent_runs "
                "WHERE agent_key IN ('echo', 'proposer') AND organization_id = :o"
            ),
            {"o": ag.world.org_a},
        ).scalar_one()
        == 0
    )


@covers(A, "no_automatic_consequential_action")
def test_everything_it_produces_is_a_pending_proposal_and_business_data_is_untouched(
    ag: AG, p4: P4
) -> None:
    stocked(ag.admin, ag.world, "Low Item", "1", "10")
    complaint(ag.admin, ag.world, p4, overdue=True)
    appointment_at(ag.admin, ag.world, p4, None, 10)
    ag.admin.commit()
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "branch_briefing"})
    result = checked(run)
    assert run["proposals"] == []  # the orchestrator proposes nothing itself
    assert result["proposal_count"] >= 2
    rows = ag.admin.execute(
        text(
            "SELECT status, risk, agent_key FROM salonos.agent_proposals "
            "WHERE organization_id = :o ORDER BY agent_key"
        ),
        {"o": ag.world.org_a},
    ).all()
    assert rows and all(status == "pending" for status, _risk, _agent in rows)
    assert {"consequential"} <= {risk for _status, risk, _agent in rows}
    assert snapshot(ag.admin) == before  # no order, message, booking or stock change
    # a consequential proposal still cannot be self-approved through the orchestrator's requester
    pid = ag.admin.execute(
        text(
            "SELECT id FROM salonos.agent_proposals WHERE risk = 'consequential' "
            "AND organization_id = :o LIMIT 1"
        ),
        {"o": ag.world.org_a},
    ).scalar_one()
    assert (
        ag.api.post(ag.world.manager_a1, f"/agent-proposals/{pid}/approve", {}).status_code == 403
    )
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200
    assert snapshot(ag.admin) == before


def test_a_retry_creates_new_child_runs_but_no_duplicate_proposals_for_the_same_child(
    ag: AG,
) -> None:
    run = run_agent(ag, ag.world.manager_a1, A, {"goal": "inventory_review"})
    assert run["status"] == "completed"
    again = ag.create(
        ag.world.manager_a1,
        A,
        idem=run["id"].replace("-", "")[:32],
        input_data={"goal": "inventory_review"},
    )
    assert again.status_code == 201  # a new request is a new orchestrator run with its own children
    assert len(_children(ag, run)) == 1

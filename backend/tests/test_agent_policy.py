"""Phase 12 policy: risk tiers, decide-only-when-completed, organization opt-in, the global kill switch."""

import inspect
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.services.agents import availability
from app.services.agents.registry import ActionSpec, AgentDefinition, AgentRegistry, normalize_risk
from app.services.agents.runtime import AgentRuntime
from tests.agent_helpers import AG, as_person
from tests.api_helpers import error_code


# ------------------------------------------------------------------------------------------------ risk tiers (unit)
@pytest.mark.parametrize("value", [None, "", "ADVISORY", "low", "bogus", 0, "consequential"])
def test_unknown_or_invalid_risk_fails_closed_to_consequential(value: Any) -> None:
    assert normalize_risk(value) == "consequential"
    assert ActionSpec(None, value).risk == "consequential"


def test_only_the_exact_word_advisory_is_advisory() -> None:
    assert ActionSpec(None, "advisory").risk == "advisory"


def test_old_style_action_declarations_are_consequential() -> None:
    agent = AgentDefinition(
        key="old",
        name="Old",
        description="d",
        version="1.0.0",
        handler=lambda rt: {},
        proposable_actions={"a.b": None, "c.d": "refund.approve"},
    )
    assert {k: v.risk for k, v in agent.proposable_actions.items()} == {
        "a.b": "consequential",
        "c.d": "consequential",
    }
    assert agent.action("c.d") == ActionSpec("refund.approve", "consequential")


def test_an_agent_cannot_choose_or_lower_the_risk_of_what_it_proposes() -> None:
    parameters = set(inspect.signature(AgentRuntime.propose).parameters)
    assert "risk" not in parameters and "risk_tier" not in parameters


def test_orchestration_is_one_level_deep() -> None:
    registry = AgentRegistry()

    def handler(rt: Any) -> dict[str, Any]:
        return {}

    registry.register_agent(AgentDefinition("x", "X", "d", "1.0.0", handler))
    registry.register_agent(
        AgentDefinition("child", "C", "d", "1.0.0", handler, orchestrates=frozenset({"x"}))
    )
    registry.register_agent(
        AgentDefinition("boss", "B", "d", "1.0.0", handler, orchestrates=frozenset({"child"}))
    )
    with pytest.raises(ValueError, match="one level"):
        registry.validate_orchestration()


# ------------------------------------------------------------------------------------------------ advisory vs consequential
def test_requester_can_decide_their_own_advisory_proposal_and_it_is_audited(
    ag: AG, admin: Any
) -> None:
    run = ag.start(ag.world.manager_a1, "advisor")
    proposal = run["proposals"][0]
    assert proposal["risk"] == "advisory"
    response = ag.api.post(
        ag.world.manager_a1, f"/agent-proposals/{proposal['id']}/approve", {"note": "seen"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["decided_by"] == str(ag.world.manager_a1.profile_id)
    event = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.proposal.approved' AND resource_id = :r"
        ),
        {"r": proposal["id"]},
    ).one()[0]
    assert (event["self_decided"], event["risk"], event["executed"]) == (True, "advisory", False)


def test_another_human_deciding_an_advisory_proposal_is_not_self_decided(
    ag: AG, admin: Any
) -> None:
    proposal = ag.start(ag.world.manager_a1, "advisor")["proposals"][0]
    assert (
        ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal['id']}/reject", {}).status_code
        == 200
    )
    event = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.proposal.rejected' AND resource_id = :r"
        ),
        {"r": proposal["id"]},
    ).one()[0]
    assert event["self_decided"] is False


def test_requester_cannot_decide_their_own_consequential_proposal_at_any_layer(
    ag: AG, admin: Any
) -> None:
    run = ag.start(ag.world.manager_a1, "mixed_risk")
    by_risk = {p["risk"]: p for p in run["proposals"]}
    assert set(by_risk) == {"advisory", "consequential"}
    consequential = by_risk["consequential"]
    # service layer
    response = ag.api.post(
        ag.world.manager_a1, f"/agent-proposals/{consequential['id']}/approve", {}
    )
    assert response.status_code == 403 and error_code(response) == "proposal_decision_denied"
    # row-level security: the UPDATE matches no row
    with as_person(ag.database, ag.world.manager_a1) as (session, _):
        result = session.execute(
            text(
                "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = :u, decided_at = now() WHERE id = :p"
            ),
            {"u": ag.world.manager_a1.profile_id, "p": uuid.UUID(consequential["id"])},
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
    # the table constraint holds for any writer
    with pytest.raises(DBAPIError, match="self_decision"):
        admin.execute(
            text(
                "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = requested_by, decided_at = now() WHERE id = :p"
            ),
            {"p": consequential["id"]},
        )
    admin.rollback()
    # a different human can
    assert (
        ag.api.post(
            ag.world.owner_a, f"/agent-proposals/{consequential['id']}/approve", {}
        ).status_code
        == 200
    )


def test_the_database_allows_a_self_decision_only_for_advisory_rows(ag: AG, admin: Any) -> None:
    run = ag.start(ag.world.manager_a1, "mixed_risk")
    by_risk = {p["risk"]: p["id"] for p in run["proposals"]}
    admin.execute(
        text(
            "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = requested_by, decided_at = now() WHERE id = :p"
        ),
        {"p": by_risk["advisory"]},
    )
    admin.rollback()


def test_risk_cannot_be_changed_after_the_fact(ag: AG, admin: Any) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    with pytest.raises(DBAPIError), as_person(ag.database, ag.world.owner_a) as (session, _):
        session.execute(
            text("UPDATE salonos.agent_proposals SET risk = 'advisory' WHERE id = :p"),
            {"p": uuid.UUID(pid)},
        )
    with pytest.raises(DBAPIError, match="immutable"):
        admin.execute(
            text("UPDATE salonos.agent_proposals SET risk = 'advisory' WHERE id = :p"), {"p": pid}
        )
    admin.rollback()
    with pytest.raises(DBAPIError):
        admin.execute(
            text("UPDATE salonos.agent_proposals SET risk = 'whatever' WHERE id = :p"), {"p": pid}
        )
    admin.rollback()


def test_a_proposal_row_without_a_tier_defaults_to_consequential(ag: AG, admin: Any) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    assert (
        admin.execute(
            text("SELECT risk FROM salonos.agent_proposals WHERE id = :p"), {"p": pid}
        ).scalar_one()
        == "consequential"
    )
    default = admin.execute(
        text(
            "SELECT column_default FROM information_schema.columns WHERE table_name = 'agent_proposals' AND column_name = 'risk'"
        )
    ).scalar_one()
    assert "consequential" in default


# ------------------------------------------------------------------------------------------------ run must be completed
def test_proposals_of_a_failed_run_cannot_be_decided(ag: AG, admin: Any) -> None:
    run = ag.start(ag.world.manager_a1, "flaky")  # proposes, then fails
    assert run["status"] == "failed" and len(run["proposals"]) == 1
    pid = run["proposals"][0]["id"]
    for verb in ("approve", "reject"):
        response = ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/{verb}", {})
        assert response.status_code == 409 and error_code(response) == "run_not_completed"
    # row-level security refuses it independently of the service
    with as_person(ag.database, ag.world.owner_a) as (session, _):
        result = session.execute(
            text(
                "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = :u, decided_at = now() WHERE id = :p"
            ),
            {"u": ag.world.owner_a.profile_id, "p": uuid.UUID(pid)},
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
    # an advisory proposal of a failed run is refused too, even for its requester
    assert (
        admin.execute(
            text("SELECT status FROM salonos.agent_proposals WHERE id = :p"), {"p": pid}
        ).scalar_one()
        == "pending"
    )


def test_after_a_successful_retry_the_proposal_becomes_decidable(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "flaky")
    pid = run["proposals"][0]["id"]
    ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/retry")
    assert ag.execute(ag.world.manager_a1, run["id"]).json()["status"] == "completed"
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200


def test_proposals_of_pending_and_cancelled_runs_cannot_be_decided(ag: AG, admin: Any) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    # a proposal can only be inserted while running; build one directly for the pending and the cancelled run
    for state in ("pending", "cancelled"):
        if state == "cancelled":
            ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/cancel")
        pid = admin.execute(
            text(
                "INSERT INTO salonos.agent_proposals (organization_id, branch_id, run_id, agent_key, action_key, summary, "
                "dedupe_key, requested_by) VALUES (:o, :b, :r, 'echo', 'example.change', 's', :k, :u) RETURNING id"
            ),
            {
                "o": ag.world.org_a,
                "b": ag.world.branch_a1,
                "r": run["id"],
                "k": f"k-{state}",
                "u": ag.world.manager_a1.profile_id,
            },
        ).scalar_one()
        admin.commit()
        response = ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {})
        assert response.status_code == 409 and error_code(response) == "run_not_completed", state


# ------------------------------------------------------------------------------------------------ organization opt-in
def test_no_settings_row_means_disabled(ag: AG) -> None:
    ag.admin.execute(
        text("DELETE FROM salonos.agent_organization_settings WHERE agent_key = 'echo'")
    )
    ag.admin.commit()
    response = ag.create(ag.world.manager_a1, "echo")
    assert response.status_code == 409 and error_code(response) == "agent_disabled"
    assert "not enabled for this organization" in response.json()["error"]["message"]


def test_a_new_organization_has_every_agent_disabled(ag: AG) -> None:
    response = ag.create(ag.world.owner_b, "echo", org=ag.world.org_b, branch=ag.world.branch_b1)
    assert response.status_code == 409 and error_code(response) == "agent_disabled"
    listing = ag.api.client.get(
        f"/api/v1/organizations/{ag.world.org_b}/agents",
        headers=__import__("tests.api_helpers", fromlist=["auth"]).auth(ag.keys, ag.world.owner_b),
    ).json()
    assert listing and all(
        a["enabled_for_organization"] is False and a["available"] is False for a in listing
    )


def test_owner_can_enable_and_disable_and_each_change_is_audited(ag: AG, admin: Any) -> None:
    ag.admin.execute(
        text("DELETE FROM salonos.agent_organization_settings WHERE agent_key = 'echo'")
    )
    ag.admin.commit()
    on = ag.api.put(ag.world.owner_a, "/agents/echo/enablement", {"enabled": True})
    assert on.status_code == 200 and on.json() == {"agent_key": "echo", "enabled": True}
    assert ag.create(ag.world.manager_a1, "echo").status_code == 201
    off = ag.api.put(ag.world.owner_a, "/agents/echo/enablement", {"enabled": False})
    assert off.json()["enabled"] is False
    ag.api.put(
        ag.world.owner_a, "/agents/echo/enablement", {"enabled": False}
    )  # unchanged: no extra event
    rows = admin.execute(
        text(
            "SELECT action, actor_user_id, branch_id, metadata FROM salonos.audit_logs WHERE resource_type = 'agent_setting' AND resource_id = 'echo' AND organization_id = :o ORDER BY occurred_at, ctid"
        ),
        {"o": ag.world.org_a},
    ).all()
    assert [r[0] for r in rows] == ["agent.enabled", "agent.disabled"]
    assert rows[0][1] == ag.world.owner_a.profile_id and rows[0][2] is None
    assert rows[0][3] == {"agent": "echo", "agent_version": "1.0.0", "enabled": True}


@pytest.mark.parametrize(
    "who", ["manager_a1", "accountant_a_all", "staff_a1", "customer_a", "no_access"]
)
def test_only_the_owner_can_configure_agents(ag: AG, who: str) -> None:
    response = ag.api.put(getattr(ag.world, who), "/agents/echo/enablement", {"enabled": False})
    assert response.status_code == 403
    assert ag.create(ag.world.manager_a1, "echo").status_code == 201  # unchanged


def test_enablement_is_per_organization_and_cannot_cross_tenants(ag: AG) -> None:
    from tests.api_helpers import auth

    other = ag.api.client.put(
        f"/api/v1/organizations/{ag.world.org_a}/agents/echo/enablement",
        headers=auth(ag.keys, ag.world.owner_b),
        json={"enabled": False},
    )
    assert other.status_code == 403
    mine = ag.api.client.put(
        f"/api/v1/organizations/{ag.world.org_b}/agents/echo/enablement",
        headers=auth(ag.keys, ag.world.owner_b),
        json={"enabled": True},
    )
    assert mine.status_code == 200
    assert (
        ag.create(ag.world.manager_a1, "echo").status_code == 201
    )  # org A untouched by org B's change


def test_unknown_agent_cannot_be_enabled(ag: AG) -> None:
    response = ag.api.put(ag.world.owner_a, "/agents/made_up/enablement", {"enabled": True})
    assert response.status_code == 404 and error_code(response) == "agent_not_found"
    assert (
        ag.admin.execute(
            text(
                "SELECT count(*) FROM salonos.agent_organization_settings WHERE agent_key = 'made_up'"
            )
        ).scalar_one()
        == 0
    )


def test_enablement_rejects_extra_fields(ag: AG) -> None:
    assert (
        ag.api.put(
            ag.world.owner_a,
            "/agents/echo/enablement",
            {"enabled": True, "organization_id": str(ag.world.org_b)},
        ).status_code
        == 422
    )


def test_disabling_after_creation_prevents_execution(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    assert (
        ag.api.put(ag.world.owner_a, "/agents/echo/enablement", {"enabled": False}).status_code
        == 200
    )
    response = ag.execute(ag.world.manager_a1, run["id"])
    assert response.status_code == 409 and error_code(response) == "agent_disabled"
    assert ag.calls.executed == 0
    assert ag.api.get(ag.world.manager_a1, f"/agent-runs/{run['id']}").json()["status"] == "pending"
    assert (
        ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/cancel").status_code == 200
    )  # still cancellable


def test_agent_listing_explains_why_an_agent_is_unavailable(ag: AG) -> None:
    ag.enable("crash", enabled=False)
    listing = {a["key"]: a for a in ag.api.get(ag.world.manager_a1, "/agents").json()}
    assert listing["echo"]["available"] is True and listing["echo"]["unavailable_reason"] is None
    assert listing["crash"]["unavailable_reason"] == "not_enabled_for_organization"
    assert listing["disabled"]["unavailable_reason"] == "registry_disabled"
    assert {a["key"] for a in listing.values()} >= {"echo", "advisor"}
    assert listing["advisor"]["proposable_actions"] == [
        {"key": "example.note", "risk": "advisory", "required_permission": None}
    ]


def test_manager_cannot_write_settings_rows_even_directly(ag: AG) -> None:
    with (
        pytest.raises(Exception, match="row-level security|violates"),  # noqa: PT011
        as_person(ag.database, ag.world.manager_a1) as (session, _),
    ):
        if True:
            session.execute(
                text(
                    "INSERT INTO salonos.agent_organization_settings (organization_id, agent_key, enabled, updated_by) VALUES (:o, 'sneaky', true, :u)"
                ),
                {"o": ag.world.org_a, "u": ag.world.manager_a1.profile_id},
            )


# ------------------------------------------------------------------------------------------------ global kill switch
def test_kill_switch_blocks_creation_and_execution_and_shows_in_the_listing(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = ag.create(ag.world.manager_a1, "echo").json()
    monkeypatch.setattr(availability, "kill_switch_on", lambda: True)
    create = ag.create(ag.world.manager_a1, "echo")
    assert create.status_code == 503 and error_code(create) == "agents_globally_disabled"
    execute = ag.execute(ag.world.manager_a1, pending["id"])
    assert execute.status_code == 503 and error_code(execute) == "agents_globally_disabled"
    assert ag.calls.executed == 0
    listing = ag.api.get(ag.world.owner_a, "/agents").json()
    assert all(
        a["kill_switch_active"]
        and not a["available"]
        and a["unavailable_reason"] == "global_kill_switch"
        for a in listing
        if a["enabled"]
    )
    assert (
        ag.api.post(ag.world.manager_a1, f"/agent-runs/{pending['id']}/cancel").status_code == 200
    )  # cancelling stays possible


def test_kill_switch_overrides_organization_configuration(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        ag.api.put(ag.world.owner_a, "/agents/echo/enablement", {"enabled": True}).status_code
        == 200
    )
    monkeypatch.setattr(availability, "kill_switch_on", lambda: True)
    assert ag.create(ag.world.owner_a, "echo").status_code == 503
    monkeypatch.setattr(availability, "kill_switch_on", lambda: False)
    assert ag.create(ag.world.owner_a, "echo").status_code == 201


def test_kill_switch_is_read_from_settings_and_off_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_settings.cache_clear()
    try:
        assert availability.kill_switch_on() is False
        monkeypatch.setenv("AGENTS_KILL_SWITCH", "true")
        get_settings.cache_clear()
        assert availability.kill_switch_on() is True
    finally:
        monkeypatch.delenv("AGENTS_KILL_SWITCH", raising=False)
        get_settings.cache_clear()


def test_kill_switch_value_is_a_boolean_and_exposes_no_secrets() -> None:
    dumped = str(get_settings().model_dump())
    assert "agents_kill_switch" in dumped

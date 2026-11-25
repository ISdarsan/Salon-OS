"""Agent run lifecycle: states, transitions (code and database), idempotent create, failure and safe retry."""

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models import AgentRun
from app.services.agents.run_service import ALLOWED_TRANSITIONS, MAX_ATTEMPTS, transition
from tests.agent_helpers import AG, as_person, key
from tests.api_helpers import error_code


def test_transition_table_is_exactly_the_documented_lifecycle() -> None:
    assert {k: set(v) for k, v in ALLOWED_TRANSITIONS.items()} == {
        "pending": {"running", "cancelled"},
        "running": {"completed", "failed", "cancelled"},
        "failed": {"pending"},
        "completed": set(),
        "cancelled": set(),
    }


@pytest.mark.parametrize(
    ("start", "target"),
    [
        ("pending", "completed"),
        ("pending", "failed"),
        ("running", "pending"),
        ("completed", "running"),
        ("completed", "pending"),
        ("cancelled", "running"),
        ("failed", "running"),
        ("failed", "completed"),
    ],
)
def test_invalid_transitions_are_refused_in_code(start: str, target: str) -> None:
    from app.services.agents.errors import InvalidTransitionError

    run = AgentRun(status=start)
    with pytest.raises(InvalidTransitionError):
        transition(run, target)
    assert run.status == start


def test_create_then_execute_completes_with_timing(ag: AG) -> None:
    created = ag.create(ag.world.manager_a1, "echo")
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["status"], body["attempt"], body["agent_version"]) == ("pending", 0, "1.0.0")
    assert body["started_at"] is None and body["completed_at"] is None
    assert body["requested_by"] == str(ag.world.manager_a1.profile_id)

    done = ag.execute(ag.world.manager_a1, body["id"]).json()
    assert done["status"] == "completed"
    assert done["attempt"] == 1
    assert done["started_at"] and done["completed_at"]
    assert done["duration_ms"] >= 0
    assert done["error_code"] is None
    assert done["result"] == {"echo": {"echo": {"n": 1}}}
    assert [t["tool_key"] for t in done["tool_calls"]] == ["test.echo"]
    assert done["tool_calls"][0]["outcome"] == "succeeded"


def test_a_completed_run_cannot_be_executed_cancelled_or_retried_again(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "echo")
    assert ag.execute(ag.world.manager_a1, run["id"]).status_code == 409
    assert ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/cancel").status_code == 409
    assert ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/retry").status_code == 409
    assert ag.calls.executed == 1  # nothing ran a second time


def test_cancel_a_pending_run_then_it_cannot_run(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    cancelled = ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/cancel").json()
    assert cancelled["status"] == "cancelled" and cancelled["completed_at"]
    response = ag.execute(ag.world.manager_a1, run["id"])
    assert response.status_code == 409 and error_code(response) == "invalid_run_transition"
    assert ag.calls.executed == 0


def test_failed_agent_is_a_recorded_outcome_without_leaking_internals(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "crash")
    assert run["status"] == "failed"
    assert run["error_code"] == "agent_error"
    assert run["error_message"] == "The agent failed unexpectedly."
    assert "hunter2" not in str(run) and "app.py" not in str(run)
    assert run["completed_at"] and run["duration_ms"] >= 0


def test_failed_tool_is_recorded_and_fails_the_run_safely(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "broken_tool")
    assert (run["status"], run["error_code"]) == ("failed", "tool_failed")
    assert [(t["tool_key"], t["outcome"], t["error_code"]) for t in run["tool_calls"]] == [
        ("test.broken", "failed", "tool_error")
    ]
    assert "hunter2" not in str(run)


def test_retry_of_a_failed_run_runs_the_same_run_again_and_adds_no_second_proposal(ag: AG) -> None:
    first = ag.start(ag.world.manager_a1, "flaky")
    assert first["status"] == "failed" and first["attempt"] == 1
    assert len(first["proposals"]) == 1

    retried = ag.api.post(ag.world.manager_a1, f"/agent-runs/{first['id']}/retry").json()
    assert retried["status"] == "pending" and retried["attempt"] == 1
    assert retried["error_code"] is None and retried["completed_at"] is None

    second = ag.execute(ag.world.manager_a1, first["id"]).json()
    assert (second["id"], second["status"], second["attempt"]) == (first["id"], "completed", 2)
    assert second["result"] == {"attempt": 2}
    assert len(second["proposals"]) == 1  # the consequential record was NOT duplicated
    assert second["proposals"][0]["id"] == first["proposals"][0]["id"]
    assert ag.calls.executed == 2


def test_retry_limit_is_enforced(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "always_fails")
    for _ in range(MAX_ATTEMPTS - 1):
        assert ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/retry").status_code == 200
        run = ag.execute(ag.world.manager_a1, run["id"]).json()
        assert run["status"] == "failed"
    assert run["attempt"] == MAX_ATTEMPTS
    refused = ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/retry")
    assert refused.status_code == 409 and error_code(refused) == "retry_limit_reached"


def test_only_a_failed_run_can_be_retried(ag: AG) -> None:
    pending = ag.create(ag.world.manager_a1, "echo").json()
    assert ag.api.post(ag.world.manager_a1, f"/agent-runs/{pending['id']}/retry").status_code == 409


def test_tool_call_trail_is_numbered_per_attempt(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "echo")
    assert [(t["attempt"], t["seq"]) for t in run["tool_calls"]] == [(1, 1)]


# ---------------------------------------------------------------------------------------------- idempotent create
def test_same_idempotency_key_returns_the_same_run_without_a_second_row(ag: AG) -> None:
    k = key()
    first = ag.create(ag.world.manager_a1, "echo", idem=k, input_data={"a": 1})
    again = ag.create(ag.world.manager_a1, "echo", idem=k, input_data={"a": 1})
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replay"] == "true"
    assert again.json()["id"] == first.json()["id"]
    listing = ag.api.get(ag.world.manager_a1, "/agent-runs").json()
    assert sum(1 for r in listing["items"] if r["id"] == first.json()["id"]) == 1


def test_idempotency_key_reused_for_a_different_request_is_a_conflict(ag: AG) -> None:
    k = key()
    assert ag.create(ag.world.manager_a1, "echo", idem=k).status_code == 201
    other_agent = ag.create(ag.world.manager_a1, "crash", idem=k)
    other_input = ag.create(ag.world.manager_a1, "echo", idem=k, input_data={"different": True})
    for response in (other_agent, other_input):
        assert response.status_code == 409 and error_code(response) == "idempotency_conflict"


def test_idempotency_keys_are_per_person(ag: AG) -> None:
    k = key()
    mine = ag.create(ag.world.manager_a1, "echo", idem=k)
    theirs = ag.create(ag.world.owner_a, "echo", idem=k)
    assert mine.status_code == theirs.status_code == 201
    assert mine.json()["id"] != theirs.json()["id"]


def test_bad_idempotency_key_is_rejected(ag: AG) -> None:
    assert ag.create(ag.world.manager_a1, "echo", idem="short").status_code == 422


# ---------------------------------------------------------------------------------------------- registry gate
def test_unregistered_agent_cannot_be_started(ag: AG) -> None:
    response = ag.create(ag.world.manager_a1, "made_up_agent")
    assert response.status_code == 404 and error_code(response) == "agent_not_found"


def test_disabled_agent_cannot_be_started(ag: AG) -> None:
    response = ag.create(ag.world.manager_a1, "disabled")
    assert response.status_code == 409 and error_code(response) == "agent_disabled"


def test_agent_disabled_after_creation_does_not_execute(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    from dataclasses import replace

    agent = ag.registry.agent("echo")
    assert agent is not None
    ag.registry._agents["echo"] = replace(agent, enabled=False)  # noqa: SLF001
    try:
        response = ag.execute(ag.world.manager_a1, run["id"])
        assert response.status_code == 409 and error_code(response) == "agent_disabled"
    finally:
        ag.registry._agents["echo"] = agent  # noqa: SLF001
    assert ag.calls.executed == 0


def test_agents_endpoint_lists_registry_metadata(ag: AG) -> None:
    listing = {a["key"]: a for a in ag.api.get(ag.world.manager_a1, "/agents").json()}
    assert listing["echo"]["version"] == "1.0.0" and listing["echo"]["enabled"] is True
    assert listing["disabled"]["enabled"] is False
    assert listing["echo"]["allowed_tools"] == ["test.echo"]
    assert listing["runtime_probe"]["name"] == "Runtime probe"


def test_extra_claims_in_the_body_are_rejected_not_trusted(ag: AG) -> None:
    from tests.api_helpers import auth

    response = ag.api.client.post(
        ag.run_url(ag.world.branch_a1),
        headers={**auth(ag.keys, ag.world.manager_a1), "Idempotency-Key": key()},
        json={
            "agent_key": "echo",
            "role": "owner",
            "organization_id": str(ag.world.org_b),
            "permissions": ["*"],
        },
    )
    assert response.status_code == 422


def test_oversized_input_is_rejected(ag: AG) -> None:
    response = ag.create(ag.world.manager_a1, "echo", input_data={"blob": "x" * 5000})
    assert response.status_code == 422


# ---------------------------------------------------------------------------------------------- database guards
def _raw_update(ag: AG, who: Any, run_id: str, sql: str) -> None:
    with as_person(ag.database, who) as (session, _):
        session.execute(text(sql), {"i": uuid.UUID(run_id)})


def test_database_refuses_an_impossible_transition_even_around_the_service(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "echo")  # completed
    with pytest.raises(DBAPIError):
        _raw_update(
            ag,
            ag.world.manager_a1,
            run["id"],
            "UPDATE salonos.agent_runs SET status = 'running' WHERE id = :i",
        )


def test_database_freezes_the_identity_of_a_run(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    for column in ("agent_key", "branch_id", "requested_by", "idempotency_key"):
        with (
            pytest.raises(DBAPIError),
            as_person(ag.database, ag.world.manager_a1) as (session, _),
        ):
            session.execute(
                text(f"UPDATE salonos.agent_runs SET {column} = {column} WHERE id = :i"),
                {"i": uuid.UUID(run["id"])},
            )  # no UPDATE privilege on identity columns


def test_database_refuses_a_pending_to_completed_jump(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    with pytest.raises(DBAPIError):
        _raw_update(
            ag,
            ag.world.manager_a1,
            run["id"],
            "UPDATE salonos.agent_runs SET status = 'completed', completed_at = now() WHERE id = :i",
        )


def test_attempt_cannot_go_backwards(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "flaky")  # failed, attempt 1
    ag.api.post(ag.world.manager_a1, f"/agent-runs/{run['id']}/retry")
    with pytest.raises(DBAPIError):
        _raw_update(
            ag,
            ag.world.manager_a1,
            run["id"],
            "UPDATE salonos.agent_runs SET attempt = 0 WHERE id = :i",
        )

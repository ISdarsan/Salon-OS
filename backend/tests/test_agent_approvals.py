"""Human approval of agent proposals: who may decide, separation of duties, finality, and no execution."""

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.agent_helpers import AG, as_person
from tests.api_helpers import error_code


def _proposals(ag: AG, who: Any = None, **params: Any) -> list[dict[str, Any]]:
    return list(ag.api.get(who or ag.world.owner_a, "/agent-proposals", **params).json()["items"])


def test_agent_records_proposals_with_all_required_fields(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    assert run["status"] == "completed"
    by_action = {p["action_key"]: p for p in run["proposals"]}
    assert set(by_action) == {"example.change", "example.refund"}
    p = by_action["example.refund"]
    assert p["status"] == "pending"
    assert p["agent_key"] == "proposer"
    assert p["branch_id"] == str(ag.world.branch_a1)
    assert p["requested_by"] == str(ag.world.manager_a1.profile_id)
    assert p["run_id"] == run["id"]
    assert p["required_permission"] == "refund.approve"
    assert p["decided_by"] is None and p["decided_at"] is None
    assert p["payload"] == {"amount": 9}


def test_a_different_authorized_human_can_approve_and_it_executes_nothing(
    ag: AG, admin: Any
) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    proposal = next(p for p in run["proposals"] if p["action_key"] == "example.change")
    before = admin.execute(text("SELECT count(*) FROM salonos.audit_logs")).scalar_one()

    response = ag.api.post(
        ag.world.owner_a, f"/agent-proposals/{proposal['id']}/approve", {"note": "ok"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["decided_by"], body["decision_note"]) == (
        "approved",
        str(ag.world.owner_a.profile_id),
        "ok",
    )
    assert body["decided_at"]
    # approval is a record only: the run is untouched and no other table changed
    again = ag.api.get(ag.world.owner_a, f"/agent-runs/{run['id']}").json()
    assert (again["status"], again["attempt"], again["result"]) == ("completed", 1, {"proposed": 2})
    after = admin.execute(text("SELECT count(*) FROM salonos.audit_logs")).scalar_one()
    assert after == before + 1
    event = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.proposal.approved' AND resource_id = :r"
        ),
        {"r": proposal["id"]},
    ).one()[0]
    assert event["executed"] is False


def test_requester_cannot_approve_or_reject_their_own_proposal(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    pid = run["proposals"][0]["id"]
    for verb in ("approve", "reject"):
        response = ag.api.post(ag.world.manager_a1, f"/agent-proposals/{pid}/{verb}", {})
        assert response.status_code == 403 and error_code(response) == "proposal_decision_denied"
    assert _proposals(ag, status="pending")  # still pending
    assert all(p["status"] == "pending" for p in _proposals(ag, ag.world.manager_a1))


def test_reject_records_the_decision(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    pid = run["proposals"][0]["id"]
    rejected = ag.api.post(
        ag.world.owner_a, f"/agent-proposals/{pid}/reject", {"note": "not needed"}
    ).json()
    assert (rejected["status"], rejected["decision_note"]) == ("rejected", "not needed")


def test_a_decision_is_final(ag: AG) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200
    for verb in ("approve", "reject"):
        again = ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/{verb}", {})
        assert again.status_code == 409 and error_code(again) == "proposal_already_decided"


def test_an_approver_of_another_branch_cannot_decide_it(ag: AG) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    # manager of A2 holds agent.approve, but only at A2: the proposal is not even visible to them
    response = ag.api.post(ag.manager_a2, f"/agent-proposals/{pid}/approve", {})
    assert response.status_code == 404
    assert _proposals(ag, ag.manager_a2) == []


def test_other_organization_cannot_see_or_decide(ag: AG) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    from tests.api_helpers import auth

    resp = ag.api.client.post(
        f"/api/v1/organizations/{ag.world.org_b}/agent-proposals/{pid}/approve",
        headers=auth(ag.keys, ag.world.owner_b),
        json={},
    )
    assert resp.status_code == 404


def test_proposal_that_names_a_permission_needs_it_from_the_approver(ag: AG, admin: Any) -> None:
    """example.refund needs refund.approve. Build an approver who has agent.approve but not refund.approve."""
    from tests.helpers import _grant, _person

    admin.execute(
        text(
            "INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) "
            "VALUES ('agent_approver_only', 'agent_approver_only', false, true) ON CONFLICT (key) DO NOTHING"
        )
    )
    for perm in ("agent.approve", "agent.read", "branch.read"):
        admin.execute(
            text(
                "INSERT INTO salonos.role_permissions (role_id, permission_id) SELECT r.id, p.id "
                "FROM salonos.roles r, salonos.permissions p WHERE r.key = 'agent_approver_only' AND p.key = :p "
                "ON CONFLICT DO NOTHING"
            ),
            {"p": perm},
        )
    approver = _person(admin, "approver_only")
    _grant(admin, approver, ag.world.org_a, "agent_approver_only", ag.world.branch_a1)
    admin.commit()

    run = ag.start(ag.world.manager_a1, "proposer")
    refund = next(p for p in run["proposals"] if p["action_key"] == "example.refund")
    plain = next(p for p in run["proposals"] if p["action_key"] == "example.change")
    denied = ag.api.post(approver, f"/agent-proposals/{refund['id']}/approve", {})
    assert denied.status_code == 403
    assert ag.api.post(approver, f"/agent-proposals/{plain['id']}/approve", {}).status_code == 200


def test_proposals_are_idempotent_per_run(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    assert len(run["proposals"]) == 2
    assert len(_proposals(ag)) == 2


def test_proposals_cannot_be_created_unless_the_run_is_running(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")  # completed now
    with (
        pytest.raises(Exception, match="row-level security|violates"),
        as_person(ag.database, ag.world.manager_a1) as (session, _),
    ):
        session.execute(
            text(
                "INSERT INTO salonos.agent_proposals (organization_id, branch_id, run_id, agent_key, action_key, "
                "summary, dedupe_key, requested_by) VALUES (:o, :b, :r, 'proposer', 'example.change', 'late', "
                "'late-key', :u)"
            ),
            {
                "o": ag.world.org_a,
                "b": ag.world.branch_a1,
                "r": uuid.UUID(run["id"]),
                "u": ag.world.manager_a1.profile_id,
            },
        )


def test_database_stops_a_self_approval_written_directly(ag: AG, admin: Any) -> None:
    """Row-level security hides the proposal from the UPDATE: zero rows change, nothing is raised, nothing is approved."""
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    with as_person(ag.database, ag.world.manager_a1) as (session, _):
        result = session.execute(
            text(
                "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = :u, decided_at = now() "
                "WHERE id = :p"
            ),
            {"u": ag.world.manager_a1.profile_id, "p": uuid.UUID(pid)},
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
    status = admin.execute(
        text("SELECT status FROM salonos.agent_proposals WHERE id = :p"), {"p": pid}
    ).scalar_one()
    assert status == "pending"
    # and the constraint holds for any writer, including the table owner: decided_by may never equal requested_by
    with pytest.raises(DBAPIError, match="ck_agent_proposals_self_decision"):
        admin.execute(
            text(
                "UPDATE salonos.agent_proposals SET status = 'approved', decided_by = requested_by, "
                "decided_at = now() WHERE id = :p"
            ),
            {"p": pid},
        )
    admin.rollback()


def test_database_refuses_changing_a_decided_proposal_or_its_content(ag: AG) -> None:
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][0]["id"]
    ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {})
    with (
        pytest.raises(DBAPIError),
        as_person(ag.database, ag.world.owner_a) as (session, _),
    ):
        session.execute(
            text("UPDATE salonos.agent_proposals SET status = 'rejected' WHERE id = :p"),
            {"p": uuid.UUID(pid)},
        )
    with (
        pytest.raises(DBAPIError),
        as_person(ag.database, ag.world.owner_a) as (session, _),
    ):
        session.execute(
            text("UPDATE salonos.agent_proposals SET summary = 'tampered' WHERE id = :p"),
            {"p": uuid.UUID(pid)},
        )


def test_no_application_code_path_executes_an_approved_proposal(ag: AG, admin: Any) -> None:
    """Approving changes only agent_proposals and audit_logs. Business tables stay exactly as they were."""
    business = (
        "invoices",
        "payments",
        "stock_movements",
        "salary_advances",
        "payroll_runs",
        "expenses",
    )

    def counts() -> list[Any]:
        return [
            admin.execute(text(f"SELECT count(*) FROM salonos.{t}")).scalar_one() for t in business
        ]

    before = counts()
    pid = ag.start(ag.world.manager_a1, "proposer")["proposals"][1]["id"]
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200
    assert counts() == before

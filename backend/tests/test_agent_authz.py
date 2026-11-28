"""Authorization, tenant/branch isolation and the tool allowlist. Roles come from the verified database, never the client."""

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.core.errors import ForbiddenError
from app.services.agents import run_service as runs
from tests.agent_helpers import AG, as_person, key
from tests.api_helpers import auth


# ---------------------------------------------------------------------------------------------- who may use agents
def test_only_owner_and_manager_hold_agent_permissions_today(admin: Any) -> None:
    """Checked on the seeded business roles (other tests may add throw-away custom roles to the shared database)."""
    seeded = (
        "owner",
        "branch_manager",
        "accountant",
        "receptionist",
        "staff",
        "customer",
        "delegate_staff_admin",
        "front_desk",
        "addon_billing_desk",
        "addon_booking_desk",
        "addon_financial_reports",
        "addon_hr",
        "addon_accountant",
    )
    rows = admin.execute(
        text(
            "SELECT r.key, array_agg(p.key ORDER BY p.key) FROM salonos.roles r "
            "JOIN salonos.role_permissions rp ON rp.role_id = r.id "
            "JOIN salonos.permissions p ON p.id = rp.permission_id "
            "WHERE p.key LIKE 'agent.%' AND r.key = ANY(:keys) GROUP BY r.key"
        ),
        {"keys": list(seeded)},
    ).all()
    assert dict(rows) == {
        "owner": ["agent.approve", "agent.configure", "agent.read", "agent.run"],
        "branch_manager": ["agent.approve", "agent.read", "agent.run"],
    }


@pytest.mark.parametrize(
    "who", ["accountant_a_all", "accountant_a_a2", "staff_a1", "customer_a", "no_access"]
)
def test_roles_without_agent_permissions_are_refused_everywhere(ag: AG, who: str) -> None:
    person = getattr(ag.world, who)
    assert ag.create(person, "echo").status_code == 403
    assert ag.api.get(person, "/agents").status_code == 403
    assert ag.api.get(person, "/agent-runs").status_code == 403
    assert ag.api.get(person, "/agent-proposals").status_code == 403
    some = uuid.uuid4()
    assert ag.api.get(person, f"/agent-runs/{some}").status_code == 403
    assert ag.api.post(person, f"/agent-runs/{some}/execute").status_code == 403
    assert ag.api.post(person, f"/agent-proposals/{some}/approve", {}).status_code == 403


def test_unauthenticated_requests_are_refused(ag: AG) -> None:
    assert ag.api.client.get(ag.api.url("/agents")).status_code == 401
    assert (
        ag.api.client.post(ag.run_url(ag.world.branch_a1), json={"agent_key": "echo"}).status_code
        == 401
    )


def test_owner_and_branch_manager_can_run_agents_in_their_scope(ag: AG) -> None:
    assert (
        ag.start(ag.world.owner_a, "runtime_probe", branch=ag.world.branch_a2)["status"]
        == "completed"
    )
    probe = ag.start(ag.world.manager_a1, "runtime_probe", branch=ag.world.branch_a1)
    assert probe["status"] == "completed" and probe["result"]["branch"] == "Test Branch A1"


# ---------------------------------------------------------------------------------------------- branch isolation
def test_manager_cannot_start_a_run_in_another_branch(ag: AG) -> None:
    response = ag.create(ag.world.manager_a1, "echo", branch=ag.world.branch_a2)
    assert response.status_code == 403


def test_branch_of_another_organization_is_never_usable(ag: AG) -> None:
    # owner of org A naming org B's branch in org A's path: the branch does not belong to the organization
    response = ag.create(ag.world.owner_a, "echo", branch=ag.world.branch_b1)
    assert response.status_code == 404
    # owner of org B cannot use org A's path at all
    assert ag.create(ag.world.owner_b, "echo", branch=ag.world.branch_a1).status_code == 403


def test_runs_of_another_branch_or_organization_are_invisible(ag: AG) -> None:
    mine = ag.start(ag.world.manager_a1, "echo", branch=ag.world.branch_a1)
    theirs = ag.start(ag.manager_a2, "echo", branch=ag.world.branch_a2)

    ids = {r["id"] for r in ag.api.get(ag.world.manager_a1, "/agent-runs").json()["items"]}
    assert mine["id"] in ids and theirs["id"] not in ids
    assert ag.api.get(ag.world.manager_a1, f"/agent-runs/{theirs['id']}").status_code == 404
    assert (
        ag.api.get(ag.world.manager_a1, "/agent-runs", branch_id=str(ag.world.branch_a2)).json()[
            "total"
        ]
        == 0
    )

    owner_ids = {r["id"] for r in ag.api.get(ag.world.owner_a, "/agent-runs").json()["items"]}
    assert {mine["id"], theirs["id"]} <= owner_ids

    # the other organization's owner sees none of it, and cannot address org A's run through its own org path
    other = ag.api.client.get(
        f"/api/v1/organizations/{ag.world.org_b}/agent-runs",
        headers=auth(ag.keys, ag.world.owner_b),
    )
    assert other.status_code == 200 and other.json()["total"] == 0
    cross = ag.api.client.get(
        f"/api/v1/organizations/{ag.world.org_b}/agent-runs/{mine['id']}",
        headers=auth(ag.keys, ag.world.owner_b),
    )
    assert cross.status_code == 404
    assert (
        ag.api.client.get(
            f"/api/v1/organizations/{ag.world.org_a}/agent-runs/{mine['id']}",
            headers=auth(ag.keys, ag.world.owner_b),
        ).status_code
        == 403
    )


def test_another_person_cannot_execute_or_retry_my_run(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    # the owner can SEE it (agent.read) but did not start it
    assert ag.api.get(ag.world.owner_a, f"/agent-runs/{run['id']}").status_code == 200
    forbidden = ag.execute(ag.world.owner_a, run["id"])
    assert forbidden.status_code == 403
    assert ag.calls.executed == 0
    failed = ag.start(ag.world.manager_a1, "crash")
    assert ag.api.post(ag.world.owner_a, f"/agent-runs/{failed['id']}/retry").status_code == 403


def test_a_manager_of_another_branch_cannot_cancel_but_the_branch_approver_can(ag: AG) -> None:
    run = ag.create(ag.world.manager_a1, "echo").json()
    assert (
        ag.api.post(ag.manager_a2, f"/agent-runs/{run['id']}/cancel").status_code == 404
    )  # not even visible
    cancelled = ag.api.post(ag.world.owner_a, f"/agent-runs/{run['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"


def test_run_scope_comes_from_the_path_and_database_not_from_headers(ag: AG) -> None:
    response = ag.api.client.post(
        ag.run_url(ag.world.branch_a1),
        headers={
            **auth(ag.keys, ag.world.manager_a1),
            "Idempotency-Key": key(),
            "X-Organization-Id": str(ag.world.org_b),
            "X-Branch-Id": str(ag.world.branch_a2),
        },
        json={"agent_key": "echo"},
    )
    assert response.status_code == 201
    assert response.json()["organization_id"] == str(ag.world.org_a)
    assert response.json()["branch_id"] == str(ag.world.branch_a1)


def test_row_level_security_blocks_inserting_a_run_for_someone_else_or_another_branch(
    ag: AG,
) -> None:
    w = ag.world
    sql = (
        "INSERT INTO salonos.agent_runs (id, organization_id, branch_id, agent_key, agent_version, requested_by, "
        "idempotency_key) VALUES (gen_random_uuid(), :o, :b, 'echo', '1.0.0', :r, :k)"
    )
    for who, branch, requester in (
        (w.manager_a1, w.branch_a2, w.manager_a1.profile_id),  # other branch
        (w.manager_a1, w.branch_a1, w.owner_a.profile_id),  # pretending to be someone else
        (w.staff_a1, w.branch_a1, w.staff_a1.profile_id),  # no agent.run
    ):
        with (
            pytest.raises(Exception, match="row-level security|violates"),
            as_person(ag.database, who) as (session, _),
        ):
            session.execute(text(sql), {"o": w.org_a, "b": branch, "r": requester, "k": key()})


def test_service_layer_refuses_without_trusting_the_route(ag: AG) -> None:
    """The service re-checks the grant itself, so a route that forgot its guard still fails closed."""
    w = ag.world
    with as_person(ag.database, w.staff_a1) as (session, ctx), pytest.raises(ForbiddenError):
        runs.create_run(
            session,
            ctx,
            ag.registry,
            organization_id=w.org_a,
            branch_id=w.branch_a1,
            agent_key="echo",
            idempotency_key=key(),
            input_data={},
        )


# ---------------------------------------------------------------------------------------------- tool allowlist
def test_tool_not_on_the_allowlist_is_denied_and_recorded(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "not_allowlisted")
    assert (run["status"], run["error_code"]) == ("failed", "tool_denied")
    call = run["tool_calls"][0]
    assert (call["tool_key"], call["outcome"], call["error_code"]) == (
        "test.echo",
        "denied",
        "not_in_allowlist",
    )


def test_unknown_tool_is_denied_and_recorded(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "unknown_tool")
    assert run["error_code"] == "tool_denied"
    assert run["tool_calls"][0]["error_code"] == "unknown_tool"


def test_allowlisted_tool_still_needs_the_callers_permission_at_the_branch(
    ag: AG, admin: Any
) -> None:
    """test.stock needs inventory.read. Strip nothing: the manager holds it, so grant a role that lacks it."""
    from tests.helpers import _grant, _person

    # a custom role with agent.run + branch.read but NOT inventory.read
    admin.execute(
        text(
            "INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) "
            "VALUES ('agent_only_test', 'agent_only_test', false, true) ON CONFLICT (key) DO NOTHING"
        )
    )
    for perm in ("agent.run", "agent.read", "branch.read"):
        admin.execute(
            text(
                "INSERT INTO salonos.role_permissions (role_id, permission_id) SELECT r.id, p.id "
                "FROM salonos.roles r, salonos.permissions p WHERE r.key = 'agent_only_test' AND p.key = :p "
                "ON CONFLICT DO NOTHING"
            ),
            {"p": perm},
        )
    limited = _person(admin, "agent_only")
    _grant(admin, limited, ag.world.org_a, "agent_only_test", ag.world.branch_a1)
    admin.commit()

    denied = ag.start(limited, "needs_inventory")
    assert (denied["status"], denied["error_code"]) == ("failed", "tool_denied")
    assert denied["tool_calls"][0]["error_code"] == "permission"
    # the same agent works for a manager, who does hold the permission
    assert ag.start(ag.world.manager_a1, "needs_inventory")["status"] == "completed"


def test_denied_tool_calls_reach_the_audit_log(ag: AG, admin: Any) -> None:
    run = ag.start(ag.world.manager_a1, "not_allowlisted")
    rows = admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.tool.denied' AND resource_id = :r"
        ),
        {"r": run["id"]},
    ).all()
    assert len(rows) == 1 and rows[0][0]["reason"] == "not_in_allowlist"


def test_proposing_an_undeclared_action_is_denied(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "undeclared_proposal")
    assert (run["status"], run["error_code"]) == ("failed", "proposal_denied")
    assert run["proposals"] == []

"""Executor for approved agent proposals: only approved, unexpired, unmodified proposals run, once, as a permitted human,
through the existing purchasing service, and every attempt is recorded."""

from __future__ import annotations

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.permissions import Perm
from app.services.agents import executor
from app.services.agents.registry import ActionSpec, AgentDefinition
from tests.agent_helpers import AG
from tests.api_helpers import Api, error_code, make_product
from tests.helpers import Person

ACTION = "inventory.reorder_review"


@pytest.fixture
def product(ag: AG) -> dict[str, Any]:
    return make_product(ag.api, ag.world.owner_a, "Executor Test Colour", "g")


@pytest.fixture
def supplier(ag: AG) -> str:
    created = ag.api.post(ag.world.owner_a, "/suppliers", {"name": "Executor Test Supplier"})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def _register(ag: AG, product_id: str) -> None:
    """A test agent that proposes exactly what the real Inventory Agent proposes (a reorder REVIEW, no quantity)."""

    def propose(rt: Any) -> dict[str, Any]:
        proposal = rt.propose(
            ACTION,
            "Review reorder (test)",
            {"product_id": product_id, "quantity": None},
            dedupe_key=product_id,
        )
        return {"proposal_id": str(proposal.id)}

    ag.registry.register_agent(
        AgentDefinition(
            key="reorder_proposer",
            name="Reorder Proposer",
            description="test",
            version="1.0.0",
            handler=propose,
            proposable_actions={
                ACTION: ActionSpec(Perm.INVENTORY_PURCHASE_CREATE, "consequential")
            },
        )
    )
    ag.enable("reorder_proposer")


def _proposal(
    ag: AG, product_id: str, *, approve: bool | None = True, starter: Person | None = None
) -> str:
    _register(ag, product_id)
    run = ag.start(starter or ag.world.manager_a1, "reorder_proposer")
    proposal_id = str(run["result"]["proposal_id"])
    if approve is not None:
        verb = "approve" if approve else "reject"
        done = ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal_id}/{verb}", {})
        assert done.status_code == 200, done.text
    return proposal_id


def _execute(
    ag: AG,
    who: Person,
    proposal_id: str,
    params: dict[str, Any] | None = None,
    api: Api | None = None,
) -> Any:
    return (api or ag.api).post(
        who, f"/agent-proposals/{proposal_id}/execute", {"parameters": params or {}}
    )


def good(supplier: str, **over: Any) -> dict[str, Any]:
    return {"supplier_id": supplier, "quantity": "500", "unit": "g", "unit_cost": "0.4000", **over}


TABLES = (
    "purchase_orders",
    "purchase_order_lines",
    "stock_movements",
    "agent_proposal_executions",
)
_BASE: dict[str, int] = {}


def _raw(ag: AG, table: str) -> int:
    return int(ag.admin.execute(text(f"SELECT count(*) FROM salonos.{table}")).scalar_one())  # noqa: S608


@pytest.fixture(autouse=True)
def _baseline(ag: AG) -> None:
    """The database persists between tests, so every count below is relative to this test's starting point."""
    _BASE.update({t: _raw(ag, t) for t in TABLES})


def count(ag: AG, table: str) -> int:
    return _raw(ag, table) - _BASE[table]


def test_an_approved_proposal_becomes_a_draft_purchase_order_and_nothing_else(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    stock_before = count(ag, "stock_movements")
    done = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert done.status_code == 201, done.text
    body = done.json()
    assert (body["status"], body["attempt"], body["result_type"]) == (
        "succeeded",
        1,
        "purchase_order",
    )
    order = ag.admin.execute(
        text("SELECT status, supplier_id, created_by FROM salonos.purchase_orders WHERE id = :i"),
        {"i": body["result_id"]},
    ).one()
    assert order.status == "draft" and str(order.supplier_id) == supplier
    assert (
        order.created_by == ag.world.owner_a.profile_id
    )  # made by the human, with the human's permissions
    assert count(ag, "stock_movements") == stock_before  # a draft order moves no stock
    proposal = ag.admin.execute(
        text("SELECT action_key, branch_id, payload FROM salonos.agent_proposals WHERE id = :i"),
        {"i": pid},
    ).one()
    expected = hashlib.sha256(
        json.dumps(
            {
                "action": proposal.action_key,
                "branch": str(proposal.branch_id),
                "payload": proposal.payload,
            },
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    assert body["payload_hash"] == expected
    audit = ag.admin.execute(
        text(
            "SELECT metadata FROM salonos.audit_logs WHERE action = 'agent.proposal.executed' AND resource_id = :i"
        ),
        {"i": pid},
    ).one()[0]
    assert audit["result_id"] == body["result_id"] and audit["attempt"] == 1
    listed = ag.api.get(ag.world.owner_a, f"/agent-proposals/{pid}/executions").json()
    assert [r["status"] for r in listed] == ["succeeded"]


@pytest.mark.parametrize("approve", [None, False])
def test_a_pending_or_rejected_proposal_never_runs(
    ag: AG, product: dict[str, Any], supplier: str, approve: bool | None
) -> None:
    pid = _proposal(ag, product["id"], approve=approve)
    response = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert response.status_code == 409 and error_code(response) == "agent_proposal_not_approved"
    assert count(ag, "purchase_orders") == 0 and count(ag, "agent_proposal_executions") == 0


def test_the_executor_must_hold_the_permissions_at_the_proposals_branch(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    for who in (ag.manager_a2, ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        response = _execute(ag, who, pid, good(supplier))
        assert response.status_code in (403, 404), (who, response.text)
    assert count(ag, "purchase_orders") == 0 and count(ag, "agent_proposal_executions") == 0


def test_another_organization_cannot_execute_or_see_the_proposal(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    other = Api(ag.api.client, ag.keys, ag.world.org_b)
    response = _execute(ag, ag.world.owner_b, pid, good(supplier), api=other)
    assert response.status_code in (403, 404)
    assert other.get(ag.world.owner_b, f"/agent-proposals/{pid}/executions").status_code in (
        403,
        404,
    )
    assert count(ag, "purchase_orders") == 0


def test_an_expired_approval_is_refused(
    ag: AG, product: dict[str, Any], supplier: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = _proposal(ag, product["id"])
    monkeypatch.setattr(
        executor, "get_settings", lambda: SimpleNamespace(agent_approval_ttl_hours=0)
    )
    response = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert response.status_code == 409 and error_code(response) == "agent_proposal_expired"
    assert count(ag, "purchase_orders") == 0


def test_a_second_execution_is_refused_and_creates_no_second_order(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    assert _execute(ag, ag.world.owner_a, pid, good(supplier)).status_code == 201
    again = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert again.status_code == 409 and error_code(again) == "agent_proposal_already_executed"
    assert count(ag, "purchase_orders") == 1 and count(ag, "agent_proposal_executions") == 1


def test_concurrent_executions_create_exactly_one_order(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = sorted(
            r.status_code
            for r in pool.map(
                lambda _i: _execute(ag, ag.world.owner_a, pid, good(supplier)), range(4)
            )
        )
    assert codes.count(201) == 1 and set(codes) <= {201, 409}, codes
    assert count(ag, "purchase_orders") == 1
    assert count(ag, "agent_proposal_executions") == 1


def test_a_failed_attempt_changes_nothing_is_recorded_and_can_be_retried(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    failed = _execute(ag, ag.world.owner_a, pid, good(str(uuid.uuid4())))  # an unknown supplier
    assert failed.status_code == 422, failed.text
    assert failed.json()["status"] == "failed" and failed.json()["error_code"]
    assert count(ag, "purchase_orders") == 0
    ok = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert ok.status_code == 201 and ok.json()["attempt"] == 2
    rows = ag.api.get(ag.world.owner_a, f"/agent-proposals/{pid}/executions").json()
    assert [(r["attempt"], r["status"]) for r in rows] == [(1, "failed"), (2, "succeeded")]
    assert count(ag, "purchase_orders") == 1


def test_a_failure_after_the_order_row_exists_rolls_the_whole_effect_back(
    ag: AG, supplier: str
) -> None:
    # the product in the proposal does not exist: the order header is written first, then the line fails
    pid = _proposal(ag, str(uuid.uuid4()))
    failed = _execute(ag, ag.world.owner_a, pid, good(supplier))
    assert failed.status_code == 422 and failed.json()["status"] == "failed"
    assert count(ag, "purchase_orders") == 0 and count(ag, "purchase_order_lines") == 0
    assert count(ag, "agent_proposal_executions") == 1  # the attempt itself is still on record


def test_invalid_parameters_are_rejected_before_anything_is_recorded(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    for params in (
        {},
        good(supplier, quantity="0"),
        good(supplier, unit="barrel"),
        {**good(supplier), "product_id": str(uuid.uuid4())},
    ):
        response = _execute(ag, ag.world.owner_a, pid, params)
        assert response.status_code == 422, (params, response.text)
    assert count(ag, "agent_proposal_executions") == 0 and count(ag, "purchase_orders") == 0


def test_an_action_without_an_executor_is_refused(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "proposer")
    proposal = next(p for p in run["proposals"] if p["action_key"] == "example.change")
    assert (
        ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal['id']}/approve", {}).status_code
        == 200
    )
    response = _execute(ag, ag.world.owner_a, proposal["id"], {})
    assert response.status_code == 422 and error_code(response) == "agent_proposal_not_executable"


def test_the_database_protects_the_approved_payload_and_the_execution_trail(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    pid = _proposal(ag, product["id"])
    assert _execute(ag, ag.world.owner_a, pid, good(supplier)).status_code == 201
    for sql in (
        'UPDATE salonos.agent_proposals SET payload = \'{"product_id": "x"}\'::jsonb WHERE id = :i',
        "UPDATE salonos.agent_proposal_executions SET status = 'failed', error_code = 'x', result_id = NULL WHERE proposal_id = :i",
        "DELETE FROM salonos.agent_proposal_executions WHERE proposal_id = :i",
    ):
        with pytest.raises(DBAPIError):
            ag.admin.execute(text(sql), {"i": pid})
        ag.admin.rollback()


# ------------------------------------------------------------------------------------------ reorder limit (C4 fixes 5)
def _set_reorder_limit(ag: AG, value: str | None) -> None:
    ag.admin.execute(
        text(
            "UPDATE salonos.finance_settings SET reorder_manager_limit = :v WHERE organization_id = :o"
        ),
        {"v": value, "o": ag.world.org_a},
    )
    ag.admin.commit()


def test_with_no_reorder_limit_set_only_the_admin_approves_and_the_manager_is_refused(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    from tests.api_helpers import add_custom_role

    _set_reorder_limit(ag, None)
    # a second non-Admin approver at the branch (a branch has one Manager, so a custom role stands in)
    other_manager = add_custom_role(
        ag.admin,
        ag.world,
        key="reorder_second_approver",
        permissions=[
            "agent.approve",
            "agent.read",
            "inventory.purchase.create",
            "organization.read",
        ],
        branch=ag.world.branch_a1,
        label="reorder_second_approver",
    )
    pid = _proposal(ag, product["id"], approve=None)  # started by the first Manager
    refused = ag.api.post(other_manager, f"/agent-proposals/{pid}/approve", {})
    assert refused.status_code == 403 and error_code(refused) == "proposal_decision_denied"
    assert "reorder limit" in refused.json()["error"]["message"]
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200


def test_the_admin_can_set_the_reorder_limit_and_a_manager_then_stays_inside_it(
    ag: AG, product: dict[str, Any], supplier: str
) -> None:
    settings = ag.api.get(ag.world.owner_a, "/finance/settings").json()["organization"]
    assert settings["reorder_manager_limit"] is None  # nothing is invented
    body = {
        "payroll_processing_day": settings["payroll_processing_day"],
        "salary_divisor": settings["salary_divisor"],
        "manager_expense_limit": settings["manager_expense_limit"],
        "advance_limit_percent": settings["advance_limit_percent"],
        "reorder_manager_limit": "1000.00",
    }
    assert ag.api.put(ag.world.manager_a1, "/finance/settings", body).status_code == 403
    assert ag.api.put(ag.world.owner_a, "/finance/settings", body).status_code == 200
    pid = _proposal(ag, product["id"], approve=None, starter=ag.world.owner_a)
    # the Manager may now approve it (the Admin started the run) and execute inside the limit only
    assert (
        ag.api.post(ag.world.manager_a1, f"/agent-proposals/{pid}/approve", {}).status_code == 200
    )
    too_big = _execute(
        ag, ag.world.manager_a1, pid, good(supplier, quantity="5000")
    )  # 5000 x 0.4 = 2000
    assert too_big.status_code in (403, 422) or too_big.json().get("status") == "failed"
    assert count(ag, "purchase_orders") == 0
    no_cost = _execute(ag, ag.world.manager_a1, pid, good(supplier, unit_cost=None))
    assert no_cost.status_code in (403, 422) or no_cost.json().get("status") == "failed"
    assert count(ag, "purchase_orders") == 0
    inside = _execute(ag, ag.world.manager_a1, pid, good(supplier))  # 500 x 0.4 = 200
    assert inside.status_code == 201, inside.text
    assert count(ag, "purchase_orders") == 1

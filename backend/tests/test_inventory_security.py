"""Inventory permissions and isolation across every endpoint family: roles, branches and organizations."""

from datetime import date
from typing import Any

import pytest

from tests.api_helpers import Api
from tests.helpers import Person, World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, entry, post_key, stock

TODAY = str(date.today())


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


@pytest.fixture
def seeded(api: Api, world: World, p7: P7) -> P7:
    """Stock at BOTH branches so any leak across branches would show."""
    for branch in (world.branch_a1, world.branch_a2):
        stock(api, world.owner_a, branch, entry("opening", p7.colour, "100"))
        stock(api, world.owner_a, branch, entry("wastage", p7.colour, "5", reason="seed spill"))
    return p7


def ok(response: Any) -> bool:
    return bool(response.status_code == 200)


def people(world: World, p4: P4, p7: P7) -> dict[str, Person]:
    return {
        "owner": world.owner_a,
        "manager_a1": world.manager_a1,
        "manager_a2": p7.manager_a2,
        "accountant_all": world.accountant_a_all,
        "accountant_a2": world.accountant_a_a2,
        "reception": p4.reception,
        "staff": world.staff_a1,
        "customer": world.customer_a,
        "no_access": world.no_access,
        "owner_b": world.owner_b,
    }


VIEWERS = {"owner", "manager_a1", "manager_a2", "accountant_all", "accountant_a2"}


# --------------------------------------------------------------------------- one matrix across the read endpoints
def test_read_endpoint_matrix(api: Api, world: World, p4: P4, seeded: P7) -> None:
    cast = people(world, p4, seeded)
    reads = {
        "/inventory/overview": VIEWERS,
        "/inventory/products": VIEWERS,
        "/stock/movements": VIEWERS,
        "/stock/batches": VIEWERS,
        "/purchase-orders": VIEWERS,
        "/goods-receipts": VIEWERS,
        "/transfers": VIEWERS,
        "/inventory/branches": VIEWERS,
        "/consumption": VIEWERS,
        "/suppliers": {"owner", "manager_a1", "manager_a2", "accountant_all", "accountant_a2"},
        "/inventory/imports": {"owner", "manager_a1", "manager_a2"},
        "/inventory/settings": VIEWERS | {"reception"},  # the biller needs the retail posting rule
    }
    for path, allowed in reads.items():
        for name, person in cast.items():
            response = api.get(person, path)
            assert ok(response) == (name in allowed), (path, name, response.status_code)
    report = "/inventory/reports/movements"
    for name, person in cast.items():
        got = ok(api.get(person, report, date_from=TODAY, date_to=TODAY))
        assert got == (
            name in {"owner", "manager_a1", "manager_a2", "accountant_all", "accountant_a2"}
        ), (report, name)


def test_write_endpoint_matrix(api: Api, world: World, p4: P4, seeded: P7) -> None:
    cast = people(world, p4, seeded)
    only_owner = {"owner"}
    for name, person in cast.items():
        assert ok(api.put(person, "/inventory/settings", {"expiry_alert_days": 30})) == (
            name in only_owner
        ), ("settings", name)
        assert (
            api.post(person, "/suppliers", {"name": f"Test Supplier {name}"}).status_code == 201
        ) == (name in only_owner), ("supplier", name)
        assert ok(
            api.put(
                person,
                f"/inventory/products/{seeded.colour}/profile",
                {"category": "Test Category"},
            )
        ) == (name in only_owner), ("profile", name)
    branch_a1_managers = {"owner", "manager_a1"}
    for name, person in cast.items():
        a1 = world.branch_a1
        assert (
            stock(api, person, a1, entry("opening", seeded.cream_ml, "1", "ml")).status_code == 201
        ) == (name in branch_a1_managers), ("stock", name)
        assert ok(
            api.put(
                person,
                f"/branches/{a1}/inventory/products/{seeded.colour}/settings",
                {"min_stock": "1"},
            )
        ) == (name in branch_a1_managers), ("threshold", name)
        body = {
            "supplier_id": seeded.supplier,
            "lines": [{"product_id": seeded.colour, "quantity": "1", "unit": "g"}],
        }
        assert (
            post_key(api, person, f"/branches/{a1}/purchase-orders", body).status_code == 201
        ) == (name in branch_a1_managers), ("po", name)
        receipt = {
            "received_on": TODAY,
            "lines": [{"product_id": seeded.colour, "quantity": "1", "unit": "g"}],
        }
        assert (
            post_key(api, person, f"/branches/{a1}/goods-receipts", receipt).status_code == 201
        ) == (name in branch_a1_managers), ("receipt", name)
        transfer = {
            "to_branch_id": str(world.branch_a2),
            "lines": [{"product_id": seeded.colour, "quantity": "1", "unit": "g"}],
        }
        assert (
            post_key(api, person, f"/branches/{a1}/transfers", transfer).status_code == 201
        ) == (name in branch_a1_managers), ("transfer", name)


# --------------------------------------------------------------------------- no cross-branch leakage
def test_a_branch_manager_sees_only_their_own_branch_everywhere(
    api: Api, world: World, p4: P4, seeded: P7
) -> None:
    a2 = seeded.manager_a2
    own = api.get(a2, "/stock/movements", limit=200).json()
    assert own["total"] == 2 and {m["branch_id"] for m in own["items"]} == {str(world.branch_a2)}
    forbidden = api.get(a2, "/stock/movements", branch_id=str(world.branch_a1))
    assert forbidden.status_code in (403, 404)
    mine = {
        r["product_id"]: r for r in api.get(a2, "/inventory/products", limit=200).json()["items"]
    }
    assert (
        mine[seeded.colour]["quantity"] == "95.000"
    )  # NOT 190: the consolidated list is narrowed to the manager's branch
    assert api.get(a2, "/inventory/products", branch_id=str(world.branch_a1)).status_code in (
        403,
        404,
    )
    detail = api.get(a2, f"/inventory/products/{seeded.colour}").json()
    assert [lv["branch_id"] for lv in detail["levels"]] == [str(world.branch_a2)]
    dash = api.get(a2, "/inventory/overview").json()
    assert [b["branch_id"] for b in dash["branches"]] == [str(world.branch_a2)]
    assert {m["branch_id"] for m in dash["recent_movements"]} == {str(world.branch_a2)}
    # the owner sees both and the consolidated sum
    both = api.get(world.owner_a, "/inventory/overview").json()
    assert {b["branch_id"] for b in both["branches"]} == {
        str(world.branch_a1),
        str(world.branch_a2),
    }
    total = {
        r["product_id"]: r
        for r in api.get(world.owner_a, "/inventory/products", limit=200).json()["items"]
    }
    assert total[seeded.colour]["quantity"] == "190.000"
    # accountants follow their assignment
    assert [
        b["branch_id"]
        for b in api.get(world.accountant_a_a2, "/inventory/overview").json()["branches"]
    ] == [str(world.branch_a2)]
    assert {
        b["branch_id"]
        for b in api.get(world.accountant_a_all, "/inventory/overview").json()["branches"]
    } == {str(world.branch_a1), str(world.branch_a2)}


def test_orders_receipts_and_batches_do_not_leak_between_branches(
    api: Api, world: World, p4: P4, seeded: P7
) -> None:
    body = {
        "supplier_id": seeded.supplier,
        "lines": [{"product_id": seeded.colour, "quantity": "10", "unit": "g"}],
    }
    order = post_key(
        api, world.manager_a1, f"/branches/{world.branch_a1}/purchase-orders", body
    ).json()
    receipt = post_key(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/goods-receipts",
        {
            "received_on": TODAY,
            "lines": [
                {
                    "product_id": seeded.colour,
                    "quantity": "10",
                    "unit": "g",
                    "batch": {"batch_code": "TEST-LEAK"},
                }
            ],
        },
    )
    assert receipt.status_code == 201
    a2 = seeded.manager_a2
    assert (
        api.get(a2, "/purchase-orders").json()["total"] == 0
        and api.get(a2, f"/purchase-orders/{order['id']}").status_code == 404
    )
    assert api.get(a2, "/goods-receipts").json()["total"] == 0
    assert api.get(a2, "/stock/batches").json() == []
    assert api.post(a2, f"/purchase-orders/{order['id']}/place").status_code in (403, 404)
    assert api.post(
        a2, f"/purchase-orders/{order['id']}/cancel", {"reason": "not mine"}
    ).status_code in (403, 404)
    assert api.get(a2, "/stock/batches", branch_id=str(world.branch_a1)).status_code in (403, 404)
    reverse_foreign = post_key(
        api,
        a2,
        f"/stock/movements/{receipt.json()['lines'][0]['movement_id']}/reverse",
        {"reason": "not mine"},
    )
    assert reverse_foreign.status_code in (403, 404)


def test_another_tenant_sees_and_changes_nothing(
    api: Api, world: World, p4: P4, seeded: P7
) -> None:
    other = Api(api.client, api.keys, world.org_b)
    for path in (
        "/inventory/overview",
        "/inventory/products",
        "/stock/movements",
        "/purchase-orders",
        "/transfers",
        "/suppliers",
    ):
        response = other.get(world.owner_b, path)
        assert ok(response), path  # their own (empty) organization works
        body = response.json()
        items = body.get("items", body.get("branches", [])) if isinstance(body, dict) else body
        assert not items or path == "/inventory/overview", path
    # org A's endpoints refuse org B's owner outright
    for path in ("/inventory/overview", "/stock/movements", "/purchase-orders", "/suppliers"):
        assert api.get(world.owner_b, path).status_code in (403, 404), path
    mine = api.get(world.owner_a, "/stock/movements").json()["items"][0]
    assert api.post(
        world.owner_b, f"/stock/movements/{mine['id']}/reverse", {"reason": "cross tenant"}
    ).status_code in (403, 404)
    assert stock(
        other, world.owner_b, world.branch_a1, entry("opening", seeded.colour, "1")
    ).status_code in (403, 404)
    # a product of org A cannot be used by org B's branch
    assert stock(
        other, world.owner_b, world.branch_b1, entry("opening", seeded.colour, "1")
    ).status_code in (404, 422)


def test_idempotency_keys_are_per_organization_and_validated(
    api: Api, world: World, seeded: P7
) -> None:
    bad = post_key(
        api,
        world.owner_a,
        f"/branches/{world.branch_a1}/stock/entries",
        entry("opening", seeded.cream_ml, "1", "ml"),
        "short",
    )
    assert bad.status_code == 422
    other = Api(api.client, api.keys, world.org_b)
    k = "shared-key-123456"
    first = stock(
        api, world.owner_a, world.branch_a1, entry("opening", seeded.cream_ml, "1", "ml"), k
    )
    assert first.status_code == 201
    stranger = post_key(
        other,
        world.owner_b,
        f"/branches/{world.branch_b1}/stock/entries",
        entry("opening", seeded.cream_ml, "1", "ml"),
        k,
    )
    assert stranger.status_code in (403, 404, 422)  # never answers with org A's result


def test_error_bodies_leak_no_database_details(api: Api, world: World, seeded: P7) -> None:
    response = stock(
        api, world.owner_a, world.branch_a1, entry("opening", seeded.colour, "5", "ml")
    )
    text_ = response.text.lower()
    assert response.status_code == 422
    for needle in ("salonos.", "psycopg", "sqlstate", "violates", "constraint", "traceback"):
        assert needle not in text_

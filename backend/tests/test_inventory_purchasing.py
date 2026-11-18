"""Suppliers, purchase orders, goods receipts (stock inward), batches and expiry, and branch transfers."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, entry, key, level, post_key, stock

D = Decimal
TODAY = date.today()


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def po_body(p7: P7, lines: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "supplier_id": p7.supplier,
        "reference": "TEST-PO-1",
        "lines": lines
        or [{"product_id": p7.colour, "quantity": "1000", "unit": "g", "unit_cost": "0.5000"}],
    }
    body.update(extra)
    return body


def make_po(api: Api, who: Any, world: World, p7: P7, **extra: Any) -> dict[str, Any]:
    response = post_key(
        api, who, f"/branches/{world.branch_a1}/purchase-orders", po_body(p7, **extra)
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def receive(
    api: Api,
    who: Any,
    world: World,
    body: dict[str, Any],
    branch: Any = None,
    idem: str | None = None,
) -> Any:
    return post_key(api, who, f"/branches/{branch or world.branch_a1}/goods-receipts", body, idem)


# --------------------------------------------------------------------------- suppliers
def test_suppliers_are_owner_managed_unique_and_readable_by_purchasing_roles(
    api: Api, world: World, p7: P7
) -> None:
    created = api.post(
        world.owner_a, "/suppliers", {"name": "Test Supplier Two", "phone": "+91 90000 00001"}
    )
    assert created.status_code == 201 and created.json()["status"] == "active"
    dup = api.post(world.owner_a, "/suppliers", {"name": "  test supplier two "})
    assert dup.status_code == 409
    sid = created.json()["id"]
    edited = api.patch(
        world.owner_a, f"/suppliers/{sid}", {"status": "inactive", "notes": "closed"}
    )
    assert edited.json()["status"] == "inactive" and edited.json()["notes"] == "closed"
    # the manager can read suppliers (to raise orders) but not manage them
    assert api.get(world.manager_a1, "/suppliers").json()["total"] >= 2
    assert api.post(world.manager_a1, "/suppliers", {"name": "Nope"}).status_code in (403, 404)
    assert api.patch(world.manager_a1, f"/suppliers/{sid}", {"notes": "x"}).status_code in (
        403,
        404,
    )
    for person in (world.staff_a1, world.customer_a, world.no_access):
        assert api.get(person, "/suppliers").status_code in (403, 404)


def test_no_supplier_or_cost_is_invented(api: Api, world: World, admin: Connection) -> None:
    count = admin.execute(
        text("SELECT count(*) FROM salonos.suppliers WHERE organization_id = :o"),
        {"o": world.org_b},
    ).scalar_one()
    assert count == 0
    assert api.get(world.owner_a, "/purchase-orders").json()["total"] == 0


# --------------------------------------------------------------------------- purchase orders and receipts
def test_a_purchase_order_does_not_change_stock_until_goods_are_received(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    order = make_po(api, world.manager_a1, world, p7)
    assert order["status"] == "draft" and order["fulfilment"] == "none"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "0.000"
    placed = api.post(world.manager_a1, f"/purchase-orders/{order['id']}/place")
    assert placed.json()["status"] == "ordered" and placed.json()["ordered_on"]
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "0.000"  # still nothing
    assert (
        api.post(world.manager_a1, f"/purchase-orders/{order['id']}/place").status_code == 200
    )  # idempotent
    # and no payment or expense is created by purchasing (Phase 8 owns expenses)
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.payments WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
        == 0
    )


def test_partial_then_complete_receipt_raises_stock_only_when_confirmed(
    api: Api, world: World, p7: P7
) -> None:
    order = make_po(api, world.manager_a1, world, p7, place=True)
    line = order["lines"][0]
    first = receive(
        api,
        world.manager_a1,
        world,
        {
            "purchase_order_id": order["id"],
            "reference": "TEST-INV-77",
            "received_on": str(TODAY),
            "lines": [{"purchase_order_line_id": line["id"], "quantity": "400", "unit": "g"}],
        },
    )
    assert first.status_code == 201, first.text
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "400.000"
    mid = api.get(world.manager_a1, f"/purchase-orders/{order['id']}").json()
    assert mid["fulfilment"] == "partial"
    assert (
        mid["lines"][0]["received_base_quantity"],
        mid["lines"][0]["outstanding_base_quantity"],
    ) == ("400.000", "600.000")
    second = receive(
        api,
        world.manager_a1,
        world,
        {
            "purchase_order_id": order["id"],
            "received_on": str(TODAY),
            "lines": [{"purchase_order_line_id": line["id"], "quantity": "0.6", "unit": "kg"}],
        },
    )
    assert second.status_code == 201
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "1000.000"
    assert (
        api.get(world.manager_a1, f"/purchase-orders/{order['id']}").json()["fulfilment"]
        == "complete"
    )
    # the receipt kept who, when, the supplier reference and the cost that was supplied
    receipt = first.json()
    assert receipt["reference"] == "TEST-INV-77" and receipt["received_by"] == str(
        world.manager_a1.profile_id
    )
    assert receipt["lines"][0]["unit_cost"] == "0.5000"
    inward = api.get(
        world.manager_a1, "/stock/movements", branch_id=str(world.branch_a1), movement_type="inward"
    ).json()
    assert inward["total"] == 2 and all(
        m["reference_type"] == "goods_receipt" for m in inward["items"]
    )


def test_over_receipt_is_allowed_but_flagged(api: Api, world: World, p7: P7) -> None:
    order = make_po(api, world.manager_a1, world, p7, place=True)
    done = receive(
        api,
        world.manager_a1,
        world,
        {
            "purchase_order_id": order["id"],
            "received_on": str(TODAY),
            "lines": [
                {"purchase_order_line_id": order["lines"][0]["id"], "quantity": "1500", "unit": "g"}
            ],
        },
    )
    assert done.status_code == 201
    assert (
        api.get(world.manager_a1, f"/purchase-orders/{order['id']}").json()["fulfilment"] == "over"
    )


def test_receiving_rules(api: Api, world: World, p7: P7) -> None:
    draft = make_po(api, world.manager_a1, world, p7)
    line = draft["lines"][0]
    base = {"purchase_order_id": draft["id"], "received_on": str(TODAY)}
    assert (
        receive(
            api,
            world.manager_a1,
            world,
            {
                **base,
                "lines": [{"purchase_order_line_id": line["id"], "quantity": "5", "unit": "g"}],
            },
        ).status_code
        == 422
    )  # draft
    api.post(world.manager_a1, f"/purchase-orders/{draft['id']}/place")
    wrong_unit = receive(
        api,
        world.manager_a1,
        world,
        {**base, "lines": [{"purchase_order_line_id": line["id"], "quantity": "5", "unit": "ml"}]},
    )
    assert wrong_unit.status_code == 422
    stranger = receive(
        api,
        world.manager_a1,
        world,
        {**base, "lines": [{"product_id": p7.colour, "quantity": "5", "unit": "g"}]},
    )
    assert stranger.status_code == 422  # must name the order line
    future = receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(TODAY + timedelta(days=2)),
            "lines": [{"product_id": p7.colour, "quantity": "5", "unit": "g"}],
        },
    )
    assert future.status_code == 422
    # an order of branch A1 cannot be received at branch A2 (and A2's manager cannot see it)
    elsewhere = receive(
        api,
        p7.manager_a2,
        world,
        {**base, "lines": [{"purchase_order_line_id": line["id"], "quantity": "5", "unit": "g"}]},
        branch=world.branch_a2,
    )
    assert elsewhere.status_code in (404, 422)
    assert api.get(p7.manager_a2, f"/purchase-orders/{draft['id']}").status_code == 404


def test_direct_receipt_without_an_order_is_the_stock_inward_workflow(
    api: Api, world: World, p7: P7
) -> None:
    done = receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(TODAY),
            "reference": "TEST-DN-1",
            "lines": [{"product_id": p7.cream_ml, "quantity": "2", "unit": "l"}],
        },
    )
    assert done.status_code == 201 and done.json()["purchase_order_id"] is None
    assert level(api, world.manager_a1, world.branch_a1, p7.cream_ml) == "2000.000"


def test_receipt_retry_is_idempotent(api: Api, world: World, p7: P7, admin: Connection) -> None:
    k = key()
    body = {
        "received_on": str(TODAY),
        "lines": [{"product_id": p7.colour, "quantity": "100", "unit": "g"}],
    }
    first = receive(api, world.manager_a1, world, body, idem=k)
    again = receive(api, world.manager_a1, world, body, idem=k)
    assert (first.status_code, again.status_code) == (201, 200) and again.json()[
        "id"
    ] == first.json()["id"]
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "100.000"
    other = receive(api, world.manager_a1, world, {**body, "reference": "changed"}, idem=k)
    assert other.status_code == 409 and error_code(other) == "idempotency_key_reused"


def test_cancelling_orders(api: Api, world: World, p7: P7) -> None:
    order = make_po(api, world.manager_a1, world, p7, place=True)
    ok = api.post(
        world.manager_a1, f"/purchase-orders/{order['id']}/cancel", {"reason": "changed mind"}
    )
    assert ok.json()["status"] == "cancelled" and ok.json()["cancel_reason"] == "changed mind"
    received = make_po(api, world.manager_a1, world, p7, place=True, reference="TEST-PO-2")
    receive(
        api,
        world.manager_a1,
        world,
        {
            "purchase_order_id": received["id"],
            "received_on": str(TODAY),
            "lines": [
                {"purchase_order_line_id": received["lines"][0]["id"], "quantity": "1", "unit": "g"}
            ],
        },
    )
    assert (
        api.post(
            world.manager_a1, f"/purchase-orders/{received['id']}/cancel", {"reason": "too late"}
        ).status_code
        == 409
    )
    assert api.post(
        world.manager_a1, f"/purchase-orders/{order['id']}/cancel", {"reason": "short"}
    ).status_code in (200, 422)


def test_purchase_permissions_follow_the_branch(api: Api, world: World, p4: P4, p7: P7) -> None:
    body = po_body(p7)
    for person in (p4.reception, world.accountant_a_all, world.staff_a1, world.customer_a):
        assert post_key(
            api, person, f"/branches/{world.branch_a1}/purchase-orders", body
        ).status_code in (403, 404), person
    assert post_key(
        api, p7.manager_a2, f"/branches/{world.branch_a1}/purchase-orders", body
    ).status_code in (403, 404)
    inactive = api.post(
        world.owner_a, "/suppliers", {"name": "Test Inactive Supplier", "status": "inactive"}
    ).json()
    refused = post_key(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/purchase-orders",
        po_body(p7, supplier_id=inactive["id"]),
    )
    assert refused.status_code == 422
    # the accountant may read orders of the branch they are assigned to (read-only)
    make_po(api, world.manager_a1, world, p7)
    assert api.get(world.accountant_a_all, "/purchase-orders").json()["total"] == 1
    assert api.get(world.accountant_a_a2, "/purchase-orders").json()["total"] == 0


# --------------------------------------------------------------------------- batches and expiry
def test_expiry_is_tracked_per_batch_and_expired_stock_is_flagged_not_assumed_usable(
    api: Api, world: World, p7: P7
) -> None:
    assert (
        api.put(
            world.owner_a, f"/inventory/products/{p7.colour}/profile", {"tracks_expiry": True}
        ).status_code
        == 200
    )
    missing = receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(TODAY),
            "lines": [{"product_id": p7.colour, "quantity": "100", "unit": "g"}],
        },
    )
    assert missing.status_code == 422  # a product that tracks expiry needs a batch expiry date
    expired_day = TODAY - timedelta(days=10)
    soon_day = TODAY + timedelta(days=5)
    for code, day, qty in (
        ("TEST-OLD", expired_day, "100"),
        ("TEST-SOON", soon_day, "50"),
        ("TEST-FAR", TODAY + timedelta(days=400), "25"),
    ):
        ok = receive(
            api,
            world.manager_a1,
            world,
            {
                "received_on": str(TODAY),
                "lines": [
                    {
                        "product_id": p7.colour,
                        "quantity": qty,
                        "unit": "g",
                        "batch": {"batch_code": code, "expiry_date": str(day)},
                    }
                ],
            },
        )
        assert ok.status_code == 201, ok.text
    batches = {
        b["batch_code"]: b
        for b in api.get(world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1)).json()
    }
    assert batches["TEST-OLD"]["status"] == "expired" and batches["TEST-OLD"]["days_to_expiry"] < 0
    assert batches["TEST-SOON"]["status"] == "ok"  # no alert period configured: nothing invented
    assert (
        api.put(world.owner_a, "/inventory/settings", {"expiry_alert_days": 14}).status_code == 200
    )
    soon = api.get(
        world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1), status="expiring_soon"
    ).json()
    assert [b["batch_code"] for b in soon] == ["TEST-SOON"]
    row = next(
        r
        for r in api.get(
            world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1)
        ).json()["items"]
        if r["product_id"] == p7.colour
    )
    assert (
        row["expired_quantity"] == "100.000" and row["quantity"] == "175.000"
    )  # still counted, but flagged
    dash = api.get(world.manager_a1, "/inventory/overview", branch_id=str(world.branch_a1)).json()
    assert [b["batch_code"] for b in dash["expired_batches"]] == ["TEST-OLD"]
    assert [b["batch_code"] for b in dash["expiring_soon"]] == ["TEST-SOON"]
    # writing the expired batch off is an explicit, reasoned ledger entry against that batch
    old = batches["TEST-OLD"]
    wo = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        {
            "movement_type": "expiry_writeoff",
            "reason": "expired on shelf",
            "lines": [
                {"product_id": p7.colour, "quantity": "100", "unit": "g", "batch_id": old["id"]}
            ],
        },
    )
    assert wo.status_code == 201, wo.text
    assert (
        api.get(
            world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1), status="expired"
        ).json()
        == []
    )
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "75.000"


def test_a_batch_belongs_to_one_product_and_branch(api: Api, world: World, p7: P7) -> None:
    api.put(world.owner_a, f"/inventory/products/{p7.colour}/profile", {"tracks_expiry": True})
    receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(TODAY),
            "lines": [
                {
                    "product_id": p7.colour,
                    "quantity": "10",
                    "unit": "g",
                    "batch": {"expiry_date": str(TODAY + timedelta(days=90))},
                }
            ],
        },
    )
    batch = api.get(world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1)).json()[0]
    wrong_product = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        {
            "movement_type": "outward",
            "reason": "use it",
            "lines": [
                {"product_id": p7.colour_b, "quantity": "1", "unit": "g", "batch_id": batch["id"]}
            ],
        },
    )
    assert wrong_product.status_code == 422
    new_batch_out = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        {
            "movement_type": "outward",
            "reason": "use it",
            "lines": [
                {
                    "product_id": p7.colour,
                    "quantity": "1",
                    "unit": "g",
                    "batch": {"batch_code": "NEW"},
                }
            ],
        },
    )
    assert new_batch_out.status_code == 422


# --------------------------------------------------------------------------- transfers
def _request(
    api: Api, who: Any, world: World, p7: P7, qty: str = "300", **extra: Any
) -> dict[str, Any]:
    response = post_key(
        api,
        who,
        f"/branches/{world.branch_a1}/transfers",
        {
            "to_branch_id": str(world.branch_a2),
            "notes": "test move",
            "lines": [{"product_id": p7.colour, "quantity": qty, "unit": "g"}],
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_transfer_moves_stock_in_two_paired_steps_and_preserves_the_total(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "1000"))
    transfer = _request(api, world.manager_a1, world, p7)
    assert transfer["status"] == "requested"
    assert (
        level(api, world.manager_a1, world.branch_a1, p7.colour) == "1000.000"
    )  # nothing moved yet
    sent = api.post(world.manager_a1, f"/transfers/{transfer['id']}/dispatch")
    assert sent.status_code == 200 and sent.json()["status"] == "dispatched"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "700.000"
    assert (
        level(api, p7.manager_a2, world.branch_a2, p7.colour) == "0.000"
    )  # NOT available at the destination yet
    assert sent.json()["lines"][0]["in_transit"] == "300.000"
    got = api.post(
        p7.manager_a2,
        f"/transfers/{transfer['id']}/receive",
        {"lines": [{"line_id": transfer["lines"][0]["id"], "received_quantity": "300"}]},
    )
    assert (
        got.status_code == 200
        and got.json()["status"] == "received"
        and got.json()["has_discrepancy"] is False
    )
    assert level(api, p7.manager_a2, world.branch_a2, p7.colour) == "300.000"
    total = admin.execute(
        text("SELECT sum(quantity) FROM salonos.stock_levels WHERE product_id = :p"),
        {"p": p7.colour},
    ).scalar_one()
    assert D(total) == D("1000")  # the consolidated stock is preserved
    types = {
        m["movement_type"]
        for m in api.get(world.owner_a, "/stock/movements", product_id=p7.colour, limit=50).json()[
            "items"
        ]
    }
    assert {"transfer_out", "transfer_in", "opening"} <= types
    # a repeated dispatch or receipt changes nothing
    assert api.post(world.manager_a1, f"/transfers/{transfer['id']}/dispatch").status_code == 200
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "700.000"
    done = api.post(
        p7.manager_a2,
        f"/transfers/{transfer['id']}/receive",
        {"lines": [{"line_id": transfer["lines"][0]["id"], "received_quantity": "300"}]},
    )
    assert (
        done.status_code == 200
        and level(api, p7.manager_a2, world.branch_a2, p7.colour) == "300.000"
    )


def test_a_short_receipt_is_flagged_and_the_difference_stays_visible(
    api: Api, world: World, p7: P7
) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "1000"))
    transfer = _request(api, world.manager_a1, world, p7)
    api.post(
        world.manager_a1,
        f"/transfers/{transfer['id']}/dispatch",
        {"lines": [{"line_id": transfer["lines"][0]["id"], "quantity": "250"}]},
    )
    got = api.post(
        p7.manager_a2,
        f"/transfers/{transfer['id']}/receive",
        {
            "lines": [{"line_id": transfer["lines"][0]["id"], "received_quantity": "200"}],
            "note": "one tube broken",
        },
    )
    body = got.json()
    assert body["has_discrepancy"] is True and body["lines"][0]["shortfall"] == "50.000"
    assert level(api, p7.manager_a2, world.branch_a2, p7.colour) == "200.000"
    too_much = _request(api, world.manager_a1, world, p7, qty="10")
    api.post(world.manager_a1, f"/transfers/{too_much['id']}/dispatch")
    over = api.post(
        p7.manager_a2,
        f"/transfers/{too_much['id']}/receive",
        {"lines": [{"line_id": too_much["lines"][0]["id"], "received_quantity": "11"}]},
    )
    assert over.status_code == 422


def test_transfer_roles_and_states(api: Api, world: World, p4: P4, p7: P7) -> None:
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "100"))
    transfer = _request(api, world.manager_a1, world, p7, qty="10")
    line = transfer["lines"][0]["id"]
    # the destination cannot dispatch, the source cannot receive, outsiders cannot do either
    assert api.post(p7.manager_a2, f"/transfers/{transfer['id']}/dispatch").status_code in (
        403,
        404,
    )
    api.post(world.manager_a1, f"/transfers/{transfer['id']}/dispatch")
    assert api.post(
        world.manager_a1,
        f"/transfers/{transfer['id']}/receive",
        {"lines": [{"line_id": line, "received_quantity": "10"}]},
    ).status_code in (403, 404)
    for person in (p4.reception, world.staff_a1, world.accountant_a_all, world.no_access):
        assert api.post(
            person,
            f"/transfers/{transfer['id']}/receive",
            {"lines": [{"line_id": line, "received_quantity": "10"}]},
        ).status_code in (403, 404)
    # cancelling is only possible before dispatch
    other = _request(api, world.manager_a1, world, p7, qty="5")
    assert (
        api.post(
            world.manager_a1, f"/transfers/{other['id']}/cancel", {"reason": "not needed"}
        ).json()["status"]
        == "cancelled"
    )
    assert (
        api.post(
            world.manager_a1, f"/transfers/{transfer['id']}/cancel", {"reason": "too late"}
        ).status_code
        == 409
    )
    # both branches (and the accountant of A2) can see it; a stranger cannot
    assert api.get(p7.manager_a2, f"/transfers/{transfer['id']}").status_code == 200
    assert api.get(world.accountant_a_a2, "/transfers").json()["total"] >= 1
    assert api.get(world.owner_b, f"/transfers/{transfer['id']}").status_code in (403, 404)
    same = post_key(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/transfers",
        {
            "to_branch_id": str(world.branch_a1),
            "lines": [{"product_id": p7.colour, "quantity": "1", "unit": "g"}],
        },
    )
    assert same.status_code == 422
    foreign = post_key(
        api,
        world.manager_a1,
        f"/branches/{world.branch_a1}/transfers",
        {
            "to_branch_id": str(world.branch_b1),
            "lines": [{"product_id": p7.colour, "quantity": "1", "unit": "g"}],
        },
    )
    assert foreign.status_code in (404, 422)


def test_transfer_request_is_idempotent_and_batches_travel(api: Api, world: World, p7: P7) -> None:
    api.put(world.owner_a, f"/inventory/products/{p7.colour}/profile", {"tracks_expiry": True})
    day = str(TODAY + timedelta(days=120))
    receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(TODAY),
            "lines": [
                {
                    "product_id": p7.colour,
                    "quantity": "100",
                    "unit": "g",
                    "batch": {"batch_code": "TEST-B1", "expiry_date": day},
                }
            ],
        },
    )
    batch = api.get(world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1)).json()[0]
    k = key()
    body = {
        "to_branch_id": str(world.branch_a2),
        "lines": [
            {"product_id": p7.colour, "quantity": "40", "unit": "g", "batch_id": batch["id"]}
        ],
    }
    first = post_key(api, world.manager_a1, f"/branches/{world.branch_a1}/transfers", body, k)
    retry = post_key(api, world.manager_a1, f"/branches/{world.branch_a1}/transfers", body, k)
    assert (first.status_code, retry.status_code) == (201, 200) and retry.json()[
        "id"
    ] == first.json()["id"]
    tid = first.json()["id"]
    api.post(world.manager_a1, f"/transfers/{tid}/dispatch")
    api.post(
        p7.manager_a2,
        f"/transfers/{tid}/receive",
        {"lines": [{"line_id": first.json()["lines"][0]["id"], "received_quantity": "40"}]},
    )
    arrived = api.get(p7.manager_a2, "/stock/batches", branch_id=str(world.branch_a2)).json()
    assert (
        len(arrived) == 1
        and arrived[0]["batch_code"] == "TEST-B1"
        and arrived[0]["expiry_date"] == day
    )
    assert arrived[0]["remaining"] == "40.000"
    left = api.get(world.manager_a1, "/stock/batches", branch_id=str(world.branch_a1)).json()
    assert left[0]["remaining"] == "60.000"

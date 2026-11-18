"""Retail sales and stock: linked product lines, the owner's posting rule, retries, cancellation and the POS list."""

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase6_helpers import configure_tax, inv_body, issue, line, pay, post_with_key
from tests.phase7_helpers import P7, entry, level, post_key, stock


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


@pytest.fixture
def shop(api: Api, world: World, p4: P4, p7: P7) -> P7:
    configure_tax(api, world)
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.shampoo, "10", "piece"))
    return p7


def sale(
    p7: P7, qty: int = 2, price: str = "200.00", product: str | None = "shampoo"
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "description": "Test Retail Shampoo",
        "quantity": qty,
        "unit_price": price,
    }
    if product:
        item["product_id"] = p7.shampoo if product == "shampoo" else product
    return item


def bill(
    api: Api,
    world: World,
    p4: P4,
    p7: P7,
    *,
    qty: int = 2,
    pay_amount: str | None = "400.00",
    **kw: Any,
) -> dict[str, Any]:
    payments = [pay("cash", pay_amount)] if pay_amount else []
    body = inv_body(p4.customer, [], payments, sales=[sale(p7, qty, **kw)])
    return dict(issue(api, p4.reception, world.branch_a1, body).json())


def shampoo_level(api: Api, world: World, p7: P7) -> str:
    return level(api, world.manager_a1, world.branch_a1, p7.shampoo)


def set_rule(api: Api, world: World, rule: str | None) -> None:
    body = {"retail_stock_posting": rule} if rule else {"clear": ["retail_stock_posting"]}
    assert api.put(world.owner_a, "/inventory/settings", body).status_code == 200


# --------------------------------------------------------------------------- the rule decides, nothing is silent
def test_without_a_configured_rule_a_sale_takes_no_stock_until_a_person_posts_it(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    invoice = bill(api, world, p4, shop)
    assert shampoo_level(api, world, shop) == "10.000"  # the sale alone changed nothing
    status = api.get(world.manager_a1, f"/invoices/{invoice['id']}/stock").json()
    assert status["rule"] is None and [
        (ln["status"], ln["quantity"]) for ln in status["lines"]
    ] == [("pending", "2.000")]
    dash = api.get(world.manager_a1, "/inventory/overview", branch_id=str(world.branch_a1)).json()
    assert dash["pending_retail_postings"] == 1
    refused = api.post(p4.reception, f"/invoices/{invoice['id']}/stock-posting")
    assert refused.status_code in (
        403,
        404,
    )  # the biller cannot post by hand without the inventory right
    posted = api.post(world.manager_a1, f"/invoices/{invoice['id']}/stock-posting")
    assert posted.status_code == 200 and [ln["status"] for ln in posted.json()["lines"]] == [
        "posted"
    ]
    assert shampoo_level(api, world, shop) == "8.000"
    again = api.post(world.manager_a1, f"/invoices/{invoice['id']}/stock-posting")
    assert again.status_code == 200 and shampoo_level(api, world, shop) == "8.000"  # never twice
    move = api.get(world.manager_a1, "/stock/movements", movement_type="sale").json()["items"][0]
    assert (
        move["reference_type"] == "invoice"
        and move["reference_id"] == invoice["id"]
        and move["quantity"] == "-2.000"
    )
    assert (
        api.get(world.manager_a1, "/inventory/overview", branch_id=str(world.branch_a1)).json()[
            "pending_retail_postings"
        ]
        == 0
    )


def test_on_invoice_rule_takes_stock_when_the_sale_is_issued_and_a_replay_does_not_repeat_it(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    set_rule(api, world, "on_invoice")
    body = inv_body(p4.customer, [], [pay("cash", "400.00")], sales=[sale(shop)])
    first = post_with_key(
        api, p4.reception, f"/branches/{world.branch_a1}/invoices", body, "retail-key-0001"
    )
    retry = post_with_key(
        api, p4.reception, f"/branches/{world.branch_a1}/invoices", body, "retail-key-0001"
    )
    assert (first.status_code, retry.status_code) == (201, 200)
    assert shampoo_level(api, world, shop) == "8.000"  # a retry after a timeout cannot deduct twice
    status = api.get(world.manager_a1, f"/invoices/{first.json()['id']}/stock").json()
    assert [ln["status"] for ln in status["lines"]] == ["posted"] and status["rule"] == "on_invoice"
    # the historical invoice is untouched by the posting
    again = api.get(p4.reception, f"/invoices/{first.json()['id']}").json()
    assert (
        again["total"] == "400.00"
        and again["sales_total"] == "400.00"
        and again["lines"][0]["product_id"] == shop.shampoo
    )


def test_on_full_payment_rule_waits_for_the_whole_amount_and_ignores_repeated_payments(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    assert (
        api.put(world.owner_a, "/billing/settings", {"allow_outstanding_balance": True}).status_code
        == 200
    )
    set_rule(api, world, "on_full_payment")
    invoice = bill(api, world, p4, shop, pay_amount="100.00")
    assert shampoo_level(api, world, shop) == "10.000"  # only partly paid
    first = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("upi", "300.00")]},
        "pay-key-000001",
    )
    assert first.status_code == 201
    assert shampoo_level(api, world, shop) == "8.000"  # now fully paid
    retry = post_with_key(
        api,
        p4.reception,
        f"/invoices/{invoice['id']}/payments",
        {"payments": [pay("upi", "300.00")]},
        "pay-key-000001",
    )
    assert retry.status_code == 200 and shampoo_level(api, world, shop) == "8.000"
    assert api.post(world.manager_a1, f"/invoices/{invoice['id']}/stock-posting").status_code == 200
    assert shampoo_level(api, world, shop) == "8.000"


def test_a_manual_rule_is_the_same_as_no_automation(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    set_rule(api, world, "manual")
    bill(api, world, p4, shop)
    assert shampoo_level(api, world, shop) == "10.000"


def test_products_only_and_mixed_bills(
    api: Api, world: World, p4: P4, p7: P7, admin: Connection
) -> None:
    configure_tax(api, world)
    set_rule(api, world, "on_invoice")
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.shampoo, "5", "piece"))
    only = bill(api, world, p4, p7, qty=1, pay_amount="200.00")
    assert only["service_total"] == "0.00" and only["sales_total"] == "200.00"
    assert level(api, world.manager_a1, world.branch_a1, p7.shampoo) == "4.000"
    mixed = issue(
        api,
        p4.reception,
        world.branch_a1,
        inv_body(
            p4.customer,
            [line(p7.svc_fixed["variants"][0]["id"])],
            [pay("cash", "1700.00")],
            sales=[sale(p7, 1)],
        ),
    ).json()
    assert (
        mixed["service_total"] == "1500.00"
        and level(api, world.manager_a1, world.branch_a1, p7.shampoo) == "3.000"
    )
    # the service line took no service stock: usage is a separate, confirmed step
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.stock_movements "
                "WHERE organization_id = :o AND movement_type = 'consumption'"
            ),
            {"o": world.org_a},
        ).scalar_one()
        == 0
    )


def test_cancelling_a_posted_sale_returns_the_stock(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    set_rule(api, world, "on_invoice")
    invoice = bill(api, world, p4, shop)
    assert shampoo_level(api, world, shop) == "8.000"
    refund = post_with_key(
        api,
        world.owner_a,
        f"/invoices/{invoice['id']}/refunds",
        {"method": "cash", "amount": "400.00", "reason": "customer returned it"},
    )
    assert refund.status_code == 201, refund.text
    cancelled = api.post(
        world.owner_a, f"/invoices/{invoice['id']}/cancel", {"reason": "returned goods"}
    )
    assert cancelled.status_code == 200, cancelled.text
    assert shampoo_level(api, world, shop) == "10.000"
    status = api.get(world.manager_a1, f"/invoices/{invoice['id']}/stock").json()
    assert [ln["status"] for ln in status["lines"]] == ["reversed"]
    kinds = [
        m["movement_type"]
        for m in api.get(
            world.manager_a1, "/stock/movements", product_id=shop.shampoo, limit=20
        ).json()["items"]
    ]
    assert {"sale", "reversal", "opening"} <= set(
        kinds
    )  # the history shows both, nothing was edited


def test_lines_that_cannot_be_posted_are_reported_not_guessed(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    set_rule(api, world, "on_invoice")
    unlinked = bill(api, world, p4, shop, product=None, pay_amount="400.00")
    status = api.get(world.manager_a1, f"/invoices/{unlinked['id']}/stock").json()
    assert [ln["status"] for ln in status["lines"]] == ["unlinked"] and shampoo_level(
        api, world, shop
    ) == "10.000"
    jar = bill(api, world, p4, shop, product=shop.jar, pay_amount="400.00")
    status = api.get(world.manager_a1, f"/invoices/{jar['id']}/stock").json()
    assert [ln["status"] for ln in status["lines"]] == [
        "pack_size_missing"
    ]  # a 'g' product needs a pack size
    assert (
        api.patch(world.owner_a, f"/products/{shop.jar}", {"pack_size": "250"}).status_code == 200
    )
    stock(api, world.manager_a1, world.branch_a1, entry("opening", shop.jar, "1000", "g"))
    assert api.post(world.manager_a1, f"/invoices/{jar['id']}/stock-posting").status_code == 200
    assert level(api, world.manager_a1, world.branch_a1, shop.jar) == "500.000"  # 2 jars x 250 g


def test_concurrent_manual_postings_deduct_exactly_once(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    invoice = bill(api, world, p4, shop)
    barrier = threading.Barrier(5)

    def go(_: int) -> int:
        barrier.wait()
        return int(
            api.post(world.manager_a1, f"/invoices/{invoice['id']}/stock-posting").status_code
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        codes = list(pool.map(go, range(5)))
    assert all(c in (200, 409) for c in codes), codes
    assert shampoo_level(api, world, shop) == "8.000"


def test_a_sale_of_a_negative_stock_product_is_not_blocked_but_flagged(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    set_rule(api, world, "on_invoice")
    bill(api, world, p4, shop, qty=12, price="100.00", pay_amount="1200.00")
    assert shampoo_level(api, world, shop) == "-2.000"
    rows = api.get(
        world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1), state="negative"
    ).json()["items"]
    assert [r["product_id"] for r in rows] == [shop.shampoo]


# --------------------------------------------------------------------------- the POS product list and prices
def test_the_pos_lists_retail_products_and_never_fabricates_a_price(
    api: Api, world: World, p4: P4, p7: P7
) -> None:
    path = f"/branches/{world.branch_a1}/retail-products"
    rows = api.get(p4.reception, path).json()
    names = {r["name"]: r for r in rows}
    assert set(names) == {
        "Test Retail Shampoo",
        "Test Retail Jar",
    }  # consumables are not offered for sale
    assert all(r["retail_price"] is None for r in rows)
    assert (
        api.put(
            world.owner_a, f"/inventory/products/{p7.shampoo}/profile", {"retail_price": "249.00"}
        ).status_code
        == 200
    )
    assert {r["name"]: r["retail_price"] for r in api.get(p4.reception, path).json()}[
        "Test Retail Shampoo"
    ] == "249.00"
    assert (
        api.put(
            world.owner_a, f"/inventory/products/{p7.colour}/profile", {"retail_price": "10.00"}
        ).status_code
        == 422
    )
    assert (
        api.put(
            world.manager_a1,
            f"/branches/{world.branch_a1}/inventory/products/{p7.shampoo}/settings",
            {"is_available": False},
        ).status_code
        == 200
    )
    assert "Test Retail Shampoo" not in {r["name"] for r in api.get(p4.reception, path).json()}
    for person in (world.staff_a1, world.customer_a, world.no_access, world.accountant_a_all):
        assert api.get(person, path).status_code in (403, 404)
    assert api.get(p4.reception_a2, path).status_code in (403, 404)
    # a retail line with a product that is not an active retail product is refused by billing
    body = inv_body(
        p4.customer, [], [pay("cash", "10.00")], sales=[sale(p7, 1, "10.00", product=p7.colour)]
    )
    configure_tax(api, world)
    refused = issue(api, p4.reception, world.branch_a1, body, expect=422)
    assert refused.json()["error"]["issues"][0]["code"] == "product_not_sellable"


def test_stock_posting_needs_the_right_branch_and_inventory_permission(
    api: Api, world: World, p4: P4, shop: P7
) -> None:
    invoice = bill(api, world, p4, shop)
    for person in (
        p4.reception,
        p4.reception_a2,
        world.staff_a1,
        world.customer_a,
        world.no_access,
        shop.manager_a2,
        world.owner_b,
    ):
        assert api.post(person, f"/invoices/{invoice['id']}/stock-posting").status_code in (
            403,
            404,
        ), person
    assert api.get(shop.manager_a2, f"/invoices/{invoice['id']}/stock").status_code in (403, 404)
    assert shampoo_level(api, world, shop) == "10.000"
    assert post_key(api, world.manager_a1, "/stock/entries", None).status_code in (404, 405, 422)

"""Stage 10.4: inventory reports. Costs, quantities and dates are synthetic test inputs; expected figures are hand-calculated.

Stock (branch A1, all unit costs are the price per entered unit):
  colour (g)    receipt 1000 g @ 0.5000, receipt 1000 g with NO cost       -> weighted average 0.5/g on the costed part (partial)
  colour_b (g)  receipt 200 g @ 1.0000                                      -> fully costed
  shampoo       receipt 10 pieces @ 100.0000 (batch, expired afterwards)    -> fully costed
  cream (ml)    opening 300 ml, never received with a cost                 -> uncosted
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import World
from tests.phase7_helpers import P7, entry, post_key, stock
from tests.reports_helpers import local_today, metrics, rep, table_rows
from tests.test_inventory_purchasing import receive

# Seed data has several managers at one branch (older-data shape); see the `legacy_seats` fixture.
pytestmark = pytest.mark.usefixtures("legacy_seats")

D = Decimal
TODAY = date.today()


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def _receipt(
    api: Api, world: World, product: str, qty: str, unit: str, cost: str | None, **extra: Any
) -> None:
    line: dict[str, Any] = {"product_id": product, "quantity": qty, "unit": unit, **extra}
    if cost is not None:
        line["unit_cost"] = cost
    response = receive(api, world.manager_a1, world, {"received_on": str(TODAY), "lines": [line]})
    assert response.status_code == 201, response.text


def _ledger(
    admin: Connection,
    world: World,
    product: str,
    movement_type: str,
    quantity: str,
    reverses: uuid.UUID | None = None,
) -> uuid.UUID:
    row = admin.execute(
        text(
            "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, movement_type, quantity, unit, "
            "entered_quantity, entered_unit, reason, reverses_movement_id, actor_id, idempotency_key, request_hash) "
            "VALUES (:o, :b, :p, :t, CAST(:q AS numeric), 'g', abs(CAST(:q AS numeric)), 'g', 'synthetic test row', :r, :a, :k, repeat('a', 64)) RETURNING id"
        ),
        {
            "o": world.org_a,
            "b": world.branch_a1,
            "p": product,
            "t": movement_type,
            "q": quantity,
            "r": reverses,
            "a": world.owner_a.profile_id,
            "k": uuid.uuid4().hex,
        },
    ).scalar_one()
    return uuid.UUID(str(row))


@pytest.fixture
def inv(api: Api, world: World, p7: P7, admin: Connection) -> dict[str, uuid.UUID]:
    owner = world.manager_a1
    _receipt(api, world, p7.colour, "1000", "g", "0.5000")
    _receipt(api, world, p7.colour, "1000", "g", None)
    _receipt(api, world, p7.colour_b, "200", "g", "1.0000")
    _receipt(
        api,
        world,
        p7.shampoo,
        "10",
        "piece",
        "100.0000",
        batch={"batch_code": "B-1", "expiry_date": str(date(TODAY.year + 1, 1, 1))},
    )
    assert (
        stock(api, owner, world.branch_a1, entry("opening", p7.cream_ml, "300", "ml")).status_code
        == 201
    )
    admin.execute(
        text("UPDATE salonos.stock_batches SET expiry_date = '2026-01-01' WHERE branch_id = :b"),
        {"b": world.branch_a1},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.branch_stock_settings (organization_id, branch_id, product_id, min_stock) VALUES (:o, :b, :p, 500)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "p": p7.colour_b},
    )
    admin.commit()
    # movements of today
    assert (
        stock(
            api, owner, world.branch_a1, entry("outward", p7.colour, "100", reason="used")
        ).status_code
        == 201
    )
    assert (
        stock(
            api, owner, world.branch_a1, entry("outward", p7.cream_ml, "40", "ml", reason="used")
        ).status_code
        == 201
    )
    first = stock(
        api, owner, world.branch_a1, entry("wastage", p7.colour, "50", reason="spill")
    ).json()[0]
    assert (
        post_key(
            api, owner, f"/stock/movements/{first['id']}/reverse", {"reason": "entered twice"}
        ).status_code
        == 201
    )
    assert (
        stock(
            api, owner, world.branch_a1, entry("wastage", p7.colour, "30", reason="spill")
        ).status_code
        == 201
    )
    assert (
        stock(
            api, owner, world.branch_a1, entry("damage", p7.colour_b, "20", reason="dropped")
        ).status_code
        == 201
    )
    assert (
        stock(
            api, owner, world.branch_a1, entry("expiry_writeoff", p7.colour, "5", reason="expired")
        ).status_code
        == 201
    )
    # consumption rows (the service-consumption flow writes these): -40 g and a -10 g that is reversed again
    _ledger(admin, world, p7.colour, "consumption", "-40")
    gone = _ledger(admin, world, p7.colour, "consumption", "-10")
    _ledger(admin, world, p7.colour, "reversal", "10", reverses=gone)
    admin.commit()
    return {}


def test_stock_value_is_partial_and_never_values_uncosted_products_at_zero_silently(
    api: Api, world: World, p7: P7, inv: Any
) -> None:
    result = rep(api, world.owner_a, "inventory-summary", branch_id=str(world.branch_a1)).json()
    row = table_rows(result, "stock_by_branch")[0]
    # on hand after today's movements: colour 2000 - 100 - 30 - 5 - 40 = 1825 g (the reversed pairs net out);
    # colour_b 200 - 20 = 180 g; shampoo 10; cream 260 ml
    assert (
        row["value"] == "2092.50"
    )  # 1825 x 0.5 + 180 x 1.0 + 10 x 100.0 = 912.50 + 180.00 + 1000.00
    assert (row["fully_costed"], row["partially_costed"], row["uncosted"]) == ("2", "1", "1")
    warning = next(c for c in result["completeness"] if c["code"] == "stock_value_partial")
    assert "1 product(s) with stock have no cost" in warning["message"]
    assert (row["below_minimum"], row["expired_not_written_off"]) == (
        "1",
        "1",
    )  # colour_b 180 <= 500; the shampoo batch


def test_consumption_nets_reversals_and_flags_uncosted_usage(
    api: Api, world: World, p7: P7, inv: Any
) -> None:
    result = rep(api, world.owner_a, "inventory-consumption", branch_id=str(world.branch_a1)).json()
    rows = {r["product"]: r for r in table_rows(result, "products")}
    by_unit = {(r["unit"], r["consumed"]): r for r in rows.values()}
    # colour: outward 100 + consumption 40 + (10 - 10 reversed) = 140 g -> 70.00; cream: outward 40 ml, uncosted
    assert ("g", "140.000") in by_unit and by_unit[("g", "140.000")]["value"] == "70.00"
    assert ("ml", "40.000") in by_unit and by_unit[("ml", "40.000")]["value"] is None
    assert metrics(result)["stock_consumption"] == "70.00"
    assert any(c["code"] == "uncosted_usage" for c in result["completeness"])


def test_wastage_damage_and_expiry_are_net_of_reversals_and_valued_at_average_cost(
    api: Api, world: World, p7: P7, inv: Any
) -> None:
    result = rep(api, world.owner_a, "inventory-wastage", branch_id=str(world.branch_a1)).json()
    m = metrics(result)
    assert m["wastage"] == "15.00"  # 50 reversed -> 0, plus 30 g x 0.5
    assert m["damage"] == "20.00"  # 20 g x 1.0 (colour_b, fully costed)
    assert m["expiry_writeoff"] == "2.50"  # 5 g x 0.5
    rows = {
        (r["unit"], r["wastage"], r["damage"], r["expiry_writeoff"])
        for r in table_rows(result, "losses")
    }
    assert ("g", "30.000", "0.000", "5.000") in rows and ("g", "0.000", "20.000", "0.000") in rows
    assert any(c["code"] == "no_expiry_window" for c in result["completeness"])


def test_the_reorder_report_lists_below_minimum_stock_without_inventing_quantities(
    api: Api, world: World, p7: P7, inv: Any
) -> None:
    result = rep(api, world.owner_a, "inventory-reorder", branch_id=str(world.branch_a1)).json()
    rows = table_rows(result, "below_minimum")
    assert len(rows) == 1 and (rows[0]["quantity"], rows[0]["minimum"], rows[0]["negative"]) == (
        "180.000",
        "500.000",
        "no",
    )
    assert "order" not in " ".join(c["code"] for c in result["completeness"]).replace(
        "no_quantities", ""
    )
    assert not any("quantity_to_order" in c["key"] for t in result["tables"] for c in t["columns"])


def test_the_margin_includes_the_cost_of_consumption_net_of_reversals(
    api: Api, world: World, p7: P7, inv: Any, rp: Any
) -> None:
    result = rep(
        api, world.owner_a, "financial-profitability", branch_id=str(world.branch_a1)
    ).json()
    assert (
        metrics(result)["stock_cost"] == "20.00"
    )  # 40 g consumed x 0.5; the reversed 10 g nets to zero


def test_inventory_permissions_and_branch_scope(
    api: Api, world: World, p7: P7, inv: Any, p4: Any
) -> None:
    assert rep(api, world.manager_a1, "inventory-summary").status_code == 200
    assert (
        rep(api, world.manager_a1, "inventory-summary", branch_id=str(world.branch_a2)).status_code
        == 403
    )
    assert rep(api, world.accountant_a_all, "inventory-wastage").status_code == 200
    for who in (world.staff_a1, p4.reception, world.customer_a):
        assert rep(api, who, "inventory-summary").status_code == 403
    assert local_today()

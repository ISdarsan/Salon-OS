"""Phase 10 finalization, item C: how a goods-receipt `unit_cost` is read, pinned for every supported unit conversion.

What the data model contains: a receipt line stores the ENTERED quantity and unit (`quantity`, `unit`), the converted
`base_quantity`, and one number `unit_cost`. Nothing in the schema, the API, the form label ("Unit cost (optional)") or
the owner decisions says whether that number is per entered unit, per base unit or the line total. The reports read it as
the price PER ENTERED UNIT (line cost = quantity x unit_cost; cost per base unit = sum of line costs / sum of base
quantities). These tests pin exactly that reading, including kg and l, so a change of the owner's answer is a visible,
deliberate change. They do not decide the question; it is recorded as an open owner decision (P10-02).
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from app.services.reporting.stockcost import average_costs
from tests.api_helpers import Api
from tests.helpers import World
from tests.phase7_helpers import P7
from tests.reports_helpers import local_today
from tests.test_inventory_purchasing import receive

D = Decimal


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def _receive(api: Api, world: World, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    response = receive(
        api, world.manager_a1, world, {"received_on": str(local_today()), "lines": lines}
    )
    assert response.status_code == 201, response.text
    return list(response.json()["lines"])


def _cost(admin: Connection, world: World, product: str) -> Any:
    with Session(bind=admin) as session:
        return average_costs(session, world.org_a).get(uuid.UUID(str(product)))


def test_the_receipt_keeps_the_entered_quantity_unit_and_converts_the_base_quantity(
    api: Api, world: World, p7: P7
) -> None:
    kg = _receive(
        api, world, [{"product_id": p7.colour, "quantity": "2.5", "unit": "kg", "unit_cost": "400"}]
    )[0]
    assert (kg["quantity"], kg["unit"], kg["base_quantity"], kg["unit_cost"]) == (
        "2.500",
        "kg",
        "2500.000",
        "400.0000",
    )
    litre = _receive(
        api,
        world,
        [{"product_id": p7.cream_ml, "quantity": "1.5", "unit": "l", "unit_cost": "800"}],
    )[0]
    assert (litre["unit"], litre["base_quantity"]) == ("l", "1500.000")


@pytest.mark.parametrize(
    ("product", "quantity", "unit", "unit_cost", "per_base_unit"),
    [
        ("colour", "1000", "g", "0.5", "0.5"),  # per gram, entered in grams
        ("colour", "2", "kg", "400", "0.4"),  # 2 kg @ 400 per kg = 800 for 2000 g
        ("cream_ml", "500", "ml", "0.8", "0.8"),
        ("cream_ml", "1.5", "l", "800", "0.8"),  # 1.5 l @ 800 per litre = 1200 for 1500 ml
        ("shampoo", "10", "piece", "100", "100"),
        ("kit", "3", "kit", "250", "250"),
    ],
)
def test_cost_per_base_unit_for_every_supported_unit(
    product: str,
    quantity: str,
    unit: str,
    unit_cost: str,
    per_base_unit: str,
    api: Api,
    world: World,
    p7: P7,
    admin: Connection,
) -> None:
    product_id = str(getattr(p7, product))
    extra: dict[str, Any] = {}
    if (
        product == "shampoo"
    ):  # a retail product that tracks expiry in the shared fixture needs a batch
        extra = {
            "batch": {
                "batch_code": "COST-1",
                "expiry_date": str(local_today().replace(year=local_today().year + 1)),
            }
        }
    response = receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(local_today()),
            "lines": [
                {
                    "product_id": product_id,
                    "quantity": quantity,
                    "unit": unit,
                    "unit_cost": unit_cost,
                    **extra,
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    result = _cost(admin, world, product_id)
    assert result is not None and result.coverage == "full"
    assert result.per_base_unit == D(per_base_unit)


def test_mixed_units_of_the_same_product_average_on_base_quantity(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    """1000 g @ 0.5/g (=500) and 2 kg @ 1/g-equivalent 1000/kg (=2000): (500+2000)/(1000+2000) g."""
    _receive(
        api, world, [{"product_id": p7.colour, "quantity": "1000", "unit": "g", "unit_cost": "0.5"}]
    )
    _receive(
        api, world, [{"product_id": p7.colour, "quantity": "2", "unit": "kg", "unit_cost": "1000"}]
    )
    result = _cost(admin, world, p7.colour)
    assert result.per_base_unit == D(2500) / D(3000) and result.coverage == "full"


def test_a_line_without_a_cost_is_never_valued_at_zero(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _receive(api, world, [{"product_id": p7.colour_b, "quantity": "1", "unit": "kg"}])
    assert _cost(admin, world, p7.colour_b).coverage == "none"
    _receive(
        api, world, [{"product_id": p7.colour_b, "quantity": "1000", "unit": "g", "unit_cost": "2"}]
    )
    partial = _cost(admin, world, p7.colour_b)
    # the costed receipt alone sets the average; the uncosted kilogram is flagged, not valued at zero
    assert partial.coverage == "partial" and partial.per_base_unit == D(2)


def test_incompatible_units_are_rejected_not_guessed(api: Api, world: World, p7: P7) -> None:
    response = receive(
        api,
        world.manager_a1,
        world,
        {
            "received_on": str(local_today()),
            "lines": [{"product_id": p7.colour, "quantity": "1", "unit": "l", "unit_cost": "5"}],
        },
    )
    assert response.status_code == 422

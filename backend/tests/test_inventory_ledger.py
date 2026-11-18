"""The stock ledger: opening, inward, outward, wastage, adjustments, reversals, units, negatives, thresholds,
idempotency, concurrency and audit. Synthetic data only."""

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from tests.api_helpers import Api, error_code
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, entry, key, level, post_key, stock

D = Decimal


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def _open(api: Api, world: World, p7: P7, product: str, qty: str = "1000", unit: str = "g") -> Any:
    return stock(api, world.manager_a1, world.branch_a1, entry("opening", product, qty, unit))


# --------------------------------------------------------------------------- opening, outward, adjustments
def test_opening_stock_creates_a_ledger_row_and_the_level(api: Api, world: World, p7: P7) -> None:
    response = _open(api, world, p7, p7.colour, "1000")
    assert response.status_code == 201, response.text
    row = response.json()[0]
    assert (row["movement_type"], row["quantity"], row["unit"]) == ("opening", "1000.000", "g")
    assert row["actor_name"] and row["occurred_at"] and row["product_name"] == "Test Colour Tube"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "1000.000"


def test_outward_wastage_damage_and_expiry_writeoff_take_stock_out_with_a_reason(
    api: Api, world: World, p7: P7
) -> None:
    _open(api, world, p7, p7.colour, "1000")
    for kind, qty in (
        ("outward", "100"),
        ("wastage", "50"),
        ("damage", "25"),
        ("expiry_writeoff", "5"),
    ):
        ok = stock(
            api,
            world.manager_a1,
            world.branch_a1,
            entry(kind, p7.colour, qty, reason="test reason"),
        )
        assert ok.status_code == 201, ok.text
        assert ok.json()[0]["quantity"] == f"-{qty}.000"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "820.000"
    for kind in ("outward", "wastage", "damage", "expiry_writeoff", "adjustment"):
        body = entry(kind, p7.colour, "1")
        if kind == "adjustment":
            body["direction"] = "increase"
        assert (
            stock(api, world.manager_a1, world.branch_a1, body).status_code == 422
        )  # a reason is required


def test_adjustment_needs_a_direction_and_either_direction_works(
    api: Api, world: World, p7: P7
) -> None:
    body = entry("adjustment", p7.colour, "10", reason="stock count")
    assert stock(api, world.manager_a1, world.branch_a1, body).status_code == 422
    up = stock(api, world.manager_a1, world.branch_a1, {**body, "direction": "increase"})
    down = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        {**body, "direction": "decrease", "reason": "recount"},
    )
    assert up.json()[0]["quantity"] == "10.000" and down.json()[0]["quantity"] == "-10.000"
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "0.000"
    no_dir = entry("outward", p7.colour, "1", reason="x y z", direction="increase")
    assert stock(api, world.manager_a1, world.branch_a1, no_dir).status_code == 422


def test_a_history_entry_cannot_be_dated_in_the_future(api: Api, world: World, p7: P7) -> None:
    body = entry("opening", p7.colour, "5", occurred_on="2999-01-01")
    assert stock(api, world.manager_a1, world.branch_a1, body).status_code == 422
    past = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        entry("opening", p7.colour, "5", occurred_on="2026-01-01"),
    )
    assert past.status_code == 201 and past.json()[0]["occurred_at"].startswith("2026-01-01")


# --------------------------------------------------------------------------- negative stock and thresholds
def test_negative_stock_is_allowed_and_flagged_never_blocked(
    api: Api, world: World, p7: P7
) -> None:
    _open(api, world, p7, p7.colour, "100")
    taken = stock(
        api,
        world.manager_a1,
        world.branch_a1,
        entry("outward", p7.colour, "150", reason="over use"),
    )
    assert taken.status_code == 201
    rows = api.get(
        world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1), state="negative"
    ).json()
    assert [r["product_id"] for r in rows["items"]] == [p7.colour]
    assert rows["items"][0]["is_negative"] is True and rows["items"][0]["quantity"] == "-50.000"
    dash = api.get(world.manager_a1, "/inventory/overview", branch_id=str(world.branch_a1)).json()
    assert [r["product_id"] for r in dash["negative_stock"]] == [p7.colour]


def test_low_stock_only_exists_where_a_minimum_was_configured(
    api: Api, world: World, p7: P7
) -> None:
    _open(api, world, p7, p7.colour, "40")
    low = api.get(
        world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1), state="low"
    ).json()
    assert low["items"] == []  # no threshold invented
    path = f"/branches/{world.branch_a1}/inventory/products/{p7.colour}/settings"
    assert api.put(world.manager_a1, path, {"min_stock": "50"}).status_code == 200
    low = api.get(
        world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1), state="low"
    ).json()
    assert [r["product_id"] for r in low["items"]] == [p7.colour] and low["items"][0][
        "min_stock"
    ] == "50.000"
    stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour_b, "10"))
    assert api.put(world.manager_a1, path, {"min_stock": "30"}).status_code == 200
    assert (
        api.get(
            world.manager_a1, "/inventory/products", branch_id=str(world.branch_a1), state="low"
        ).json()["items"]
        == []
    )
    assert (
        api.put(world.manager_a1, path, {"min_stock": "50", "is_available": False}).status_code
        == 200
    )
    assert api.put(world.manager_a1, path, {"clear_min_stock": True}).json()["min_stock"] is None
    # a manager of another branch cannot touch this branch's settings
    assert api.put(p7.manager_a2, path, {"min_stock": "1"}).status_code in (403, 404)


# --------------------------------------------------------------------------- units
def test_units_are_converted_explicitly_and_validated(api: Api, world: World, p7: P7) -> None:
    ok = stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "2", "kg"))
    assert ok.json()[0]["quantity"] == "2000.000" and ok.json()[0]["entered_unit"] == "kg"
    litres = stock(
        api, world.manager_a1, world.branch_a1, entry("opening", p7.cream_ml, "1.5", "l")
    )
    assert litres.json()[0]["quantity"] == "1500.000"
    for product, qty, unit in (
        (p7.colour, "5", "ml"),  # g product cannot take ml
        (p7.cream_ml, "5", "g"),
        (p7.colour, "5", "piece"),
        (p7.shampoo, "5", "g"),
        (p7.kit, "1", "piece"),
        (p7.colour, "0.0005", "g"),  # silent rounding is refused
        (p7.shampoo, "1.5", "piece"),  # pieces are whole
        (p7.colour, "0", "g"),
        (p7.colour, "-3", "g"),
    ):
        refused = stock(
            api, world.manager_a1, world.branch_a1, entry("opening", product, qty, unit)
        )
        assert refused.status_code == 422, (product, qty, unit)
    assert (
        stock(
            api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "5", "tonne")
        ).status_code
        == 422
    )


def test_a_kit_is_whole_until_the_owner_says_it_may_be_partial(
    api: Api, world: World, p7: P7
) -> None:
    assert (
        stock(
            api, world.manager_a1, world.branch_a1, entry("opening", p7.kit, "2", "kit")
        ).status_code
        == 201
    )
    half = entry("opening", p7.kit, "0.5", "kit")
    assert stock(api, world.manager_a1, world.branch_a1, half).status_code == 422
    assert (
        api.put(world.owner_a, "/inventory/settings", {"kits_may_be_partial": True}).status_code
        == 200
    )
    assert stock(api, world.manager_a1, world.branch_a1, half).status_code == 201


def test_unit_conversions_table_matches_the_code(admin: Connection) -> None:
    from app.services.inventory_units import ENTRY_UNITS

    rows = {
        r[0]: (r[1], D(r[2]))
        for r in admin.execute(text("SELECT unit, base_unit, factor FROM salonos.unit_conversions"))
    }
    assert rows == {unit: (base, factor) for unit, (base, factor) in ENTRY_UNITS.items()}


# --------------------------------------------------------------------------- append-only and corrections
def test_the_ledger_cannot_be_edited_or_deleted_even_by_the_table_owner(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _open(api, world, p7, p7.colour, "100")
    for sql in (
        "UPDATE salonos.stock_movements SET quantity = 1",
        "DELETE FROM salonos.stock_movements",
    ):
        with pytest.raises(DBAPIError):
            admin.execute(text(sql))
        admin.rollback()


def test_a_reversal_cancels_the_original_and_cannot_be_repeated(
    api: Api, world: World, p7: P7
) -> None:
    _open(api, world, p7, p7.colour, "100")
    moved = stock(
        api, world.manager_a1, world.branch_a1, entry("wastage", p7.colour, "30", reason="spill")
    )
    original = moved.json()[0]
    reverse = post_key(
        api,
        world.manager_a1,
        f"/stock/movements/{original['id']}/reverse",
        {"reason": "entered twice"},
    )
    assert reverse.status_code == 201, reverse.text
    body = reverse.json()
    assert body["movement_type"] == "reversal" and body["quantity"] == "30.000"
    assert body["reverses_movement_id"] == original["id"]
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "100.000"
    again = post_key(
        api, world.manager_a1, f"/stock/movements/{original['id']}/reverse", {"reason": "once more"}
    )
    assert again.status_code == 409
    history = api.get(
        world.manager_a1, "/stock/movements", branch_id=str(world.branch_a1), product_id=p7.colour
    ).json()
    assert [m["reversed"] for m in history["items"] if m["id"] == original["id"]] == [True]
    # a reversal is itself final: corrections are new adjustments
    nested = post_key(
        api, world.manager_a1, f"/stock/movements/{body['id']}/reverse", {"reason": "no no"}
    )
    assert nested.status_code == 422


def test_a_reversal_must_exactly_cancel_its_original_at_the_database(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _open(api, world, p7, p7.colour, "100")
    original = stock(
        api, world.manager_a1, world.branch_a1, entry("wastage", p7.colour, "30", reason="spill")
    ).json()[0]
    with pytest.raises(DBAPIError):
        admin.execute(
            text(
                "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, movement_type, quantity, unit, "
                "entered_quantity, entered_unit, reason, reverses_movement_id, actor_id, idempotency_key, request_hash) "
                "VALUES (:o, :b, :p, 'reversal', 7, 'g', 7, 'g', 'partial reversal', :r, :a, 'k-partial-rev', repeat('0', 64))"
            ),
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "p": p7.colour,
                "r": original["id"],
                "a": world.manager_a1.profile_id,
            },
        )
    admin.rollback()


# --------------------------------------------------------------------------- idempotency
def test_a_retry_with_the_same_key_returns_the_same_result_and_writes_nothing_new(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    k = key()
    first = stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "100"), k)
    retry = stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "100"), k)
    assert (first.status_code, retry.status_code) == (201, 200)
    assert (
        retry.headers["Idempotent-Replay"] == "true"
        and retry.json()[0]["id"] == first.json()[0]["id"]
    )
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "100.000"
    different = stock(api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "999"), k)
    assert different.status_code == 409 and error_code(different) == "idempotency_key_reused"
    count = admin.execute(
        text("SELECT count(*) FROM salonos.stock_movements WHERE idempotency_key = :k"), {"k": k}
    ).scalar_one()
    assert count == 1
    missing = api.client.post(
        api.url(f"/branches/{world.branch_a1}/stock/entries"),
        headers=__import__("tests.api_helpers", fromlist=["auth"]).auth(api.keys, world.manager_a1),
        json=entry("opening", p7.colour, "1"),
    )
    assert missing.status_code == 422


def _race(count: int, work: Any) -> list[Any]:
    barrier = threading.Barrier(count)

    def run(i: int) -> Any:
        barrier.wait()
        return work(i)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_concurrent_movements_keep_the_level_equal_to_the_ledger_sum(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _open(api, world, p7, p7.colour, "1000")
    results = _race(
        8,
        lambda i: (
            stock(
                api,
                world.manager_a1,
                world.branch_a1,
                entry("outward", p7.colour, "10", reason="parallel use"),
            ).status_code
        ),
    )
    assert results == [201] * 8
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "920.000"
    ledger = admin.execute(
        text(
            "SELECT sum(quantity) FROM salonos.stock_movements WHERE branch_id = :b AND product_id = :p"
        ),
        {"b": world.branch_a1, "p": p7.colour},
    ).scalar_one()
    assert D(ledger) == D("920")


def test_one_idempotency_key_used_concurrently_writes_exactly_once(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    k = key()
    results = _race(
        5,
        lambda i: (
            stock(
                api, world.manager_a1, world.branch_a1, entry("opening", p7.colour, "50"), k
            ).status_code
        ),
    )
    assert sorted(results).count(201) == 1 and all(c in (200, 201, 409) for c in results), results
    assert level(api, world.manager_a1, world.branch_a1, p7.colour) == "50.000"


def test_the_aggregate_always_equals_the_ledger_after_a_mixed_history(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _open(api, world, p7, p7.colour, "500")
    stock(api, world.manager_a1, world.branch_a1, entry("outward", p7.colour, "120", reason="use"))
    mv = stock(
        api, world.manager_a1, world.branch_a1, entry("wastage", p7.colour, "30", reason="spill")
    ).json()[0]
    post_key(
        api, world.manager_a1, f"/stock/movements/{mv['id']}/reverse", {"reason": "wrong entry"}
    )
    rows = admin.execute(
        text(
            "SELECT l.quantity, (SELECT sum(quantity) FROM salonos.stock_movements m "
            "WHERE m.branch_id = l.branch_id AND m.product_id = l.product_id) FROM salonos.stock_levels l"
        )
    ).all()
    assert rows and all(D(a) == D(b) for a, b in rows)


# --------------------------------------------------------------------------- audit and permissions
def test_stock_changes_are_audited_with_actor_branch_and_lines(
    api: Api, world: World, p7: P7, admin: Connection
) -> None:
    _open(api, world, p7, p7.colour, "100")
    stock(
        api,
        world.manager_a1,
        world.branch_a1,
        entry("wastage", p7.colour, "5", reason="dropped tube"),
    )
    rows = admin.execute(
        text(
            "SELECT action, actor_user_id, branch_id, metadata::text FROM salonos.audit_logs "
            "WHERE organization_id = :o AND action IN ('stock.opening', 'stock.wastage') ORDER BY occurred_at"
        ),
        {"o": world.org_a},
    ).all()
    assert [r[0] for r in rows] == ["stock.opening", "stock.wastage"]
    assert all(r[1] == world.manager_a1.profile_id and r[2] == world.branch_a1 for r in rows)
    assert "dropped tube" in rows[1][3] and str(p7.colour) in rows[1][3]


def test_only_people_with_the_adjust_right_can_record_stock_entries(
    api: Api, world: World, p4: P4, p7: P7
) -> None:
    body = entry("opening", p7.colour, "5")
    for person in (
        p4.reception,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
        world.no_access,
    ):
        assert stock(api, person, world.branch_a1, body).status_code in (403, 404), person
    assert stock(api, p7.manager_a2, world.branch_a1, body).status_code in (
        403,
        404,
    )  # another branch's manager
    assert stock(api, world.owner_a, world.branch_a1, body).status_code == 201
    assert stock(api, world.owner_a, world.branch_b1, body).status_code in (
        403,
        404,
    )  # another tenant's branch

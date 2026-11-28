"""Phase 7 at the database: forced RLS, no deletes, an append-only ledger, trigger-only aggregates, per-branch rows,
write rules per movement type, and the constraints that hold even for the table owner."""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import Person, World
from tests.phase4_helpers import P4
from tests.phase7_helpers import P7, entry, stock

TABLES = [
    "unit_conversions",
    "inventory_settings",
    "suppliers",
    "product_inventory_profiles",
    "branch_stock_settings",
    "stock_batches",
    "stock_movements",
    "stock_levels",
    "purchase_orders",
    "purchase_order_lines",
    "goods_receipts",
    "goods_receipt_lines",
    "stock_transfers",
    "stock_transfer_lines",
    "service_consumptions",
    "service_consumption_lines",
    "invoice_stock_postings",
    "inventory_import_batches",
]


@pytest.fixture
def api(api7: Api) -> Api:
    return api7


def run(database: Database, who: Person | None, sql: str, **params: Any) -> list[Any]:
    with database.transaction(who.auth_user_id if who else None) as session:
        result: Any = session.execute(text(sql), params)
        return list(result.all()) if result.returns_rows else [result.rowcount]


def denied(database: Database, who: Person | None, sql: str, **params: Any) -> bool:
    try:
        out = run(database, who, sql, **params)
    except DBAPIError:
        return True
    return out == [0]


@pytest.fixture
def seeded(api: Api, world: World, p7: P7) -> P7:
    for branch in (world.branch_a1, world.branch_a2):
        stock(api, world.owner_a, branch, entry("opening", p7.colour, "100"))
    return p7


MOVEMENT_INSERT = (
    "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, movement_type, quantity, unit, "
    "entered_quantity, entered_unit, reason, actor_id, idempotency_key, request_hash) "
    "VALUES (:o, :b, :p, :t, :q, 'g', abs(:q), 'g', 'test reason', :a, :k, repeat('0', 64))"
)


def test_every_inventory_table_has_forced_rls_and_the_app_role_cannot_delete(
    admin: Connection,
) -> None:
    for table in TABLES:
        enabled, forced = admin.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": f"salonos.{table}"},
        ).one()
        assert enabled and forced, table
        for privilege in ("DELETE", "TRUNCATE"):
            assert not admin.execute(
                text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), :p)"),
                {"t": f"salonos.{table}", "p": privilege},
            ).scalar_one(), (table, privilege)
    for table in (
        "stock_movements",
        "goods_receipt_lines",
        "service_consumption_lines",
        "stock_batches",
        "unit_conversions",
    ):
        assert not admin.execute(
            text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), 'UPDATE')"),
            {"t": f"salonos.{table}"},
        ).scalar_one(), table
    for table in ("stock_levels", "unit_conversions"):
        assert not admin.execute(
            text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), 'INSERT')"),
            {"t": f"salonos.{table}"},
        ).scalar_one(), table


def test_the_aggregate_cannot_be_written_by_anyone_but_the_ledger_trigger(
    database: Database, world: World, seeded: P7
) -> None:
    for who in (world.manager_a1, world.owner_a):
        assert denied(database, who, "UPDATE salonos.stock_levels SET quantity = 999")
        assert denied(
            database,
            who,
            "INSERT INTO salonos.stock_levels (organization_id, branch_id, product_id, quantity) VALUES (:o, :b, :p, 5)",
            o=world.org_a,
            b=world.branch_a1,
            p=seeded.colour_b,
        )
    assert denied(database, world.manager_a1, "UPDATE salonos.stock_movements SET quantity = 1")
    assert denied(database, world.manager_a1, "DELETE FROM salonos.stock_movements")


def test_ledger_inserts_follow_the_movement_type_and_branch_rights(
    database: Database, world: World, p4: P4, seeded: P7
) -> None:
    base = {"o": world.org_a, "p": seeded.colour}

    def insert(
        who: Person, branch: uuid.UUID, kind: str, qty: int, actor: Person | None = None
    ) -> bool:
        return not denied(
            database,
            who,
            MOVEMENT_INSERT,
            b=branch,
            t=kind,
            q=qty,
            a=(actor or who).profile_id,
            k=uuid.uuid4().hex,
            **base,
        )

    assert insert(world.manager_a1, world.branch_a1, "outward", -1)
    assert not insert(world.manager_a1, world.branch_a2, "outward", -1)  # another branch
    assert not insert(
        world.manager_a1, world.branch_a1, "outward", -1, actor=world.owner_a
    )  # forged actor
    assert not insert(
        p4.reception, world.branch_a1, "inward", 1
    )  # receiving needs inventory.receive
    assert not insert(p4.reception, world.branch_a1, "outward", -1)
    assert insert(p4.reception, world.branch_a1, "sale", -1)  # the biller's own movement type
    assert not insert(p4.reception_a2, world.branch_a1, "sale", -1)  # but only at their own branch
    assert not insert(world.accountant_a_all, world.branch_a1, "outward", -1)
    assert not insert(world.staff_a1, world.branch_a1, "outward", -1)
    assert not insert(world.owner_b, world.branch_a1, "outward", -1)


def test_rows_are_visible_per_branch_for_every_person(
    database: Database, world: World, p4: P4, seeded: P7, api: Api
) -> None:
    body = {
        "supplier_id": seeded.supplier,
        "lines": [{"product_id": seeded.colour, "quantity": "1", "unit": "g"}],
    }
    from tests.phase7_helpers import post_key

    post_key(api, world.manager_a1, f"/branches/{world.branch_a1}/purchase-orders", body)
    for table in ("stock_movements", "stock_levels", "purchase_orders", "purchase_order_lines"):
        sql = f"SELECT count(*) FROM salonos.{table} WHERE branch_id = :b"
        assert run(database, world.manager_a1, sql, b=world.branch_a1)[0][0] >= 1, table
        assert run(database, world.accountant_a_all, sql, b=world.branch_a1)[0][0] >= 1, table
        for outsider in (
            seeded.manager_a2,
            world.accountant_a_a2,
            p4.reception,
            world.staff_a1,
            world.customer_a,
            world.no_access,
            world.owner_b,
        ):
            assert run(database, outsider, sql, b=world.branch_a1)[0][0] == 0, (table, outsider)
    # settings are readable by the biller (posting rule) but not writable
    assert (
        run(database, p4.reception, "SELECT count(*) FROM salonos.inventory_settings")[0][0] == 0
    )  # none yet
    assert denied(
        database,
        p4.reception,
        "INSERT INTO salonos.inventory_settings (organization_id) VALUES (:o)",
        o=world.org_a,
    )


def test_definer_functions_answer_only_the_authorized(
    database: Database, world: World, p4: P4, seeded: P7
) -> None:
    branches = "SELECT count(*) FROM salonos_private.transfer_branches(:o)"
    assert (
        run(database, world.manager_a1, branches, o=world.org_a)[0][0] == 2
    )  # A1 and A2 (destinations)
    for outsider in (
        p4.reception,
        world.staff_a1,
        world.customer_a,
        world.no_access,
        world.owner_b,
    ):
        assert run(database, outsider, branches, o=world.org_a)[0][0] == 0, outsider
    info = "SELECT count(*) FROM salonos_private.product_stock_info(:o, :p)"
    assert run(database, p4.reception, info, o=world.org_a, p=seeded.shampoo)[0][0] == 1
    for outsider in (world.staff_a1, world.customer_a, world.no_access, world.owner_b):
        assert run(database, outsider, info, o=world.org_a, p=seeded.shampoo)[0][0] == 0, outsider
    shop = "SELECT count(*) FROM salonos_private.retail_products_for_sale(:o, :b)"
    assert run(database, p4.reception, shop, o=world.org_a, b=world.branch_a1)[0][0] == 2
    assert (
        run(database, p4.reception, shop, o=world.org_a, b=world.branch_a2)[0][0] == 0
    )  # not their branch
    names = "SELECT count(*) FROM salonos_private.inventory_profile_names(:o, ARRAY[:a]::uuid[])"
    assert (
        run(database, world.manager_a1, names, o=world.org_a, a=world.owner_a.profile_id)[0][0] == 1
    )
    for outsider in (p4.reception, world.staff_a1, world.customer_a, world.no_access):
        assert run(database, outsider, names, o=world.org_a, a=world.owner_a.profile_id)[0][0] == 0


# --------------------------------------------------------------------------- constraints that hold for everyone
def _movement(admin: Connection, world: World, product: str, **override: Any) -> None:
    values = {
        "o": world.org_a, "b": world.branch_a1, "p": product, "t": "outward", "q": -1, "u": "g", "eq": 1, "eu": "g",
        "r": "test reason", "a": world.owner_a.profile_id, "k": uuid.uuid4().hex, "rev": None, "batch": None,
    }  # fmt: skip
    values.update(override)
    admin.execute(
        text(
            "INSERT INTO salonos.stock_movements (organization_id, branch_id, product_id, batch_id, movement_type, quantity, "
            "unit, entered_quantity, entered_unit, reason, reverses_movement_id, actor_id, idempotency_key, request_hash) "
            "VALUES (:o, :b, :p, :batch, :t, :q, :u, :eq, :eu, :r, :rev, :a, :k, repeat('0', 64))"
        ),
        values,
    )


@pytest.mark.parametrize(
    "override",
    [
        {"t": "inward", "q": -1},  # inward must be positive
        {"t": "outward", "q": 1},  # outward must be negative
        {"t": "consumption", "q": 5},
        {"q": 0},
        {"r": None},  # outward needs a reason
        {"r": "ab"},
        {"t": "adjustment", "r": ""},
        {"u": "kg"},  # the ledger unit is the base unit
        {"u": "ml"},  # and must be the product's own base unit (trigger)
        {"eq": 0},
        {"eu": "tonne"},
        {"t": "bogus"},
        {"t": "reversal"},  # a reversal must point at its original
    ],
)
def test_movement_constraints(
    admin: Connection, world: World, seeded: P7, override: dict[str, Any]
) -> None:
    with pytest.raises(DBAPIError):
        _movement(admin, world, seeded.colour, **override)
    admin.rollback()


def test_a_batch_must_belong_to_the_same_product_and_branch(
    admin: Connection, world: World, api: Api, seeded: P7
) -> None:
    batch = uuid.uuid4()
    admin.execute(
        text(
            "INSERT INTO salonos.stock_batches (id, organization_id, branch_id, product_id, batch_code, created_by) VALUES (:i, :o, :b, :p, 'X', :c)"
        ),
        {
            "i": batch,
            "o": world.org_a,
            "b": world.branch_a1,
            "p": seeded.colour,
            "c": world.owner_a.profile_id,
        },
    )
    admin.commit()
    _movement(admin, world, seeded.colour, batch=batch)  # right product and branch: fine
    admin.commit()
    for product, extra in (
        (seeded.colour_b, {"batch": batch}),
        (seeded.colour, {"b": world.branch_a2, "batch": batch}),
    ):
        with pytest.raises(DBAPIError):
            _movement(admin, world, product, **extra)
        admin.rollback()


def test_transfer_and_receipt_shapes_are_enforced(
    admin: Connection, world: World, seeded: P7
) -> None:
    for sql, params in (
        (
            "INSERT INTO salonos.stock_transfers (organization_id, from_branch_id, to_branch_id, requested_by, idempotency_key, request_hash) VALUES (:o, :b, :b, :a, :k, repeat('0', 64))",
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "a": world.owner_a.profile_id,
                "k": uuid.uuid4().hex,
            },
        ),
        (
            "INSERT INTO salonos.stock_transfers (organization_id, from_branch_id, to_branch_id, requested_by, idempotency_key, request_hash, status) VALUES (:o, :b, :c, :a, :k, repeat('0', 64), 'received')",
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "c": world.branch_a2,
                "a": world.owner_a.profile_id,
                "k": uuid.uuid4().hex,
            },
        ),
        (
            "INSERT INTO salonos.purchase_orders (organization_id, branch_id, supplier_id, created_by, idempotency_key, request_hash, status) VALUES (:o, :b, :s, :a, :k, repeat('0', 64), 'cancelled')",
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "s": seeded.supplier,
                "a": world.owner_a.profile_id,
                "k": uuid.uuid4().hex,
            },
        ),
        (
            "INSERT INTO salonos.suppliers (organization_id, name, created_by) VALUES (:o, '   ', :a)",
            {"o": world.org_a, "a": world.owner_a.profile_id},
        ),
    ):
        with pytest.raises(DBAPIError):
            admin.execute(text(sql), params)
        admin.rollback()
    # a supplier name is unique per organization, ignoring case and spaces
    with pytest.raises(DBAPIError):
        admin.execute(
            text(
                "INSERT INTO salonos.suppliers (organization_id, name, created_by) VALUES (:o, ' TEST supplier ONE', :a)"
            ),
            {"o": world.org_a, "a": world.owner_a.profile_id},
        )
    admin.rollback()


def test_the_unit_table_holds_physical_definitions_and_nothing_is_seeded(admin: Connection) -> None:
    assert admin.execute(text("SELECT count(*) FROM salonos.unit_conversions")).scalar_one() == 6
    for column in (
        "consumption_trigger",
        "retail_stock_posting",
        "overuse_tolerance_percent",
        "expiry_alert_days",
        "kits_may_be_partial",
    ):
        default = admin.execute(
            text(
                "SELECT column_default FROM information_schema.columns WHERE table_schema = 'salonos' AND table_name = 'inventory_settings' AND column_name = :c"
            ),
            {"c": column},
        ).scalar_one()
        assert default is None, column  # every policy value starts undecided


def test_roles_carry_the_documented_inventory_permissions(admin: Connection) -> None:
    rows = admin.execute(
        text(
            "SELECT r.key, array_agg(p.key ORDER BY p.key) FROM salonos.roles r "
            "JOIN salonos.role_permissions rp ON rp.role_id = r.id JOIN salonos.permissions p ON p.id = rp.permission_id "
            "WHERE p.key LIKE 'inventory.%' GROUP BY r.key"
        )
    ).all()
    by_role = {k: set(v) for k, v in rows}
    assert len(by_role["owner"]) == 14  # Stage 5 added consume.own and consume.review
    assert by_role["branch_manager"] == by_role["owner"] - {
        "inventory.configure",
        "inventory.supplier.manage",
        "inventory.import.approve",
    }
    assert by_role["accountant"] == {"inventory.read", "inventory.report"}
    assert by_role["staff"] == {"inventory.consume.own"}  # Stage 5: their own appointments only
    for role in ("receptionist", "customer"):
        assert role not in by_role  # nobody else gets inventory rights by default

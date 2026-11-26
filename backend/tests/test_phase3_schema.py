"""Constraints on the Phase 3 tables (run as the owner so only the schema itself is under test)."""

from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from tests.helpers import World
from tests.phase3_seed import Seed, one

EXPECTED_UNIQUE_INDEXES = [
    "ux_service_categories_name",
    "ux_services_name",
    "ux_service_variants_label",
    "ux_service_variants_standard",
    "ux_staff_designations_name",
    "ux_staff_members_user",
    "ux_staff_branch_assignments_primary",
    "ux_products_identity",
    "ux_products_barcode",
    "ux_product_groups_name",
    "ux_service_product_mappings_line",
]


def fails(admin: Connection, sql: str, **params: Any) -> None:
    """The statement must violate a constraint. Only it is undone (SAVEPOINT); earlier setup rows survive."""
    with pytest.raises(IntegrityError), admin.begin_nested():
        admin.execute(text(sql), params)


def test_every_partial_and_expression_unique_index_exists(admin: Connection) -> None:
    present = {
        r[0]
        for r in admin.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = 'salonos'")
        )
    }
    assert set(EXPECTED_UNIQUE_INDEXES) <= present
    unique = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indisunique AND i.relnamespace = 'salonos'::regnamespace"
            )
        )
    }
    assert set(EXPECTED_UNIQUE_INDEXES) <= unique


def test_service_names_are_unique_per_audience_case_insensitively_among_live_services(
    admin: Connection, world: World
) -> None:
    sql = "INSERT INTO salonos.services (organization_id, name, audience, status) VALUES (:o, :n, :a, :s)"
    admin.execute(text(sql), {"o": world.org_a, "n": "Cut", "a": "men", "s": "active"})
    admin.execute(
        text(sql), {"o": world.org_a, "n": "Cut", "a": "women", "s": "active"}
    )  # other audience: fine
    admin.execute(
        text(sql), {"o": world.org_b, "n": "Cut", "a": "men", "s": "active"}
    )  # other organization: fine
    fails(admin, sql, o=world.org_a, n="CUT", a="men", s="draft")
    admin.execute(
        text(
            "UPDATE salonos.services SET status = 'archived' WHERE organization_id = :o AND name = 'Cut' AND audience = 'men'"
        ),
        {"o": world.org_a},
    )
    admin.execute(
        text(sql), {"o": world.org_a, "n": "Cut", "a": "men", "s": "active"}
    )  # archived names are free again


def test_variant_labels_and_the_single_standard_variant(
    admin: Connection, world: World, seed: Seed
) -> None:
    # a fresh service: the seeded ones already carry their standard variant
    svc = one(
        admin,
        "INSERT INTO salonos.services (organization_id, name, status) VALUES (:o, 'Fresh', 'active') RETURNING id",
        o=world.org_a,
    )
    add = "INSERT INTO salonos.service_variants (organization_id, service_id, label, regular_price) VALUES (:o, :s, :l, 1)"
    admin.execute(text(add), {"o": world.org_a, "s": svc, "l": "Short"})
    fails(admin, add, o=world.org_a, s=svc, l="short")
    admin.execute(
        text(add), {"o": world.org_a, "s": svc, "l": None}
    )  # the one standard (unlabeled) variant
    fails(admin, add, o=world.org_a, s=svc, l=None)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO salonos.services (organization_id, name, audience) VALUES (:o, 'x', 'kids')",
        "INSERT INTO salonos.services (organization_id, name, status) VALUES (:o, 'x', 'live')",
        "INSERT INTO salonos.services (organization_id, name, duration_minutes) VALUES (:o, 'x', 0)",
        "INSERT INTO salonos.services (organization_id, name, duration_minutes) VALUES (:o, 'x', 1441)",
        "INSERT INTO salonos.services (organization_id, name, buffer_minutes) VALUES (:o, 'x', -1)",
        "INSERT INTO salonos.services (organization_id, name, source) VALUES (:o, 'x', 'scraped')",
        "INSERT INTO salonos.products (organization_id, name, base_unit) VALUES (:o, 'x', 'litre')",
        "INSERT INTO salonos.products (organization_id, name, base_unit, pack_size) VALUES (:o, 'x', 'g', 0)",
        "INSERT INTO salonos.products (organization_id, name, base_unit, kind) VALUES (:o, 'x', 'g', 'wholesale')",
        "INSERT INTO salonos.product_groups (organization_id, name, base_unit) VALUES (:o, 'x', 'bottle')",
        "INSERT INTO salonos.staff_members (organization_id, full_name, status) VALUES (:o, 'x', 'fired')",
    ],
)
def test_check_constraints_on_domain_values(admin: Connection, world: World, sql: str) -> None:
    fails(admin, sql, o=world.org_a)


def test_price_and_member_rules(admin: Connection, world: World, seed: Seed) -> None:
    base = "INSERT INTO salonos.service_variants (organization_id, service_id, label, {cols}) VALUES (:o, :s, :l, {vals})"
    for cols, vals in (
        ("regular_price", "-1"),
        ("member_price", "-1"),
        (
            "regular_price, member_price, member_available",
            "100, 90, false",
        ),  # NA for members cannot carry a price
        ("duration_minutes", "0"),
    ):
        fails(
            admin, base.format(cols=cols, vals=vals), o=world.org_a, s=seed.active_service, l="Bad"
        )
    # a NULL price is allowed (price not yet known) and is never coerced to 0
    admin.execute(
        text(base.format(cols="regular_price", vals="NULL")),
        {"o": world.org_a, "s": seed.active_service, "l": "Unknown"},
    )
    assert (
        one(
            admin,
            "SELECT regular_price IS NULL FROM salonos.service_variants WHERE label = 'Unknown' AND service_id = :s",
            s=seed.active_service,
        )
        is True
    )


def test_one_active_primary_branch_per_staff_member(
    admin: Connection, world: World, seed: Seed
) -> None:
    other = "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id, is_primary) VALUES (:o, :s, :b, :p)"
    admin.execute(
        text(other), {"o": world.org_a, "s": seed.staff_unassigned, "b": world.branch_a1, "p": True}
    )
    fails(
        admin, other, o=world.org_a, s=seed.staff_unassigned, b=world.branch_a2, p=True
    )  # second primary
    # Stage 3 rule: only one ACTIVE branch per staff member, so the earlier row is ended first
    admin.execute(
        text("UPDATE salonos.staff_branch_assignments SET status = 'ended' WHERE staff_id = :s"),
        {"s": seed.staff_unassigned},
    )
    admin.execute(
        text(other),
        {"o": world.org_a, "s": seed.staff_unassigned, "b": world.branch_a2, "p": False},
    )
    fails(
        admin, other, o=world.org_a, s=seed.staff_unassigned, b=world.branch_a2, p=False
    )  # same pair twice


def test_a_login_can_be_linked_to_one_staff_record_per_organization(
    admin: Connection, world: World, seed: Seed
) -> None:
    link = "UPDATE salonos.staff_members SET user_profile_id = :u WHERE id = :s"
    admin.execute(text(link), {"u": world.staff_a1.profile_id, "s": seed.staff_a1})
    fails(admin, link, u=world.staff_a1.profile_id, s=seed.staff_a2)


def test_product_identity_and_barcode_uniqueness(admin: Connection, world: World) -> None:
    sql = "INSERT INTO salonos.products (organization_id, name, brand, shade_code, base_unit, barcode, status) VALUES (:o, :n, :b, :c, 'g', :bar, 'active')"
    admin.execute(
        text(sql), {"o": world.org_a, "n": "Colour", "b": "Brand", "c": "6-0", "bar": "111"}
    )
    fails(admin, sql, o=world.org_a, n="COLOUR", b="brand", c="6-0", bar=None)
    admin.execute(
        text(sql), {"o": world.org_a, "n": "Colour", "b": "Brand", "c": "7-0", "bar": None}
    )  # other shade
    fails(admin, sql, o=world.org_a, n="Other", b=None, c=None, bar="111")
    admin.execute(
        text(sql), {"o": world.org_b, "n": "Colour", "b": "Brand", "c": "6-0", "bar": "111"}
    )  # other tenant


MAPPING = (
    "INSERT INTO salonos.service_product_mappings (organization_id, service_id, product_id, product_group_id, quantity_mode, "
    "quantity, quantity_min, quantity_max, unit, status, approved_at, effective_from, effective_to) "
    "VALUES (:o, :s, :p, :g, :mode, :q, :lo, :hi, :u, :st, :ap, :f, :t)"
)


def mapping_params(world: World, seed: Seed, **override: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "o": world.org_a,
        "s": seed.active_service,
        "p": seed.product,
        "g": None,
        "mode": "fixed",
        "q": 5,
        "lo": None,
        "hi": None,
        "u": "g",
        "st": "draft",
        "ap": None,
        "f": "2021-01-01",
        "t": None,
    }
    params.update(override)
    return params


@pytest.mark.parametrize(
    "override",
    [
        {"p": None, "g": None},  # neither target
        {"g": "GROUP"},  # both targets
        {"mode": "fixed", "q": None},
        {"mode": "fixed", "q": 0},
        {"mode": "fixed", "lo": 1},
        {"mode": "fixed", "u": None},
        {"mode": "range", "q": None, "lo": 5, "hi": 2},
        {"mode": "range", "q": 5, "lo": 1, "hi": 2},
        {"mode": "range", "q": None, "lo": None, "hi": 2},
        {"mode": "actual", "q": 5},
        {"mode": "actual", "q": None, "u": None},
        {"mode": "excluded", "q": 5, "u": None},
        {"mode": "nonsense"},
        {"u": "kg"},
        {"f": "2021-02-01", "t": "2021-01-01"},
        {"st": "active", "ap": None},  # approval is mandatory for active lines
        {"st": "live"},
    ],
)
def test_mapping_line_shapes_are_enforced_by_the_database(
    admin: Connection, world: World, seed: Seed, override: dict[str, Any]
) -> None:
    if override.get("g") == "GROUP":
        override = {**override, "g": seed.group}
    fails(admin, MAPPING, **mapping_params(world, seed, **override))


@pytest.mark.parametrize(
    "override",
    [
        {},
        {"mode": "range", "q": None, "lo": 15, "hi": 20},
        {"mode": "range", "q": None, "lo": 0, "hi": 0},
        {"mode": "actual", "q": None},
        {"mode": "excluded", "q": None, "u": None},
        {"p": None, "g": "GROUP"},
        {"st": "active", "ap": "2026-01-01T00:00:00Z"},
    ],
)
def test_valid_mapping_shapes_are_accepted(
    admin: Connection, world: World, seed: Seed, override: dict[str, Any]
) -> None:
    if override.get("g") == "GROUP":
        override = {**override, "g": seed.group}
    admin.execute(text(MAPPING), mapping_params(world, seed, **override))


def test_mapping_line_identity_treats_null_scopes_as_equal(
    admin: Connection, world: World, seed: Seed
) -> None:
    """NULL branch/variant must still collide (a plain UNIQUE would let duplicates through)."""
    admin.execute(text(MAPPING), mapping_params(world, seed, f="2030-01-01"))
    fails(admin, MAPPING, **mapping_params(world, seed, f="2030-01-01"))
    admin.execute(
        text(MAPPING), mapping_params(world, seed, f="2030-02-01")
    )  # other start date: fine
    admin.execute(
        text(
            "UPDATE salonos.service_product_mappings SET status = 'archived' WHERE effective_from = '2030-01-01' AND organization_id = :o"
        ),
        {"o": world.org_a},
    )
    admin.execute(
        text(MAPPING), mapping_params(world, seed, f="2030-01-01")
    )  # archived lines free the slot


def test_updated_at_triggers_exist_on_every_timestamped_table(admin: Connection) -> None:
    timestamped = [
        t
        for t in (
            "service_categories",
            "services",
            "service_variants",
            "branch_variant_overrides",
            "staff_designations",
            "staff_members",
            "staff_branch_assignments",
            "products",
            "product_groups",
            "service_product_mappings",
        )
    ]
    triggers = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid WHERE NOT t.tgisinternal AND t.tgname LIKE 'trg\\_%\\_updated\\_at'"
            )
        )
    }
    assert set(timestamped) <= triggers


def test_reference_data_for_new_permissions_and_no_business_rows_are_seeded(
    admin: Connection,
) -> None:
    perms = {r[0] for r in admin.execute(text("SELECT key FROM salonos.permissions"))}
    assert {
        "catalogue.read",
        "catalogue.manage",
        "staff.read",
        "staff.manage",
        "product.read",
        "product.manage",
        "mapping.read",
        "mapping.manage",
    } <= perms
    bundle = {
        r[0]: set(r[1])
        for r in admin.execute(
            text(
                "SELECT r.key, array_agg(p.key) FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE p.key ~ '^(catalogue|staff|product|mapping)\\.' GROUP BY r.key"
            )
        )
    }
    assert bundle["owner"] == {
        f"{a}.{b}" for a in ("catalogue", "staff", "product", "mapping") for b in ("read", "manage")
    } | {
        "staff.contact.read"
    }  # D-13: contact details are a separate right held by Owner and Manager
    assert not any(
        p.endswith(".manage")
        for key in ("branch_manager", "accountant", "staff", "customer")
        for p in bundle[key]
    )
    assert bundle["customer"] == {"catalogue.read"}
    assert "staff.read" not in bundle["staff"]  # staff do not see colleagues' records by default

"""Row Level Security for the Phase 3 tables, exercised as the restricted role (not through the API)."""

import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.helpers import Person, World, affected_rows
from tests.phase3_seed import Seed, one
from tests.test_rls_isolation import ids, rows

NEW_TABLES = [
    "service_categories",
    "services",
    "service_variants",
    "branch_variant_overrides",
    "staff_designations",
    "staff_members",
    "staff_branch_assignments",
    "staff_service_skills",
    "products",
    "product_groups",
    "product_group_members",
    "service_product_mappings",
]


def visible(
    database: Database, who: Person | None, table: str, column: str = "id"
) -> set[uuid.UUID]:
    return {r[0] for r in rows(database, who, f"SELECT {column} FROM salonos.{table}")}


# --------------------------------------------------------------------------- tenant isolation
@pytest.mark.parametrize(
    "table", [t for t in NEW_TABLES if t not in ("staff_service_skills", "product_group_members")]
)
def test_another_organizations_owner_sees_none_of_these_rows(
    database: Database, world: World, seed: Seed, table: str
) -> None:
    mine = visible(database, world.owner_a, table)
    assert mine, f"owner A should see rows in {table}"
    assert not (visible(database, world.owner_b, table) & mine)
    assert visible(database, None, table) == set()


def test_join_tables_are_isolated_too(database: Database, world: World, seed: Seed) -> None:
    for table, column in (
        ("staff_service_skills", "staff_id"),
        ("product_group_members", "group_id"),
    ):
        assert visible(database, world.owner_a, table, column)
        assert not visible(database, world.owner_b, table, column)


# --------------------------------------------------------------------------- catalogue visibility
def test_drafts_are_visible_only_to_catalogue_managers(
    database: Database, world: World, seed: Seed
) -> None:
    assert {seed.active_service, seed.draft_service} <= visible(database, world.owner_a, "services")
    for person in (world.manager_a1, world.accountant_a_a2, world.staff_a1, world.customer_a):
        services = visible(database, person, "services")
        assert seed.active_service in services and seed.draft_service not in services, person.email
        variants = visible(database, person, "service_variants")
        assert seed.active_variant in variants and seed.draft_variant not in variants, person.email


def test_branch_overrides_are_visible_only_for_branches_the_caller_may_read(
    database: Database, world: World, seed: Seed
) -> None:
    assert visible(database, world.manager_a1, "branch_variant_overrides") == {seed.override_a1}
    assert visible(database, world.staff_a1, "branch_variant_overrides") == {seed.override_a1}
    assert visible(database, world.accountant_a_a2, "branch_variant_overrides") == {
        seed.override_a2
    }
    assert {seed.override_a1, seed.override_a2} <= visible(
        database, world.owner_a, "branch_variant_overrides"
    )
    assert {seed.override_a1, seed.override_a2} <= visible(
        database, world.customer_a, "branch_variant_overrides"
    )  # org-wide read


# --------------------------------------------------------------------------- staff visibility
def test_staff_rows_follow_branch_assignments(database: Database, world: World, seed: Seed) -> None:
    assert {seed.staff_a1, seed.staff_a2, seed.staff_unassigned} <= visible(
        database, world.owner_a, "staff_members"
    )
    assert visible(database, world.manager_a1, "staff_members") == {seed.staff_a1}
    assert visible(database, world.accountant_a_a2, "staff_members") == {seed.staff_a2}
    assert {seed.staff_a1, seed.staff_a2, seed.staff_unassigned} <= visible(
        database, world.accountant_a_all, "staff_members"
    )
    # skills and assignments follow the same rule
    assert visible(database, world.manager_a1, "staff_service_skills", "staff_id") == {
        seed.staff_a1
    }
    assert visible(database, world.manager_a1, "staff_branch_assignments", "staff_id") == {
        seed.staff_a1
    }


@pytest.mark.parametrize("who", ["staff_a1", "customer_a", "no_access"])
def test_roles_without_staff_read_see_no_staff_data(
    database: Database, world: World, seed: Seed, who: str
) -> None:
    person = getattr(world, who)
    for table in (
        "staff_members",
        "staff_branch_assignments",
        "staff_service_skills",
        "staff_designations",
    ):
        assert visible(database, person, table, "organization_id") == set(), (who, table)


# --------------------------------------------------------------------------- product and mapping visibility
def test_products_and_groups_follow_product_read_and_status(
    database: Database, world: World, seed: Seed
) -> None:
    assert {seed.product, seed.draft_product} <= visible(database, world.owner_a, "products")
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1):
        products = visible(database, person, "products")
        assert seed.product in products and seed.draft_product not in products, person.email
        assert seed.group in visible(database, person, "product_groups")
    assert (
        visible(database, world.customer_a, "products") == set()
    )  # customers have no product.read
    assert visible(database, world.customer_a, "product_groups") == set()


def test_mapping_lines_branch_overrides_and_drafts(
    database: Database, world: World, seed: Seed
) -> None:
    owner = visible(database, world.owner_a, "service_product_mappings")
    assert {seed.map_default, seed.map_a1, seed.map_a2, seed.map_draft} <= owner
    staff = visible(database, world.staff_a1, "service_product_mappings")
    assert staff == {
        seed.map_default,
        seed.map_a1,
    }  # organization default + own branch, active only
    assert visible(database, world.accountant_a_a2, "service_product_mappings") == {
        seed.map_default,
        seed.map_a2,
    }
    assert visible(database, world.customer_a, "service_product_mappings") == set()
    assert seed.map_draft not in visible(database, world.manager_a1, "service_product_mappings")


# --------------------------------------------------------------------------- writes
WRITES = {
    "services": "INSERT INTO salonos.services (organization_id, name) VALUES (:o, 'Sneaky')",
    "service_categories": "INSERT INTO salonos.service_categories (organization_id, name) VALUES (:o, 'Sneaky')",
    "products": "INSERT INTO salonos.products (organization_id, name, base_unit) VALUES (:o, 'Sneaky', 'g')",
    "staff_members": "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, 'Sneaky')",
    "staff_designations": "INSERT INTO salonos.staff_designations (organization_id, name) VALUES (:o, 'Sneaky')",
    "product_groups": "INSERT INTO salonos.product_groups (organization_id, name, base_unit) VALUES (:o, 'Sneaky', 'g')",
}


@pytest.mark.parametrize("table", WRITES)
def test_read_only_roles_cannot_insert(
    database: Database, world: World, seed: Seed, table: str
) -> None:
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1, world.customer_a):
        with pytest.raises(DBAPIError), database.transaction(person.auth_user_id) as session:
            session.execute(text(WRITES[table]), {"o": world.org_a})


@pytest.mark.parametrize("table", WRITES)
def test_owners_cannot_write_into_another_organization(
    database: Database, world: World, seed: Seed, table: str
) -> None:
    with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
        session.execute(text(WRITES[table]), {"o": world.org_b})
    with database.transaction(
        world.owner_a.auth_user_id
    ) as session:  # ...but may write into their own
        session.execute(text(WRITES[table]), {"o": world.org_a})


def test_read_only_roles_cannot_update_and_managers_cannot_move_rows(
    database: Database, world: World, seed: Seed
) -> None:
    with database.transaction(world.manager_a1.auth_user_id) as session:
        result = session.execute(
            text("UPDATE salonos.services SET name = 'Hacked' WHERE id = :i"),
            {"i": seed.active_service},
        )
        assert affected_rows(result) == 0
    with database.transaction(world.staff_a1.auth_user_id) as session:
        result = session.execute(text("UPDATE salonos.service_product_mappings SET quantity = 999"))
        assert affected_rows(result) == 0
    for table in ("services", "products", "staff_members", "service_product_mappings"):
        with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
            session.execute(
                text(f"UPDATE salonos.{table} SET organization_id = :b"), {"b": world.org_b}
            )


def test_no_delete_privilege_on_any_new_table(database: Database, world: World, seed: Seed) -> None:
    for table in NEW_TABLES:
        with pytest.raises(DBAPIError), database.transaction(world.owner_a.auth_user_id) as session:
            session.execute(text(f"DELETE FROM salonos.{table}"))


def test_branch_scoped_overrides_are_writable_only_with_a_branch_grant(
    database: Database, world: World, seed: Seed
) -> None:
    sql = "UPDATE salonos.branch_variant_overrides SET regular_price = 1 WHERE id = :i"
    for person in (world.manager_a1, world.staff_a1):
        with database.transaction(person.auth_user_id) as session:
            assert affected_rows(session.execute(text(sql), {"i": seed.override_a1})) == 0
    with database.transaction(world.owner_a.auth_user_id) as session:
        assert affected_rows(session.execute(text(sql), {"i": seed.override_a1})) == 1


# --------------------------------------------------------------------------- cross-tenant integrity (composite foreign keys)
@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO salonos.services (organization_id, category_id, name) VALUES (:a, (SELECT id FROM salonos.service_categories WHERE organization_id = :b LIMIT 1), 'X')",
        "INSERT INTO salonos.service_variants (organization_id, service_id) VALUES (:a, :b_service)",
        "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:a, :a_staff, :b_branch)",
        "INSERT INTO salonos.service_product_mappings (organization_id, service_id, product_id, quantity_mode, quantity, unit) VALUES (:a, :a_service, :b_product, 'fixed', 1, 'g')",
        "INSERT INTO salonos.service_product_mappings (organization_id, service_id, product_id, quantity_mode, quantity, unit) VALUES (:a, :b_service, :a_product, 'fixed', 1, 'g')",
        "INSERT INTO salonos.product_group_members (organization_id, group_id, product_id) VALUES (:a, :a_group, :b_product)",
        "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id) VALUES (:a, :b_branch, :a_variant)",
    ],
)
def test_a_row_can_never_reference_another_organizations_parent(
    admin: Connection, world: World, seed: Seed, sql: str
) -> None:
    """Even the owner connection (which bypasses RLS) cannot create cross-tenant references."""
    admin.execute(
        text(
            "INSERT INTO salonos.service_categories (organization_id, name) VALUES (:b, 'B cat') ON CONFLICT DO NOTHING"
        ),
        {"b": world.org_b},
    )
    params = {
        "a": world.org_a,
        "b": world.org_b,
        "b_service": seed.org_b_service,
        "a_service": seed.active_service,
        "b_product": seed.org_b_product,
        "a_product": seed.product,
        "a_staff": seed.staff_a1,
        "b_branch": world.branch_b1,
        "a_group": seed.group,
        "a_variant": seed.active_variant,
    }
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        admin.execute(text(sql), params)
    admin.rollback()


def test_a_mapping_variant_must_belong_to_its_service(
    admin: Connection, world: World, seed: Seed
) -> None:
    from sqlalchemy.exc import IntegrityError

    other_service = one(
        admin,
        "INSERT INTO salonos.services (organization_id, name, status) VALUES (:o, 'Other', 'active') RETURNING id",
        o=world.org_a,
    )
    with pytest.raises(IntegrityError):
        admin.execute(
            text(
                "INSERT INTO salonos.service_product_mappings (organization_id, service_id, variant_id, product_id, quantity_mode, quantity, unit) "
                "VALUES (:o, :s, :v, :p, 'fixed', 1, 'g')"
            ),
            {"o": world.org_a, "s": other_service, "v": seed.active_variant, "p": seed.product},
        )
    admin.rollback()


# --------------------------------------------------------------------------- helper-function semantics
def test_has_permission_anywhere_matches_the_python_rule_for_every_combination(
    database: Database, world: World
) -> None:
    from tests.test_permissions import ALL_PERMISSIONS, load_context

    people = [
        world.owner_a,
        world.manager_a1,
        world.accountant_a_all,
        world.accountant_a_a2,
        world.staff_a1,
        world.customer_a,
        world.owner_b,
        world.no_access,
    ]
    checked = 0
    for person in people:
        ctx = load_context(database, person)
        for org in (world.org_a, world.org_b):
            for permission in ALL_PERMISSIONS:
                with database.transaction(person.auth_user_id) as session:
                    sql = session.execute(
                        text("SELECT salonos_private.has_permission_anywhere(:o, :p)"),
                        {"o": org, "p": permission},
                    ).scalar_one()
                assert ctx.has_permission_anywhere_in(permission, org) == sql, (
                    person.email,
                    org,
                    permission,
                )
                checked += 1
    assert checked == len(people) * 2 * len(ALL_PERMISSIONS)


def test_branch_belongs_to_org_helper(database: Database, world: World) -> None:
    def check(org: uuid.UUID, branch: uuid.UUID) -> bool:
        with database.transaction(world.customer_a.auth_user_id) as session:
            return bool(
                session.execute(
                    text("SELECT salonos_private.branch_belongs_to_org(:o, :b)"),
                    {"o": org, "b": branch},
                ).scalar_one()
            )

    assert (
        check(world.org_a, world.branch_a1)
        and not check(world.org_a, world.branch_b1)
        and not check(world.org_a, uuid.uuid4())
    )
    assert ids([(world.org_a,)]) == {world.org_a}  # keeps the shared helper import exercised

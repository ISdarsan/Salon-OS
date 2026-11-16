"""Seed data for the Phase 3 database tests (synthetic): an organization-A catalogue, staff and mapping set,
plus one service and product in organization B for isolation checks."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.helpers import World


@dataclass(frozen=True)
class Seed:
    category: uuid.UUID
    active_service: uuid.UUID
    draft_service: uuid.UUID
    active_variant: uuid.UUID
    draft_variant: uuid.UUID
    override_a1: uuid.UUID
    override_a2: uuid.UUID
    staff_a1: uuid.UUID
    staff_a2: uuid.UUID
    staff_unassigned: uuid.UUID
    product: uuid.UUID
    draft_product: uuid.UUID
    group: uuid.UUID
    map_default: uuid.UUID
    map_a1: uuid.UUID
    map_a2: uuid.UUID
    map_draft: uuid.UUID
    org_b_service: uuid.UUID
    org_b_product: uuid.UUID


def one(conn: Connection, sql: str, **params: Any) -> Any:
    return conn.execute(text(sql), params).scalar_one()


def uid(conn: Connection, sql: str, **params: Any) -> uuid.UUID:
    """Run an INSERT ... RETURNING id and return the new id."""
    return uuid.UUID(str(one(conn, sql, **params)))


@pytest.fixture
def seed(admin: Connection, world: World) -> Seed:
    a, b = world.org_a, world.org_b
    category = uid(
        admin,
        "INSERT INTO salonos.service_categories (organization_id, name) VALUES (:o, 'Cat') RETURNING id",
        o=a,
    )

    def service(org: uuid.UUID, name: str, status: str) -> uuid.UUID:
        return uid(
            admin,
            "INSERT INTO salonos.services (organization_id, category_id, name, status) VALUES (:o, :c, :n, :s) RETURNING id",
            o=org,
            c=category if org == a else None,
            n=name,
            s=status,
        )

    def variant(org: uuid.UUID, svc: uuid.UUID, status: str) -> uuid.UUID:
        return uid(
            admin,
            "INSERT INTO salonos.service_variants (organization_id, service_id, regular_price, status) VALUES (:o, :s, 100, :st) RETURNING id",
            o=org,
            s=svc,
            st=status,
        )

    active_service, draft_service = (
        service(a, "Active Svc", "active"),
        service(a, "Draft Svc", "draft"),
    )
    org_b_service = service(b, "B Svc", "active")
    active_variant, draft_variant = (
        variant(a, active_service, "active"),
        variant(a, draft_service, "draft"),
    )
    variant(b, org_b_service, "active")

    def override(branch: uuid.UUID) -> uuid.UUID:
        return uid(
            admin,
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, regular_price) VALUES (:o, :b, :v, 90) RETURNING id",
            o=a,
            b=branch,
            v=active_variant,
        )

    def staff(name: str, branch: uuid.UUID | None) -> uuid.UUID:
        sid = uid(
            admin,
            "INSERT INTO salonos.staff_members (organization_id, full_name) VALUES (:o, :n) RETURNING id",
            o=a,
            n=name,
        )
        if branch:
            admin.execute(
                text(
                    "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"
                ),
                {"o": a, "s": sid, "b": branch},
            )
            admin.execute(
                text(
                    "INSERT INTO salonos.staff_service_skills (organization_id, staff_id, service_id) VALUES (:o, :s, :v)"
                ),
                {"o": a, "s": sid, "v": active_service},
            )
        return sid

    product = uid(
        admin,
        "INSERT INTO salonos.products (organization_id, name, base_unit, status) VALUES (:o, 'P', 'g', 'active') RETURNING id",
        o=a,
    )
    draft_product = uid(
        admin,
        "INSERT INTO salonos.products (organization_id, name, base_unit, status) VALUES (:o, 'PD', 'g', 'draft') RETURNING id",
        o=a,
    )
    org_b_product = uid(
        admin,
        "INSERT INTO salonos.products (organization_id, name, base_unit, status) VALUES (:o, 'PB', 'g', 'active') RETURNING id",
        o=b,
    )
    group = uid(
        admin,
        "INSERT INTO salonos.product_groups (organization_id, name, base_unit, status) VALUES (:o, 'G', 'g', 'active') RETURNING id",
        o=a,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.product_group_members (organization_id, group_id, product_id) VALUES (:o, :g, :p)"
        ),
        {"o": a, "g": group, "p": product},
    )

    def mapping(
        branch: uuid.UUID | None, status: str, product_id: uuid.UUID, start: str
    ) -> uuid.UUID:
        return uid(
            admin,
            "INSERT INTO salonos.service_product_mappings (organization_id, branch_id, service_id, product_id, quantity_mode, quantity, unit, status, approved_at, effective_from) "
            "VALUES (:o, :b, :s, :p, 'fixed', 5, 'g', CAST(:st AS varchar), CASE WHEN CAST(:st AS varchar) = 'active' THEN now() END, CAST(:d AS date)) RETURNING id",
            o=a,
            b=branch,
            s=active_service,
            p=product_id,
            st=status,
            d=start,
        )

    seeded = Seed(
        category=category,
        active_service=active_service,
        draft_service=draft_service,
        active_variant=active_variant,
        draft_variant=draft_variant,
        override_a1=override(world.branch_a1),
        override_a2=override(world.branch_a2),
        staff_a1=staff("Staff At A1", world.branch_a1),
        staff_a2=staff("Staff At A2", world.branch_a2),
        staff_unassigned=staff("Unassigned", None),
        product=product,
        draft_product=draft_product,
        group=group,
        map_default=mapping(None, "active", product, "2020-01-01"),
        map_a1=mapping(world.branch_a1, "active", product, "2020-01-02"),
        map_a2=mapping(world.branch_a2, "active", product, "2020-01-03"),
        map_draft=mapping(None, "draft", draft_product, "2020-01-04"),
        org_b_service=org_b_service,
        org_b_product=org_b_product,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_designations (organization_id, name) VALUES (:o, 'Stylist')"
        ),
        {"o": a},
    )
    admin.commit()
    return seeded

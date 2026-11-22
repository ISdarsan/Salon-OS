"""Products, product groups and the service-product mapping lifecycle (draft -> approve -> end-date/archive)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, add_custom_role, error_code, make_product, make_service
from tests.helpers import KeyPair, World


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


def line(service: dict[str, Any], **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"service_id": service["id"], "quantity_mode": "fixed", "quantity": "20"}
    body.update(fields)
    return body


def create_line(api: Api, who: Any, service: dict[str, Any], **fields: Any) -> dict[str, Any]:
    response = api.post(who, "/service-mappings", line(service, **fields))
    assert response.status_code == 201, response.text
    return dict(response.json())


def approve(api: Api, who: Any, mapping: dict[str, Any]) -> Any:
    return api.post(who, f"/service-mappings/{mapping['id']}/approve")


# --------------------------------------------------------------------------- products
def test_product_master_create_and_identity(api: Api, world: World) -> None:
    product = make_product(
        api,
        world.owner_a,
        "Repair Mask",
        brand="Brand X",
        pack_size="500",
        barcode="8901234567890",
        shade_code=None,
    )
    assert (
        product["base_unit"] == "g"
        and product["kind"] == "consumable"
        and product["status"] == "active"
    )
    assert (
        api.post(
            world.owner_a,
            "/products",
            {"name": "repair mask", "brand": "brand x", "base_unit": "g"},
        ).status_code
        == 409
    )
    assert (
        api.post(
            world.owner_a,
            "/products",
            {"name": "Other", "barcode": "8901234567890", "base_unit": "g"},
        ).status_code
        == 409
    )
    # the same name in another shade is a different product
    assert (
        api.post(
            world.owner_a,
            "/products",
            {"name": "Repair Mask", "brand": "Brand X", "shade_code": "6-0", "base_unit": "g"},
        ).status_code
        == 201
    )


@pytest.mark.parametrize(
    "body",
    [
        {"name": "A", "base_unit": "litre"},
        {"name": "A", "base_unit": "g", "pack_size": "0"},
        {"name": "A", "base_unit": "g", "kind": "wholesale"},
        {"name": "", "base_unit": "g"},
        {"base_unit": "g"},
    ],
)
def test_product_validation(api: Api, world: World, body: dict[str, Any]) -> None:
    assert api.post(world.owner_a, "/products", body).status_code == 422


def test_product_permissions_and_visibility(api: Api, world: World) -> None:
    draft = api.post(world.owner_a, "/products", {"name": "Draft Item", "base_unit": "ml"}).json()
    active = make_product(api, world.owner_a, "Active Item", unit="ml")
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1):
        ids = {p["id"] for p in api.get(person, "/products", limit=200).json()["items"]}
        assert active["id"] in ids and draft["id"] not in ids, person.email
        assert api.post(person, "/products", {"name": "No", "base_unit": "g"}).status_code == 403
    assert draft["id"] in {
        p["id"] for p in api.get(world.owner_a, "/products", limit=200).json()["items"]
    }
    for person in (world.customer_a, world.no_access, world.owner_b):
        assert api.get(person, "/products").status_code == 403, person.email


def test_unit_cannot_change_while_a_product_is_used(api: Api, world: World) -> None:
    service = make_service(api, world.owner_a, "Unit Lock")
    product = make_product(api, world.owner_a, "Locked Unit Product")
    free = make_product(api, world.owner_a, "Free Product")
    assert (
        api.patch(world.owner_a, f"/products/{free['id']}", {"base_unit": "ml"}).status_code == 200
    )
    create_line(api, world.owner_a, service, product_id=product["id"])
    changed = api.patch(world.owner_a, f"/products/{product['id']}", {"base_unit": "ml"})
    assert changed.status_code == 409 and error_code(changed) == "conflict"


# --------------------------------------------------------------------------- groups
def test_groups_hold_products_of_one_unit_and_replace_members(api: Api, world: World) -> None:
    a, b = (
        make_product(api, world.owner_a, "Colour A"),
        make_product(api, world.owner_a, "Colour B"),
    )
    wrong_unit = make_product(api, world.owner_a, "Liquid", unit="ml")
    group = api.post(
        world.owner_a,
        "/product-groups",
        {"name": "Any colour brand", "base_unit": "g", "product_ids": [a["id"], b["id"]]},
    )
    assert group.status_code == 201 and set(group.json()["product_ids"]) == {a["id"], b["id"]}
    assert (
        api.put(
            world.owner_a,
            f"/product-groups/{group.json()['id']}/members",
            {"product_ids": [wrong_unit["id"]]},
        ).status_code
        == 422
    )
    assert (
        api.put(
            world.owner_a,
            f"/product-groups/{group.json()['id']}/members",
            {"product_ids": [str(uuid.uuid4())]},
        ).status_code
        == 422
    )
    replaced = api.put(
        world.owner_a, f"/product-groups/{group.json()['id']}/members", {"product_ids": [b["id"]]}
    )
    assert replaced.json()["product_ids"] == [b["id"]]
    assert (
        api.post(
            world.owner_a, "/product-groups", {"name": "ANY COLOUR BRAND", "base_unit": "g"}
        ).status_code
        == 409
    )


# --------------------------------------------------------------------------- mapping lines: creation
def test_lines_are_always_created_as_drafts_with_the_source_text_kept(
    api: Api, world: World
) -> None:
    service = make_service(api, world.owner_a, "Drafted")
    product = make_product(api, world.owner_a, "Drafted Cream")
    created = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        quantity_mode="range",
        quantity=None,
        quantity_min="15",
        quantity_max="20",
        source_text="15-20 gms",
        notes="from the workbook",
    )
    assert (
        created["status"] == "draft"
        and created["approved_at"] is None
        and created["approved_by"] is None
    )
    assert created["unit"] == "g"  # taken from the product, never guessed
    assert created["source_text"] == "15-20 gms" and created["source"] == "manual"
    # no branch has a time zone here, so the default is the UTC date (the branch-local rule is in test_business_date.py)
    assert created["effective_from"] == datetime.now(UTC).date().isoformat()


@pytest.mark.parametrize(
    "fields",
    [
        {"quantity_mode": "fixed", "quantity": None},
        {"quantity_mode": "fixed", "quantity": "5", "quantity_min": "1"},
        {"quantity_mode": "range", "quantity": None, "quantity_min": "20", "quantity_max": "10"},
        {"quantity_mode": "range", "quantity": "5", "quantity_min": "1", "quantity_max": "2"},
        {"quantity_mode": "actual", "quantity": "5"},
        {"quantity_mode": "excluded", "quantity": "5"},
        {"quantity_mode": "fixed", "quantity": "0"},
        {"quantity_mode": "magic"},
        {"effective_from": "2026-06-10", "effective_to": "2026-06-01"},
    ],
)
def test_quantity_shapes_are_validated(api: Api, world: World, fields: dict[str, Any]) -> None:
    service, product = (
        make_service(api, world.owner_a, "Shapes"),
        make_product(api, world.owner_a, "Shapes Cream"),
    )
    response = api.post(
        world.owner_a, "/service-mappings", line(service, product_id=product["id"], **fields)
    )
    assert response.status_code == 422, fields


def test_target_variant_unit_and_branch_rules(
    api: Api, world: World, client: TestClient, keys: KeyPair
) -> None:
    service = make_service(api, world.owner_a, "Rules")
    other_service = make_service(api, world.owner_a, "Rules Other")
    product = make_product(api, world.owner_a, "Rules Product")
    group = api.post(
        world.owner_a,
        "/product-groups",
        {"name": "Rules Group", "base_unit": "ml", "status": "active"},
    ).json()
    foreign = make_product(Api(client, keys, world.org_b), world.owner_b, "Foreign Product")

    def post(**fields: Any) -> Any:
        return api.post(world.owner_a, "/service-mappings", line(service, **fields))

    assert post().status_code == 422  # neither product nor group
    assert post(product_id=product["id"], product_group_id=group["id"]).status_code == 422  # both
    assert post(product_id=foreign["id"]).status_code == 422  # another tenant's product
    assert post(product_id=str(uuid.uuid4())).status_code == 422
    assert (
        post(product_id=product["id"], unit="ml").status_code == 422
    )  # unit must match the product (no conversion)
    assert (
        post(product_id=product["id"], variant_id=other_service["variants"][0]["id"]).status_code
        == 422
    )
    assert post(product_id=product["id"], branch_id=str(world.branch_b1)).status_code == 422
    assert post(product_id=product["id"], branch_id=str(world.branch_a1)).status_code == 201
    assert post(product_group_id=group["id"], unit="g").status_code == 422
    unknown_service = api.post(
        world.owner_a,
        "/service-mappings",
        {"service_id": str(uuid.uuid4()), "product_id": product["id"], "quantity_mode": "actual"},
    )
    assert unknown_service.status_code == 422


def test_duplicate_line_for_the_same_component_and_start_is_a_conflict(
    api: Api, world: World
) -> None:
    service, product = (
        make_service(api, world.owner_a, "Dup"),
        make_product(api, world.owner_a, "Dup Cream"),
    )
    create_line(api, world.owner_a, service, product_id=product["id"], effective_from="2026-03-01")
    again = api.post(
        world.owner_a,
        "/service-mappings",
        line(service, product_id=product["id"], effective_from="2026-03-01"),
    )
    assert again.status_code == 409


# --------------------------------------------------------------------------- approval lifecycle
def test_approval_is_a_person_confirming_and_is_audited(
    api: Api, world: World, admin: Connection
) -> None:
    service, product = (
        make_service(api, world.owner_a, "Approve"),
        make_product(api, world.owner_a, "Approve Cream"),
    )
    draft = create_line(api, world.owner_a, service, product_id=product["id"])
    approved = approve(api, world.owner_a, draft)
    assert approved.status_code == 200
    body = approved.json()
    assert (
        body["status"] == "active"
        and body["approved_by"] == str(world.owner_a.profile_id)
        and body["approved_at"]
    )
    assert approve(api, world.owner_a, draft).status_code == 409  # only drafts can be approved
    actions = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT action FROM salonos.audit_logs WHERE resource_id = :r ORDER BY occurred_at"
            ),
            {"r": draft["id"]},
        )
    ]
    assert actions == ["mapping.created", "mapping.approved"]


def test_cannot_approve_a_line_whose_product_or_service_is_not_ready(
    api: Api, world: World
) -> None:
    service = make_service(api, world.owner_a, "Ready")
    draft_product = api.post(
        world.owner_a, "/products", {"name": "Not Active Yet", "base_unit": "g"}
    ).json()
    line_ = create_line(api, world.owner_a, service, product_id=draft_product["id"])
    blocked = approve(api, world.owner_a, line_)
    assert blocked.status_code == 422 and "first" in blocked.json()["error"]["message"]
    api.patch(world.owner_a, f"/products/{draft_product['id']}", {"status": "active"})
    assert approve(api, world.owner_a, line_).status_code == 200


def test_overlapping_approved_lines_are_refused(api: Api, world: World) -> None:
    service, product = (
        make_service(api, world.owner_a, "Overlap"),
        make_product(api, world.owner_a, "Overlap Cream"),
    )
    first = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        effective_from="2026-01-01",
        effective_to="2026-06-30",
    )
    assert approve(api, world.owner_a, first).status_code == 200
    clash = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        effective_from="2026-06-01",
        quantity="25",
    )
    assert approve(api, world.owner_a, clash).status_code == 409
    follow = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        effective_from="2026-07-01",
        quantity="25",
    )
    assert approve(api, world.owner_a, follow).status_code == 200


def test_approved_lines_are_immutable_except_end_dating_so_history_is_preserved(
    api: Api, world: World
) -> None:
    service, product = (
        make_service(api, world.owner_a, "History"),
        make_product(api, world.owner_a, "History Cream"),
    )
    active = approve(
        api,
        world.owner_a,
        create_line(
            api, world.owner_a, service, product_id=product["id"], effective_from="2026-01-01"
        ),
    ).json()
    edit = api.patch(world.owner_a, f"/service-mappings/{active['id']}", {"quantity": "99"})
    assert edit.status_code == 422 and "cannot be edited" in edit.json()["error"]["message"]
    ended = api.patch(
        world.owner_a,
        f"/service-mappings/{active['id']}",
        {"effective_to": "2026-06-30", "notes": "replaced"},
    )
    assert (
        ended.status_code == 200
        and ended.json()["effective_to"] == "2026-06-30"
        and ended.json()["quantity"] == "20.000"
    )
    assert (
        api.patch(
            world.owner_a, f"/service-mappings/{active['id']}", {"effective_to": "2025-12-31"}
        ).status_code
        == 422
    )
    replacement = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        effective_from="2026-07-01",
        quantity="30",
    )
    assert approve(api, world.owner_a, replacement).status_code == 200


def test_drafts_are_freely_editable_and_archiving_is_final(api: Api, world: World) -> None:
    service, product = (
        make_service(api, world.owner_a, "Draft Edit"),
        make_product(api, world.owner_a, "Draft Edit Cream"),
    )
    draft = create_line(api, world.owner_a, service, product_id=product["id"])
    edited = api.patch(
        world.owner_a,
        f"/service-mappings/{draft['id']}",
        {"quantity_mode": "range", "quantity": None, "quantity_min": "10", "quantity_max": "12"},
    )
    assert edited.status_code == 200 and edited.json()["quantity_mode"] == "range"
    assert (
        api.patch(
            world.owner_a, f"/service-mappings/{draft['id']}", {"quantity_mode": "fixed"}
        ).status_code
        == 422
    )  # range numbers still set
    archived = api.post(world.owner_a, f"/service-mappings/{draft['id']}/archive")
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    assert (
        api.patch(world.owner_a, f"/service-mappings/{draft['id']}", {"notes": "x"}).status_code
        == 409
    )
    assert approve(api, world.owner_a, draft).status_code == 409


def test_list_filters(api: Api, world: World) -> None:
    service, other = (
        make_service(api, world.owner_a, "List One"),
        make_service(api, world.owner_a, "List Two"),
    )
    product = make_product(api, world.owner_a, "List Cream")
    mine = create_line(api, world.owner_a, service, product_id=product["id"])
    branch_line = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        branch_id=str(world.branch_a1),
        quantity="22",
    )
    create_line(api, world.owner_a, other, product_id=product["id"])
    approve(api, world.owner_a, mine)
    by_service = api.get(world.owner_a, "/service-mappings", service_id=service["id"]).json()
    assert by_service["total"] == 2
    assert (
        api.get(
            world.owner_a, "/service-mappings", service_id=service["id"], scope="default"
        ).json()["total"]
        == 1
    )
    assert [
        i["id"]
        for i in api.get(
            world.owner_a, "/service-mappings", service_id=service["id"], scope="branch"
        ).json()["items"]
    ] == [branch_line["id"]]
    assert (
        api.get(
            world.owner_a, "/service-mappings", service_id=service["id"], status="active"
        ).json()["total"]
        == 1
    )
    assert api.get(world.owner_a, "/service-mappings", scope="nonsense").status_code == 422


# --------------------------------------------------------------------------- permissions
def test_read_only_roles_see_only_approved_lines_and_cannot_write(api: Api, world: World) -> None:
    service, product = (
        make_service(api, world.owner_a, "Perms"),
        make_product(api, world.owner_a, "Perms Cream"),
    )
    draft = create_line(api, world.owner_a, service, product_id=product["id"], quantity="1")
    live = approve(
        api,
        world.owner_a,
        create_line(
            api,
            world.owner_a,
            service,
            product_id=product["id"],
            quantity="2",
            effective_from="2020-01-01",
            effective_to="2020-12-31",
        ),
    ).json()
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1):
        ids = {
            m["id"]
            for m in api.get(person, "/service-mappings", service_id=service["id"]).json()["items"]
        }
        assert live["id"] in ids and draft["id"] not in ids, person.email
        assert (
            api.post(
                person, "/service-mappings", line(service, product_id=product["id"])
            ).status_code
            == 403
        )
        assert approve(api, person, draft).status_code == 403
        assert api.patch(
            person, f"/service-mappings/{draft['id']}", {"notes": "x"}
        ).status_code in (403, 404)
    for person in (world.customer_a, world.no_access, world.owner_b):
        assert api.get(person, "/service-mappings").status_code == 403, person.email
        assert api.get(person, f"/services/{service['id']}/effective-mapping").status_code == 403, (
            person.email
        )


def test_branch_scoped_mapping_manage_is_configuration_not_code(
    api: Api, world: World, admin: Connection
) -> None:
    helper = add_custom_role(
        admin,
        world,
        key="branch_mapping_admin",
        permissions=["mapping.read", "mapping.manage", "catalogue.read", "product.read"],
        branch=world.branch_a1,
        label="mapping_admin_a1",
    )
    service, product = (
        make_service(api, world.owner_a, "Branch Mapped"),
        make_product(api, world.owner_a, "Branch Mapped Cream"),
    )
    assert (
        api.post(
            helper,
            "/service-mappings",
            line(service, product_id=product["id"], branch_id=str(world.branch_a1)),
        ).status_code
        == 201
    )
    assert (
        api.post(
            helper,
            "/service-mappings",
            line(service, product_id=product["id"], branch_id=str(world.branch_a2)),
        ).status_code
        == 403
    )
    assert (
        api.post(helper, "/service-mappings", line(service, product_id=product["id"])).status_code
        == 403
    )  # org default
    other_branch_line = create_line(
        api,
        world.owner_a,
        service,
        product_id=product["id"],
        branch_id=str(world.branch_a2),
        quantity="3",
    )
    # another branch's draft line is invisible to this admin (RLS), so it is not even revealed to exist
    assert approve(api, helper, other_branch_line).status_code == 404


# --------------------------------------------------------------------------- effective mapping through the API
def test_effective_mapping_applies_branch_variant_and_exclusion_rules(
    api: Api, world: World
) -> None:
    service = make_service(api, world.owner_a, "Effective")
    short, long_ = service["variants"]
    shampoo, cream = (
        make_product(api, world.owner_a, "Eff Shampoo"),
        make_product(api, world.owner_a, "Eff Cream"),
    )
    colour = api.post(
        world.owner_a,
        "/product-groups",
        {"name": "Eff Colour Lines", "base_unit": "g", "status": "active"},
    ).json()

    def live(**fields: Any) -> dict[str, Any]:
        made = create_line(api, world.owner_a, service, effective_from="2020-01-01", **fields)
        assert approve(api, world.owner_a, made).status_code == 200
        return made

    live(product_id=shampoo["id"], quantity="20")  # shared by every variant and branch
    live(product_id=cream["id"], quantity="30")  # default amount
    live(product_id=cream["id"], variant_id=long_["id"], quantity="50")  # long hair uses more
    live(
        product_group_id=colour["id"],
        quantity_mode="range",
        quantity=None,
        quantity_min="15",
        quantity_max="20",
    )
    live(
        product_id=cream["id"],
        branch_id=str(world.branch_a2),
        quantity_mode="excluded",
        quantity=None,
    )  # A2 does not use it

    def resolved(branch: Any, variant: Any) -> dict[tuple[Any, Any], dict[str, Any]]:
        params = {"variant_id": variant["id"]}
        if branch:
            params["branch_id"] = str(branch)
        body = api.get(
            world.owner_a, f"/services/{service['id']}/effective-mapping", **params
        ).json()
        return {(c["product_id"], c["product_group_id"]): c for c in body["components"]}

    at_a1_short = resolved(world.branch_a1, short)
    assert at_a1_short[(shampoo["id"], None)]["quantity"] == "20.000"
    assert at_a1_short[(cream["id"], None)]["quantity"] == "30.000"
    assert (
        at_a1_short[(None, colour["id"])]["needs_entry"] is True
        and at_a1_short[(None, colour["id"])]["quantity"] is None
    )
    assert resolved(world.branch_a1, long_)[(cream["id"], None)]["quantity"] == "50.000"
    assert resolved(world.branch_a1, long_)[(cream["id"], None)]["variant_specific"] is True
    assert (cream["id"], None) not in resolved(world.branch_a2, short)  # excluded at A2
    assert (shampoo["id"], None) in resolved(world.branch_a2, short)
    assert (cream["id"], None) in resolved(None, short)  # organization view


def test_effective_mapping_respects_the_requested_date_and_ignores_unapproved_lines(
    api: Api, world: World
) -> None:
    service, product = (
        make_service(api, world.owner_a, "Dated"),
        make_product(api, world.owner_a, "Dated Cream"),
    )
    variant = service["variants"][0]
    past = approve(
        api,
        world.owner_a,
        create_line(
            api,
            world.owner_a,
            service,
            product_id=product["id"],
            effective_from="2026-01-01",
            effective_to="2026-03-31",
            quantity="10",
        ),
    ).json()
    approve(
        api,
        world.owner_a,
        create_line(
            api,
            world.owner_a,
            service,
            product_id=product["id"],
            effective_from="2026-04-01",
            quantity="12",
        ),
    )
    create_line(
        api, world.owner_a, service, product_id=make_product(api, world.owner_a, "Draft Only")["id"]
    )  # never approved

    def quantity_on(day: str) -> list[str]:
        body = api.get(
            world.owner_a,
            f"/services/{service['id']}/effective-mapping",
            variant_id=variant["id"],
            on=day,
        ).json()
        return [c["quantity"] for c in body["components"]]

    assert quantity_on("2026-02-15") == ["10.000"]
    assert quantity_on("2026-05-01") == ["12.000"]
    assert quantity_on("2025-12-31") == []
    assert past["effective_to"] == "2026-03-31"
    assert (
        api.get(
            world.owner_a,
            f"/services/{service['id']}/effective-mapping",
            variant_id=str(uuid.uuid4()),
        ).status_code
        == 422
    )
    assert api.get(world.owner_a, f"/services/{uuid.uuid4()}/effective-mapping").status_code == 404
    assert (date.today() - timedelta(days=0)).isoformat()  # sanity: today is a valid date

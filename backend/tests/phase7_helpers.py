"""Synthetic fixtures for the Phase 7 (inventory) tests. Every name, quantity and amount is a test input only."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, auth, make_product, make_service
from tests.helpers import KeyPair, Person, World, _grant, _person
from tests.phase4_helpers import P4, at, monday
from tests.phase6_helpers import configure_tax

DAY = monday()


@dataclass(frozen=True)
class P7:
    manager_a2: Person  # branch manager at A2 only
    colour: str  # consumable, base unit g
    colour_b: str  # consumable, base unit g
    cream_ml: str  # consumable, base unit ml
    kit: str  # consumable, base unit kit
    shampoo: str  # retail, base unit piece
    jar: str  # retail, base unit g with NO pack size (cannot be posted)
    supplier: str
    group: str  # product group of colour + colour_b (base unit g)
    svc_fixed: dict[str, Any]  # fixed 20 g of `colour`, all variants
    svc_length: dict[str, Any]  # Short 30 g / Long 60 g of `colour` (variant-specific lines)
    svc_range: dict[str, Any]  # range 15-25 g of `colour`
    svc_actual: dict[str, Any]  # DEPENDS: actual quantity of `colour_b`
    svc_group: dict[str, Any]  # actual quantity of any product in `group`
    svc_kit: dict[str, Any]  # 1 kit of `kit`
    svc_none: dict[str, Any]  # no mapping at all
    svc_draft: dict[str, Any]  # only a DRAFT (unapproved) mapping


def key() -> str:
    return uuid.uuid4().hex


def post_key(api: Api, who: Person, path: str, body: Any = None, idem: str | None = None) -> Any:
    return api.client.post(
        api.url(path), headers={**auth(api.keys, who), "Idempotency-Key": idem or key()}, json=body
    )


def entry(
    movement_type: str,
    product: str,
    quantity: str,
    unit: str = "g",
    *,
    reason: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "movement_type": movement_type,
        "lines": [{"product_id": product, "quantity": quantity, "unit": unit}],
    }
    if reason:
        body["reason"] = reason
    body.update(extra)
    return body


def stock(
    api: Api, who: Person, branch: uuid.UUID, body: dict[str, Any], idem: str | None = None
) -> Any:
    return post_key(api, who, f"/branches/{branch}/stock/entries", body, idem)


def level(api: Api, who: Person, branch: uuid.UUID, product: str) -> str:
    rows = api.get(who, "/inventory/products", branch_id=str(branch), limit=200).json()["items"]
    return str(next(r for r in rows if r["product_id"] == product)["quantity"])


def mapping(api: Api, who: Person, service: dict[str, Any], **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"service_id": service["id"], "quantity_mode": "fixed", "quantity": "20"}
    body.update(fields)
    made = api.post(who, "/service-mappings", body)
    assert made.status_code == 201, made.text
    approved = api.post(who, f"/service-mappings/{made.json()['id']}/approve")
    assert approved.status_code == 200, approved.text
    return dict(approved.json())


def _service(api: Api, who: Person, name: str) -> dict[str, Any]:
    return make_service(api, who, name)


@pytest.fixture
def api7(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


@pytest.fixture
def p7(api7: Api, world: World, p4: P4, admin: Connection) -> P7:
    owner = world.owner_a
    manager_a2 = _person(admin, "manager_a2")
    _grant(admin, manager_a2, world.org_a, "branch_manager", world.branch_a2)
    admin.commit()
    colour = make_product(api7, owner, "Test Colour Tube", "g")
    colour_b = make_product(api7, owner, "Test Colour Tube B", "g")
    cream = make_product(api7, owner, "Test Cream Bottle", "ml")
    kit = make_product(api7, owner, "Test Facial Kit", "kit")
    shampoo = make_product(api7, owner, "Test Retail Shampoo", "piece", kind="retail")
    jar = make_product(api7, owner, "Test Retail Jar", "g", kind="retail")
    supplier = api7.post(owner, "/suppliers", {"name": "Test Supplier One"})
    assert supplier.status_code == 201, supplier.text
    group = api7.post(
        owner,
        "/product-groups",
        {"name": "Test Colour Group", "base_unit": "g", "status": "active"},
    )
    assert group.status_code == 201, group.text
    members = api7.put(
        owner,
        f"/product-groups/{group.json()['id']}/members",
        {"product_ids": [colour["id"], colour_b["id"]]},
    )
    assert members.status_code == 200, members.text

    svc_fixed = _service(api7, owner, "Test Fixed Service")
    mapping(api7, owner, svc_fixed, product_id=colour["id"], quantity="20", unit="g")
    svc_length = _service(api7, owner, "Test Length Service")
    short, long_ = (v["id"] for v in svc_length["variants"])
    mapping(
        api7, owner, svc_length, product_id=colour["id"], quantity="30", unit="g", variant_id=short
    )
    mapping(
        api7, owner, svc_length, product_id=colour["id"], quantity="60", unit="g", variant_id=long_
    )
    svc_range = _service(api7, owner, "Test Range Service")
    mapping(
        api7,
        owner,
        svc_range,
        product_id=colour["id"],
        quantity_mode="range",
        quantity=None,
        quantity_min="15",
        quantity_max="25",
        unit="g",
    )
    svc_actual = _service(api7, owner, "Test Actual Service")
    mapping(
        api7, owner, svc_actual, product_id=colour_b["id"], quantity_mode="actual", quantity=None
    )
    svc_group = _service(api7, owner, "Test Group Service")
    mapping(
        api7,
        owner,
        svc_group,
        product_group_id=group.json()["id"],
        quantity_mode="actual",
        quantity=None,
    )
    svc_kit = _service(api7, owner, "Test Kit Service")
    mapping(api7, owner, svc_kit, product_id=kit["id"], quantity="1", unit="kit")
    svc_none = _service(api7, owner, "Test Unmapped Service")
    svc_draft = _service(api7, owner, "Test Draft Service")
    made = api7.post(
        owner,
        "/service-mappings",
        {
            "service_id": svc_draft["id"],
            "product_id": colour["id"],
            "quantity_mode": "fixed",
            "quantity": "99",
            "unit": "g",
        },
    )
    assert made.status_code == 201, made.text  # stays a draft on purpose
    return P7(
        manager_a2=manager_a2,
        colour=colour["id"],
        colour_b=colour_b["id"],
        cream_ml=cream["id"],
        kit=kit["id"],
        shampoo=shampoo["id"],
        jar=jar["id"],
        supplier=supplier.json()["id"],
        group=group.json()["id"],
        svc_fixed=svc_fixed,
        svc_length=svc_length,
        svc_range=svc_range,
        svc_actual=svc_actual,
        svc_group=svc_group,
        svc_kit=svc_kit,
        svc_none=svc_none,
        svc_draft=svc_draft,
    )


_HOURS = iter(range(9, 200))


def appointment_service(
    api: Api,
    world: World,
    p4: P4,
    admin: Connection,
    service: dict[str, Any],
    *,
    variant: str | None = None,
    status: str = "COMPLETED",
    hour: int | None = None,
    stylist: uuid.UUID | None = None,
) -> tuple[dict[str, Any], str]:
    """An appointment at branch A1 in the wanted status and the id of its (single) appointment service."""
    h = hour if hour is not None else 8 + next(_HOURS) % 12
    svc: dict[str, Any] = {"service_id": service["id"]}
    if variant:
        svc["variant_id"] = variant
    created = api.post(
        p4.reception,
        "/appointments",
        {
            "branch_id": str(world.branch_a1),
            "customer_id": str(p4.customer),
            "services": [svc],
            "starts_at": at(DAY, h % 24),
            "staff_id": str(stylist or p4.stylist1),
        },
    )
    assert created.status_code == 201, created.text
    appointment = dict(created.json())
    path = f"/appointments/{appointment['id']}"
    if appointment["status"] == "PENDING":
        assert (
            api.post(
                p4.reception,
                f"{path}/confirm",
                # Stage 4: confirming needs a known end; some of these services have no duration
                {"staff_id": str(stylist or p4.stylist1), "ends_at": at(DAY, min(h % 24 + 1, 23))},
            ).status_code
            == 200
        )
    if status in ("IN_PROGRESS", "COMPLETED"):
        assert (
            api.post(p4.reception, f"{path}/status", {"status": "IN_PROGRESS"}).status_code == 200
        )
    if status == "COMPLETED":
        assert api.post(p4.reception, f"{path}/status", {"status": "COMPLETED"}).status_code == 200
    row = admin.execute(
        text("SELECT id FROM salonos.appointment_services WHERE appointment_id = :a"),
        {"a": appointment["id"]},
    ).scalar_one()
    return appointment, str(row)


def confirm_usage(
    api: Api,
    who: Person,
    target: dict[str, str],
    entries: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> Any:
    return post_key(api, who, "/consumption", {**target, "entries": entries or [], **extra})


def inventory_world(api: Api, world: World, p4: P4) -> None:
    """Billing prerequisites for the retail tests (GST and membership decisions are test inputs)."""
    configure_tax(api, world)

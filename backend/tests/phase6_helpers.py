"""Synthetic fixtures for the Phase 6 (billing) tests. All amounts, rates and names are test inputs only."""

import uuid
from dataclasses import dataclass
from io import BytesIO
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, auth, make_service
from tests.helpers import KeyPair, Person, World
from tests.phase4_helpers import P4

TEST_RATE = "12.00"  # an arbitrary test rate; the product never assumes one


@dataclass(frozen=True)
class P6:
    short: str  # variant: regular 1500.00, member 1300.00
    long: str  # variant: regular 2500.00, member price "NA" (not available to members)
    onwards: str  # variant: "onwards" price starting at 500.00
    unpriced: str  # variant: no published price
    cheap: str  # variant: regular 100.00, member 80.00
    short_service: str  # the service that owns `short` and `long`


def key() -> str:
    return uuid.uuid4().hex


def pdf_text(content: bytes) -> str:
    """The text of a generated PDF, read back the way a viewer would (fonts are embedded as subsets)."""
    from pypdf import PdfReader

    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def configure_membership(
    api: Api,
    world: World,
    scope: str | None = "all_branches",
    fee_tax: str | None = "taxable",
) -> None:
    """Owner decisions the product does not assume (P6-14, P6-16). The values are test inputs."""
    body = {
        k: v
        for k, v in {"membership_branch_scope": scope, "membership_fee_tax": fee_tax}.items()
        if v
    }
    response = api.put(world.owner_a, "/billing/settings", body)
    assert response.status_code == 200, response.text


def configure_tax(
    api: Api,
    world: World,
    branch: uuid.UUID | None = None,
    rate: str = TEST_RATE,
    membership: bool = True,
) -> None:
    if membership:
        configure_membership(api, world)
    response = api.put(
        world.owner_a,
        f"/branches/{branch or world.branch_a1}/billing/tax-settings",
        {
            "legal_name": "Test Salon Private Limited",
            "address": "1 Test Road",
            "gst_registration_number": "29ABCDE1234F1Z5",
            "tax_rate_percent": rate,
        },
    )
    assert response.status_code == 200, response.text


def _variant_ids(created: dict[str, Any]) -> list[str]:
    return [str(v["id"]) for v in created["variants"]]


@pytest.fixture
def api6(client: TestClient, keys: KeyPair, world: World, p4: P4) -> Api:
    return Api(client, keys, world.org_a)


@pytest.fixture
def p6(api6: Api, world: World, p4: P4, admin: Connection) -> P6:
    owner = world.owner_a
    colour = make_service(api6, owner, "Test Colour")
    short, long_ = _variant_ids(colour)
    onwards = make_service(
        api6,
        owner,
        "Onwards Service",
        variants=[{"regular_price": "500.00", "is_starting_price": True, "member_price": "450.00"}],
    )
    unpriced = make_service(api6, owner, "Unpriced Service", variants=[{"regular_price": "1.00"}])
    # The catalogue refuses an active service without a price, but imported or later-edited data can lack one.
    admin.execute(
        text(
            "UPDATE salonos.service_variants SET regular_price = NULL, member_price = NULL WHERE id = :v"
        ),
        {"v": unpriced["variants"][0]["id"]},
    )
    admin.commit()
    cheap = make_service(
        api6,
        owner,
        "Cheap Service",
        variants=[{"regular_price": "100.00", "member_price": "80.00"}],
    )
    return P6(
        short=short,
        long=long_,
        onwards=_variant_ids(onwards)[0],
        unpriced=_variant_ids(unpriced)[0],
        cheap=_variant_ids(cheap)[0],
        short_service=str(colour["id"]),
    )


def line(variant: str, **extra: Any) -> dict[str, Any]:
    return {"variant_id": variant, **extra}


def inv_body(
    customer: Any,
    lines: list[dict[str, Any]],
    payments: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "customer_id": str(customer),
        "lines": lines,
        "payments": payments or [],
    }
    body.update(extra)
    return body


def pay(method: str, amount: str, reference: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"method": method, "amount": amount}
    if reference:
        out["reference"] = reference
    return out


def issue(
    api: Api,
    who: Person,
    branch: uuid.UUID,
    body: dict[str, Any],
    idem: str | None = None,
    *,
    expect: int | None = 201,
) -> Any:
    response = api.client.post(
        api.url(f"/branches/{branch}/invoices"),
        headers={**_auth(api, who), "Idempotency-Key": idem or key()},
        json=body,
    )
    if expect is not None:
        assert response.status_code == expect, response.text
    return response


def _auth(api: Api, who: Person) -> dict[str, str]:
    return auth(api.keys, who)


def post_with_key(api: Api, who: Person, path: str, body: Any, idem: str | None = None) -> Any:
    return api.client.post(
        api.url(path), headers={**_auth(api, who), "Idempotency-Key": idem or key()}, json=body
    )

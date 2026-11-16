"""Helpers shared by the Phase 3 API tests."""

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.helpers import KeyPair, Person, World, _grant, _person, make_token


def auth(keys: KeyPair, person: Person) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(keys, person.auth_user_id, email=person.email)}"}


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


class Api:
    """Thin wrapper: every call is made as one person against one organization."""

    def __init__(self, client: TestClient, keys: KeyPair, org: uuid.UUID) -> None:
        self.client, self.keys, self.org = client, keys, org

    def url(self, path: str) -> str:
        return f"/api/v1/organizations/{self.org}{path}"

    def get(self, who: Person, path: str, **params: Any) -> Any:
        return self.client.get(self.url(path), headers=auth(self.keys, who), params=params)

    def post(self, who: Person, path: str, body: Any = None) -> Any:
        return self.client.post(self.url(path), headers=auth(self.keys, who), json=body)

    def patch(self, who: Person, path: str, body: Any) -> Any:
        return self.client.patch(self.url(path), headers=auth(self.keys, who), json=body)

    def put(self, who: Person, path: str, body: Any) -> Any:
        return self.client.put(self.url(path), headers=auth(self.keys, who), json=body)


def add_custom_role(
    admin: Connection,
    world: World,
    *,
    key: str,
    permissions: list[str],
    branch: uuid.UUID,
    label: str,
) -> Person:
    """Create a role as pure data and grant it to a new person for one branch (no code change)."""
    admin.execute(
        text(
            "INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) "
            "VALUES (:k, :k, false, true) ON CONFLICT (key) DO NOTHING"
        ),
        {"k": key},
    )
    for permission in permissions:
        admin.execute(
            text(
                "INSERT INTO salonos.role_permissions (role_id, permission_id) "
                "SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p WHERE r.key = :k AND p.key = :p "
                "ON CONFLICT DO NOTHING"
            ),
            {"k": key, "p": permission},
        )
    person = _person(admin, label)
    _grant(admin, person, world.org_a, key, branch)
    admin.commit()
    return person


def make_category(api: Api, who: Person, name: str = "Hair Colour") -> dict[str, Any]:
    response = api.post(who, "/service-categories", {"name": name})
    assert response.status_code == 201, response.text
    return dict(response.json())


def make_service(
    api: Api, who: Person, name: str = "Test Colour", **overrides: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": name,
        "status": "active",
        "variants": [
            {
                "label": "Short",
                "variant_type": "hair_length",
                "sort_order": 1,
                "regular_price": "1500.00",
                "member_price": "1300.00",
            },
            {
                "label": "Long",
                "variant_type": "hair_length",
                "sort_order": 2,
                "regular_price": "2500.00",
                "member_available": False,
            },
        ],
    }
    body.update(overrides)
    response = api.post(who, "/services", body)
    assert response.status_code == 201, response.text
    return dict(response.json())


def make_product(
    api: Api, who: Person, name: str = "Test Cream", unit: str = "g", **extra: Any
) -> dict[str, Any]:
    response = api.post(
        who, "/products", {"name": name, "base_unit": unit, "status": "active", **extra}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())

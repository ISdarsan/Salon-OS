"""GET /portal-admin/settings must be an internal, permission-checked read (Role rework stage S-1, finding F-05).

It used to require only organization membership, so a customer or any other member could read the owner's
self-registration switch and slot length. It now needs the portal-administration right: `organization.manage` or
`customer.link` (the right the staff-side portal page itself requires). The customer-facing booking information a
customer legitimately needs is served by the /portal/* routes and must keep working.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api_helpers import Api
from tests.helpers import KeyPair, World
from tests.phase4_helpers import P4
from tests.phase5_helpers import P5, enable_portal

SETTINGS = "/portal-admin/settings"


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5) -> Api:
    return Api(client, keys, world.org_a)


def test_only_portal_administrators_can_read_the_settings(
    api: Api, world: World, p4: P4, p5: P5
) -> None:
    enable_portal(api, world, slot=20)
    allowed = {
        "owner": world.owner_a,
        "manager": world.manager_a1,
        "receptionist": p4.reception,
    }
    refused: dict[str, Any] = {
        "staff": world.staff_a1,
        "accountant": world.accountant_a_all,
        "customer": world.customer_a,
        "no membership": world.no_access,
        "another organization's owner": world.owner_b,
    }
    for label, person in allowed.items():
        response = api.get(person, SETTINGS)
        assert response.status_code == 200, (label, response.text)
        assert response.json()["slot_minutes"] == 20
    for label, person in refused.items():
        response = api.get(person, SETTINGS)
        assert response.status_code == 403, (label, response.status_code)
        assert "slot_minutes" not in response.text and "self_registration" not in response.text


def test_unauthenticated_requests_are_refused(client: TestClient, world: World) -> None:
    response = client.get(f"/api/v1/organizations/{world.org_a}{SETTINGS}")
    assert response.status_code == 401


def test_a_customer_still_gets_the_public_booking_information_they_need(
    api: Api, world: World, p4: P4, p5: P5
) -> None:
    enable_portal(api, world, slot=20)
    for path in ("/portal/me", "/portal/branches", "/portal/catalogue"):
        response = api.get(world.customer_a, path)
        assert response.status_code == 200, (path, response.status_code, response.text)


def test_the_settings_write_is_unchanged_owner_only(api: Api, world: World, p4: P4) -> None:
    body = {"self_registration_enabled": True, "slot_minutes": 15}
    assert api.put(world.owner_a, SETTINGS, body).status_code == 200
    for person in (
        world.manager_a1,
        p4.reception,
        world.staff_a1,
        world.customer_a,
        world.accountant_a_all,
    ):
        assert api.put(person, SETTINGS, body).status_code == 403

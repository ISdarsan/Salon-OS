"""Synthetic fixtures for the Phase 5 (customer portal) tests."""

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, auth
from tests.helpers import KeyPair, Person, World, _person
from tests.phase4_helpers import P4, at, monday

DAY = monday()


@dataclass(frozen=True)
class P5:
    slug: str
    newcomer: Person  # signed in, has a profile, NO membership yet
    second: Person  # another account used for duplicate/ambiguity tests


@pytest.fixture
def p5(admin: Connection, world: World, p4: P4, ready_a1: None) -> P5:
    slug = str(
        admin.execute(
            text("SELECT slug FROM salonos.organizations WHERE id = :o"), {"o": world.org_a}
        ).scalar_one()
    )
    newcomer = _person(admin, "newcomer")
    second = _person(admin, "second_account")
    admin.commit()
    return P5(slug=slug, newcomer=newcomer, second=second)


def enable_portal(
    api: Api, world: World, *, registration: bool = True, slot: int | None = None
) -> None:
    response = api.put(
        world.owner_a,
        "/portal-admin/settings",
        {"self_registration_enabled": registration, "slot_minutes": slot},
    )
    assert response.status_code == 200, response.text


def enroll(client: TestClient, keys: KeyPair, who: Person, slug: str) -> Any:
    return client.post(
        "/api/v1/portal/enroll", headers=auth(keys, who), json={"organization_slug": slug}
    )


def set_email(admin: Connection, customer: uuid.UUID, email: str | None) -> None:
    admin.execute(
        text("UPDATE salonos.customers SET email = :e WHERE id = :c"), {"e": email, "c": customer}
    )
    admin.commit()


def monday_hours(api: Api, world: World, staff: uuid.UUID) -> None:
    response = api.put(
        world.manager_a1,
        f"/staff/{staff}/schedule",
        {
            "branch_id": str(world.branch_a1),
            "effective_from": "2031-01-01",
            "days": [
                {
                    "weekday": 1,
                    "start_time": "10:00:00",
                    "end_time": "18:00:00",
                    "breaks": [{"start_time": "13:00:00", "end_time": "14:00:00"}],
                }
            ],
        },
    )
    assert response.status_code == 200, response.text


def booking_body(
    world: World, p4: P4, hour: int = 11, minute: int = 0, **extra: Any
) -> dict[str, Any]:
    return {
        "branch_id": str(world.branch_a1),
        "services": [{"service_id": str(p4.svc_known)}],
        "starts_at": at(DAY, hour, minute),
        **extra,
    }


__all__ = ["P5", "p5", "DAY", "at"]

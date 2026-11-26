"""Workflow J: a user of salon B tries to reach salon A's data through the API, an agent run and the database.

The API leg is generated from the route registry, so a newly added route is covered automatically: every GET route of
the organization that takes no other path parameter is called as B's owner against A's organization id and must not
succeed. The database leg counts rows of A in every tenant table under B's own database identity."""

from __future__ import annotations

import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from app.db.session import Database
from tests import authz_registry as ar
from tests.agent_helpers import AG, as_person
from tests.api_helpers import Api, auth
from tests.helpers import KeyPair, World

ORG_ROUTE = "/organizations/{organization_id}"
OWN = re.compile(r"^/organizations/\{organization_id\}(/[a-z0-9-]+)+$")


def _list_paths() -> list[str]:
    """Parameter-free GET routes below the organization (lists, summaries, settings...)."""
    registry = ar.load_registry()
    return sorted(
        {
            info["path"].removeprefix(ORG_ROUTE)
            for key, info in registry.items()
            if info["method"] == "GET" and OWN.match(info["path"])
        }
    )


def test_the_route_sweep_is_not_empty() -> None:
    assert (
        len(_list_paths()) >= 40
    )  # guards against a registry or pattern change silently emptying the sweep


def test_api_every_organization_list_route_refuses_the_other_salons_owner(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    refused: list[str] = []
    leaked: list[str] = []
    for path in _list_paths():
        response = client.get(
            f"/api/v1/organizations/{world.org_a}{path}", headers=auth(keys, world.owner_b)
        )
        if response.status_code in (401, 403, 404):
            refused.append(path)
        else:
            leaked.append(f"{path} -> {response.status_code}")
    assert not leaked, "reachable by another organization's owner:\n" + "\n".join(leaked)
    assert refused


def test_api_the_other_salons_owner_sees_none_of_this_salons_ids_in_their_own_lists(
    client: TestClient, keys: KeyPair, world: World, admin: Connection
) -> None:
    """Seeded rows of A exist; B's own lists must not contain A's organization, branches or profiles."""
    forbidden = {
        str(world.org_a),
        str(world.branch_a1),
        str(world.branch_a2),
        str(world.owner_a.profile_id),
    }
    found: list[str] = []
    for path in _list_paths():
        response = client.get(
            f"/api/v1/organizations/{world.org_b}{path}", headers=auth(keys, world.owner_b)
        )
        if response.status_code == 200 and any(f in response.text for f in forbidden):
            found.append(path)
    assert not found, "salon A identifiers appeared in salon B responses: " + ", ".join(found)


def test_agent_a_run_cannot_be_started_at_another_salons_branch(ag: AG) -> None:
    other = Api(ag.api.client, ag.keys, ag.world.org_a)
    for who in (ag.world.owner_b, ag.world.no_access):
        response = other.client.post(
            other.url(f"/branches/{ag.world.branch_a1}/agent-runs"),
            headers={**auth(ag.keys, who), "Idempotency-Key": uuid.uuid4().hex},
            json={"agent_key": "echo", "input": {}},
        )
        assert response.status_code in (403, 404), (who, response.text)
    runs = ag.admin.execute(
        text(
            "SELECT count(*) FROM salonos.agent_runs WHERE organization_id = :o AND requested_by = :p"
        ),
        {"o": ag.world.org_a, "p": ag.world.owner_b.profile_id},
    ).scalar_one()
    assert runs == 0


def test_agent_a_run_of_this_salon_is_invisible_to_the_other(ag: AG) -> None:
    run = ag.start(ag.world.manager_a1, "echo")
    other = Api(ag.api.client, ag.keys, ag.world.org_b)
    assert other.get(ag.world.owner_b, f"/agent-runs/{run['id']}").status_code in (403, 404)
    seen: dict[str, Any] = other.get(ag.world.owner_b, "/agent-runs").json()
    assert run["id"] not in str(seen)


def test_database_the_other_salons_identity_reads_no_row_of_this_salon_in_any_tenant_table(
    database: Database, world: World, admin: Connection, ag_seed: None
) -> None:
    tables = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT table_name FROM information_schema.columns "
                "WHERE table_schema = 'salonos' AND column_name = 'organization_id' "
                "AND table_name NOT IN (SELECT table_name FROM information_schema.views WHERE table_schema = 'salonos') "
                "ORDER BY table_name"
            )
        )
    ]
    assert len(tables) >= 60
    leaks: list[str] = []
    denied = 0
    with as_person(database, world.owner_b) as (session, _ctx):
        for table in tables:
            try:
                with session.begin_nested():  # a refused read must not abort the whole sweep
                    n = session.execute(
                        text(f"SELECT count(*) FROM salonos.{table} WHERE organization_id = :o"),  # noqa: S608
                        {"o": world.org_a},
                    ).scalar_one()
            except ProgrammingError:
                denied += 1  # the application role has no privilege on this table at all: stronger than RLS
                continue
            if n:
                leaks.append(f"{table}: {n}")
    assert (
        denied < len(tables) // 2
    )  # most tables are readable and filtered by policy, not blocked wholesale
    assert not leaks, "rows of salon A readable as salon B: " + ", ".join(leaks)


def test_database_the_other_salons_identity_cannot_write_into_this_salon(
    database: Database, world: World
) -> None:
    from sqlalchemy.exc import DBAPIError

    with as_person(database, world.owner_b) as (session, _ctx), pytest.raises(DBAPIError):
        session.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'intruder', 'X-1')"
            ),
            {"o": world.org_a},
        )


@pytest.fixture
def ag_seed(ag: AG) -> None:
    """Gives salon A some agent rows so the database sweep has real data to (fail to) read."""
    ag.start(ag.world.manager_a1, "echo")

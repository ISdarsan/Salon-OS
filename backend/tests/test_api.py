"""End-to-end API tests through FastAPI: real JWT verification, real RLS-enforced database."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.helpers import KeyPair, Person, World, make_token


def auth(keys: KeyPair, person: Person, **kwargs: Any) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {make_token(keys, person.auth_user_id, email=person.email, **kwargs)}"
    }


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


# --------------------------------------------------------------------------- authentication


def test_protected_endpoints_reject_missing_credentials(client: TestClient, world: World) -> None:
    for path in (
        "/api/v1/me",
        "/api/v1/context",
        f"/api/v1/organizations/{world.org_a}/branches",
        f"/api/v1/organizations/{world.org_a}/audit-logs",
    ):
        response = client.get(path)
        assert response.status_code == 401, path
        assert error_code(response) == "not_authenticated"
        assert response.headers["www-authenticate"] == "Bearer"
    assert client.post(f"/api/v1/organizations/{world.org_a}/branches", json={}).status_code == 401


def test_invalid_expired_and_forged_tokens_are_rejected(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    assert (
        error_code(client.get("/api/v1/me", headers={"Authorization": "Bearer nonsense"}))
        == "invalid_token"
    )
    expired = auth(keys, world.owner_a, expires_in=-120)
    response = client.get("/api/v1/me", headers=expired)
    assert response.status_code == 401 and error_code(response) == "token_expired"
    forged = client.get("/api/v1/me", headers={"Authorization": "Basic abc"})
    assert forged.status_code == 401


def test_client_supplied_identity_hints_are_not_trusted(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    """Sending someone else's ids/roles in headers or query changes nothing."""
    response = client.get(
        "/api/v1/me",
        headers={
            **auth(keys, world.staff_a1),
            "X-User-Id": str(world.owner_a.auth_user_id),
            "X-Role": "owner",
        },
        params={"user_id": str(world.owner_a.profile_id), "role": "owner"},
    )
    assert response.status_code == 200
    assert response.json()["profile"]["id"] == str(world.staff_a1.profile_id)
    assert [m["role_key"] for m in response.json()["memberships"]] == ["staff"]


# --------------------------------------------------------------------------- profile sync & /me


def test_first_login_creates_a_profile_once_and_audits_it(
    client: TestClient, keys: KeyPair, admin: Connection
) -> None:
    newcomer = Person(
        profile_id=uuid.uuid4(), auth_user_id=uuid.uuid4(), email="newcomer@example.test"
    )
    headers = auth(keys, newcomer, extra={"user_metadata": {"full_name": "New Comer"}})

    first = client.get("/api/v1/me", headers=headers)
    second = client.get("/api/v1/me", headers=headers)

    assert first.status_code == 200
    body = first.json()
    assert body["profile"]["email"] == "newcomer@example.test"
    assert body["profile"]["full_name"] == "New Comer"
    assert body["organizations"] == [] and body["memberships"] == []
    assert second.json()["profile"]["id"] == body["profile"]["id"]
    count = admin.execute(
        text("SELECT count(*) FROM salonos.user_profiles WHERE auth_user_id = :a"),
        {"a": newcomer.auth_user_id},
    ).scalar_one()
    assert count == 1
    events = admin.execute(
        text("SELECT action FROM salonos.audit_logs WHERE resource_id = :r"),
        {"r": body["profile"]["id"]},
    ).all()
    assert [e[0] for e in events] == ["user.profile_created"]


def test_email_changes_are_synchronized(
    client: TestClient, keys: KeyPair, world: World, admin: Connection
) -> None:
    token = make_token(keys, world.staff_a1.auth_user_id, email="renamed@example.test")
    response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.json()["profile"]["email"] == "renamed@example.test"


def test_me_returns_only_the_callers_organizations_and_permissions(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    owner = client.get("/api/v1/me", headers=auth(keys, world.owner_a)).json()
    assert [o["id"] for o in owner["organizations"]] == [str(world.org_a)]
    assert owner["memberships"][0]["role_key"] == "owner"
    assert "branch.manage" in owner["memberships"][0]["permissions"]

    manager = client.get("/api/v1/me", headers=auth(keys, world.manager_a1)).json()
    assert manager["memberships"][0]["branch_id"] == str(world.branch_a1)
    assert "branch.manage" not in manager["memberships"][0]["permissions"]


def test_suspended_account_is_forbidden(
    client: TestClient, keys: KeyPair, world: World, admin: Connection
) -> None:
    admin.execute(
        text("UPDATE salonos.user_profiles SET status = 'suspended' WHERE id = :p"),
        {"p": world.staff_a1.profile_id},
    )
    admin.commit()
    response = client.get("/api/v1/me", headers=auth(keys, world.staff_a1))
    assert response.status_code == 403 and error_code(response) == "forbidden"


# --------------------------------------------------------------------------- authorization


def branches(
    client: TestClient, keys: KeyPair, person: Person, org: uuid.UUID, **params: Any
) -> Any:
    return client.get(
        f"/api/v1/organizations/{org}/branches", headers=auth(keys, person), params=params
    )


def test_branch_list_is_scoped_by_role_and_branch(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    def names(person: Person) -> set[str]:
        response = branches(client, keys, person, world.org_a)
        assert response.status_code == 200, response.text
        return {item["branch_code"] for item in response.json()["items"]}

    assert names(world.owner_a) == {"A1", "A2"}
    assert names(world.accountant_a_all) == {"A1", "A2"}
    assert names(world.manager_a1) == {"A1"}
    assert names(world.staff_a1) == {"A1"}
    assert names(world.accountant_a_a2) == {"A2"}


def test_other_organizations_and_non_members_are_forbidden(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    assert branches(client, keys, world.owner_b, world.org_a).status_code == 403
    assert branches(client, keys, world.no_access, world.org_a).status_code == 403
    assert branches(client, keys, world.owner_a, world.org_b).status_code == 403
    unknown = branches(client, keys, world.owner_a, uuid.uuid4())
    assert unknown.status_code == 403  # indistinguishable from "exists but not yours"


def test_pagination_and_validation(client: TestClient, keys: KeyPair, world: World) -> None:
    page = branches(client, keys, world.owner_a, world.org_a, limit=1, offset=0).json()
    assert (
        page["total"] == 2
        and page["limit"] == 1
        and page["offset"] == 0
        and len(page["items"]) == 1
    )
    second = branches(client, keys, world.owner_a, world.org_a, limit=1, offset=1).json()
    assert second["items"][0]["id"] != page["items"][0]["id"]
    assert branches(client, keys, world.owner_a, world.org_a, offset=5).json()["items"] == []
    bad = branches(client, keys, world.owner_a, world.org_a, limit=0)
    assert bad.status_code == 422 and error_code(bad) == "validation_error"
    assert branches(client, keys, world.owner_a, world.org_a, limit=10_000).status_code == 422


def test_creating_branches_requires_org_wide_branch_manage(
    client: TestClient, keys: KeyPair, world: World, admin: Connection
) -> None:
    url = f"/api/v1/organizations/{world.org_a}/branches"
    body = {"name": "Brand New Branch", "branch_code": "NEW-1", "city": "Sampletown"}

    for person in (
        world.manager_a1,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
        world.no_access,
    ):
        assert client.post(url, json=body, headers=auth(keys, person)).status_code == 403, (
            person.email
        )
    assert client.post(url, json=body, headers=auth(keys, world.owner_b)).status_code == 403

    created = client.post(url, json=body, headers=auth(keys, world.owner_a))
    assert created.status_code == 201, created.text
    assert created.json()["branch_code"] == "NEW-1"
    assert created.json()["organization_id"] == str(world.org_a)

    audit = admin.execute(
        text(
            "SELECT action, actor_user_id, branch_id FROM salonos.audit_logs WHERE resource_id = :r"
        ),
        {"r": created.json()["id"]},
    ).one()
    assert audit == ("branch.created", world.owner_a.profile_id, uuid.UUID(created.json()["id"]))


def test_duplicate_branch_code_conflicts_without_breaking_the_request(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    url = f"/api/v1/organizations/{world.org_a}/branches"
    response = client.post(
        url, json={"name": "Dup", "branch_code": "A1"}, headers=auth(keys, world.owner_a)
    )
    assert response.status_code == 409 and error_code(response) == "conflict"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": "  ", "branch_code": "X1"},
        {"name": "Ok", "branch_code": "bad code!"},
        {"name": "Ok", "branch_code": "x" * 41},
        {
            "name": "Ok",
            "branch_code": "X1",
            "organization_id": str(uuid.uuid4()),
        },  # extra field ignored, not honoured
    ],
)
def test_branch_input_validation(
    client: TestClient, keys: KeyPair, world: World, body: dict[str, Any]
) -> None:
    response = client.post(
        f"/api/v1/organizations/{world.org_a}/branches",
        json=body,
        headers=auth(keys, world.owner_a),
    )
    if "organization_id" in body:
        # The extra field must never change which organization the branch is created in.
        assert response.status_code == 201
        assert response.json()["organization_id"] == str(world.org_a)
    else:
        assert response.status_code == 422 and error_code(response) == "validation_error"


# --------------------------------------------------------------------------- branch context


def context(client: TestClient, keys: KeyPair, person: Person, **headers: str) -> Any:
    return client.get("/api/v1/context", headers={**auth(keys, person), **headers})


def test_unauthorized_user_cannot_switch_to_another_branch(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    ok = context(client, keys, world.manager_a1, **{"X-Branch-Id": str(world.branch_a1)})
    assert ok.status_code == 200
    assert ok.json() == {"organization_id": str(world.org_a), "branch_id": str(world.branch_a1)}

    for target in (world.branch_a2, world.branch_b1, uuid.uuid4()):
        denied = context(client, keys, world.manager_a1, **{"X-Branch-Id": str(target)})
        assert denied.status_code == 403, target
        assert error_code(denied) == "forbidden"


def test_organization_header_must_be_one_the_user_belongs_to(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    assert (
        context(client, keys, world.owner_a, **{"X-Organization-Id": str(world.org_a)}).status_code
        == 200
    )
    assert (
        context(client, keys, world.owner_a, **{"X-Organization-Id": str(world.org_b)}).status_code
        == 403
    )
    # A branch that belongs to a different organization than the one claimed is refused.
    mismatch = context(
        client,
        keys,
        world.owner_a,
        **{"X-Organization-Id": str(world.org_a), "X-Branch-Id": str(world.branch_b1)},
    )
    assert mismatch.status_code == 403


def test_owner_may_use_any_branch_and_no_headers_means_no_scope(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    assert (
        context(client, keys, world.owner_a, **{"X-Branch-Id": str(world.branch_a2)}).status_code
        == 200
    )
    assert context(client, keys, world.owner_a).json() == {
        "organization_id": None,
        "branch_id": None,
    }
    assert context(client, keys, world.owner_a, **{"X-Branch-Id": "not-a-uuid"}).status_code == 422


# --------------------------------------------------------------------------- audit endpoint


def test_audit_log_endpoint_respects_permission_and_branch_scope(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    owner_headers = auth(keys, world.owner_a)
    created = client.post(
        f"/api/v1/organizations/{world.org_a}/branches",
        json={"name": "Audited", "branch_code": "AUD-1"},
        headers=owner_headers,
    ).json()

    url = f"/api/v1/organizations/{world.org_a}/audit-logs"
    owner_view = client.get(url, headers=owner_headers)
    assert owner_view.status_code == 200
    assert any(item["resource_id"] == created["id"] for item in owner_view.json()["items"])

    # Staff have no audit.read at all; manager_a1 may read but only their branch's events.
    assert client.get(url, headers=auth(keys, world.staff_a1)).status_code == 403
    manager_view = client.get(url, headers=auth(keys, world.manager_a1))
    assert manager_view.status_code == 200
    assert all(item["branch_id"] == str(world.branch_a1) for item in manager_view.json()["items"])
    assert not any(item["resource_id"] == created["id"] for item in manager_view.json()["items"])
    assert client.get(url, headers=auth(keys, world.owner_b)).status_code == 403


def test_audit_events_never_contain_tokens(
    client: TestClient, keys: KeyPair, world: World, admin: Connection
) -> None:
    token_header = auth(keys, world.owner_a)
    client.post(
        f"/api/v1/organizations/{world.org_a}/branches",
        json={"name": "Token Check", "branch_code": "TOK-1"},
        headers=token_header,
    )
    raw = token_header["Authorization"].split(" ", 1)[1]
    leaked = admin.execute(
        text("SELECT count(*) FROM salonos.audit_logs WHERE metadata::text LIKE :p"),
        {"p": f"%{raw[:20]}%"},
    ).scalar_one()
    assert leaked == 0


# --------------------------------------------------------------------------- hygiene


def test_errors_never_expose_internals(client: TestClient, keys: KeyPair, world: World) -> None:
    response = client.get(
        f"/api/v1/organizations/{world.org_a}/branches", headers=auth(keys, world.no_access)
    )
    text_ = response.text.lower()
    for fragment in ("traceback", "sqlalchemy", "psycopg", "postgres", "salonos_app", "select "):
        assert fragment not in text_


def test_alternating_users_never_see_each_others_data(
    client: TestClient, keys: KeyPair, world: World
) -> None:
    """Interleaved requests (shared pool) must each see only their own tenant."""
    for _ in range(6):
        a = branches(client, keys, world.owner_a, world.org_a).json()["items"]
        b = branches(client, keys, world.owner_b, world.org_b).json()["items"]
        assert {i["organization_id"] for i in a} == {str(world.org_a)}
        assert {i["organization_id"] for i in b} == {str(world.org_b)}

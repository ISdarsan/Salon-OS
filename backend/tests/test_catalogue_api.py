"""Service catalogue API: categories, services with priced variants, visibility, retired branch overrides."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, add_custom_role, auth, error_code, make_category, make_service
from tests.helpers import KeyPair, World


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


# --------------------------------------------------------------------------- categories
def test_categories_are_created_by_owners_and_readable_by_everyone_with_catalogue_read(
    api: Api, world: World
) -> None:
    created = make_category(api, world.owner_a, "Facials")
    for person in (
        world.owner_a,
        world.manager_a1,
        world.accountant_a_a2,
        world.staff_a1,
        world.customer_a,
    ):
        response = api.get(person, "/service-categories")
        assert response.status_code == 200, person.email
        assert created["id"] in [c["id"] for c in response.json()]


def test_only_catalogue_managers_may_change_categories(api: Api, world: World) -> None:
    for person in (
        world.manager_a1,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
        world.no_access,
        world.owner_b,
    ):
        assert api.post(person, "/service-categories", {"name": "Nope"}).status_code == 403, (
            person.email
        )


def test_duplicate_category_names_conflict_case_insensitively(api: Api, world: World) -> None:
    make_category(api, world.owner_a, "Nails")
    response = api.post(world.owner_a, "/service-categories", {"name": "  nails "})
    assert response.status_code == 409 and error_code(response) == "conflict"


def test_category_update_and_archive_free_the_name(api: Api, world: World) -> None:
    category = make_category(api, world.owner_a, "Spa")
    assert (
        api.patch(
            world.owner_a, f"/service-categories/{category['id']}", {"status": "archived"}
        ).status_code
        == 200
    )
    assert api.post(world.owner_a, "/service-categories", {"name": "Spa"}).status_code == 201


# --------------------------------------------------------------------------- services
def test_create_service_with_length_tiers_member_na_and_missing_duration_flags(
    api: Api, world: World
) -> None:
    category = make_category(api, world.owner_a)
    service = make_service(
        api, world.owner_a, "Global Colour", category_id=category["id"], audience="women"
    )
    assert service["status"] == "active" and service["audience"] == "women"
    assert [v["label"] for v in service["variants"]] == ["Short", "Long"]
    short, long_ = service["variants"]
    assert short["regular_price"] == "1500.00" and short["member_price"] == "1300.00"
    assert long_["member_available"] is False and long_["member_price"] is None  # "NA" for members
    assert all(v["status"] == "active" for v in service["variants"])
    assert (
        service["missing_duration"] is True
    )  # never defaulted: the owner has not provided durations
    assert service["missing_price"] is False


def test_unknown_fields_cannot_smuggle_tenant_keys(api: Api, world: World) -> None:
    response = api.post(
        world.owner_a, "/services", {"name": "X", "organization_id": str(world.org_b)}
    )
    assert response.status_code == 422 and error_code(response) == "validation_error"
    response = api.post(
        world.owner_a,
        "/services",
        {"name": "X", "variants": [{"regular_price": "1", "id": str(uuid.uuid4())}]},
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {
            "name": "A",
            "variants": [
                {"label": "S", "regular_price": "1"},
                {"label": "s", "regular_price": "2"},
            ],
        },  # duplicate labels
        {
            "name": "A",
            "variants": [{"regular_price": "1"}, {"label": "L", "regular_price": "2"}],
        },  # one unlabeled among several
        {"name": "A", "variants": [{"regular_price": "-5"}]},  # negative price
        {"name": "A", "variants": [{"regular_price": "10.555"}]},  # sub-paisa precision
        {
            "name": "A",
            "variants": [{"regular_price": "10", "member_available": False, "member_price": "5"}],
        },
        {"name": "A", "duration_minutes": 0},
        {"name": "A", "duration_minutes": 5000},
        {"name": "A", "audience": "kids"},
        {"name": "A", "variants": []},
        {"name": "   "},
    ],
)
def test_service_validation(api: Api, world: World, body: dict[str, Any]) -> None:
    response = api.post(world.owner_a, "/services", body)
    assert response.status_code == 422 and error_code(response) == "validation_error", body


def test_a_service_cannot_be_active_while_a_variant_has_no_price_and_nothing_is_saved(
    api: Api, world: World
) -> None:
    response = api.post(
        world.owner_a,
        "/services",
        {
            "name": "Unpriced",
            "status": "active",
            "variants": [{"label": "A"}, {"label": "B", "regular_price": "100"}],
        },
    )
    assert response.status_code == 422 and error_code(response) == "invalid_request"
    listing = api.get(world.owner_a, "/services", q="Unpriced")
    assert listing.json()["total"] == 0  # the failed request was rolled back completely


def test_draft_with_missing_price_is_flagged_then_activated_after_the_price_is_entered(
    api: Api, world: World
) -> None:
    created = api.post(
        world.owner_a, "/services", {"name": "Intense Alchemy", "audience": "men", "variants": [{}]}
    ).json()
    assert created["status"] == "draft" and created["missing_price"] is True
    assert (
        api.patch(world.owner_a, f"/services/{created['id']}", {"status": "active"}).status_code
        == 422
    )
    variant = created["variants"][0]
    assert (
        api.patch(
            world.owner_a,
            f"/services/{created['id']}/variants/{variant['id']}",
            {"regular_price": "1750"},
        ).status_code
        == 200
    )
    activated = api.patch(world.owner_a, f"/services/{created['id']}", {"status": "active"})
    assert activated.status_code == 200
    assert activated.json()["missing_price"] is False
    assert (
        activated.json()["variants"][0]["status"] == "active"
    )  # variants follow the service out of draft


def test_same_name_for_different_audiences_is_allowed_but_not_twice_for_one(
    api: Api, world: World
) -> None:
    make_service(api, world.owner_a, "Smoothening", audience="women")
    make_service(api, world.owner_a, "Smoothening", audience="men")
    response = api.post(
        world.owner_a,
        "/services",
        {"name": "SMOOTHENING", "audience": "men", "variants": [{"regular_price": "1"}]},
    )
    assert response.status_code == 409


def test_unknown_or_foreign_category_is_rejected(
    api: Api, world: World, client: TestClient, keys: KeyPair
) -> None:
    other = Api(client, keys, world.org_b)
    foreign = make_category(other, world.owner_b, "Org B category")
    response = api.post(
        world.owner_a,
        "/services",
        {"name": "X", "category_id": foreign["id"], "variants": [{"regular_price": "1"}]},
    )
    assert response.status_code == 422
    assert (
        api.post(
            world.owner_a,
            "/services",
            {"name": "X", "category_id": str(uuid.uuid4()), "variants": [{"regular_price": "1"}]},
        ).status_code
        == 422
    )


def test_standard_variant_and_variant_management(api: Api, world: World) -> None:
    service = make_service(api, world.owner_a, "Head Massage", variants=[{"regular_price": "600"}])
    assert (
        service["variants"][0]["label"] is None
        and service["variants"][0]["variant_type"] == "standard"
    )
    # a second variant needs a label, and the existing unlabeled one blocks it
    assert (
        api.post(
            world.owner_a,
            f"/services/{service['id']}/variants",
            {"label": "Long", "regular_price": "800"},
        ).status_code
        == 422
    )
    # an active service's new variant needs a price
    tiered = make_service(api, world.owner_a, "Cut")
    assert (
        api.post(world.owner_a, f"/services/{tiered['id']}/variants", {"label": "Kids"}).status_code
        == 422
    )
    added = api.post(
        world.owner_a,
        f"/services/{tiered['id']}/variants",
        {"label": "Kids", "regular_price": "350"},
    )
    assert added.status_code == 201 and added.json()["status"] == "active"
    assert (
        api.post(
            world.owner_a,
            f"/services/{tiered['id']}/variants",
            {"label": "kids", "regular_price": "1"},
        ).status_code
        == 409
    )
    archived = api.patch(
        world.owner_a,
        f"/services/{tiered['id']}/variants/{added.json()['id']}",
        {"status": "archived"},
    )
    assert archived.status_code == 200
    assert (
        api.post(
            world.owner_a,
            f"/services/{tiered['id']}/variants",
            {"label": "Kids", "regular_price": "360"},
        ).status_code
        == 201
    )


def test_member_price_rules_on_update(api: Api, world: World) -> None:
    service = make_service(
        api, world.owner_a, "Mask", variants=[{"regular_price": "600", "member_price": "500"}]
    )
    variant = service["variants"][0]
    response = api.patch(
        world.owner_a,
        f"/services/{service['id']}/variants/{variant['id']}",
        {"member_available": False},
    )
    assert response.status_code == 422  # member_price 500 still set
    ok = api.patch(
        world.owner_a,
        f"/services/{service['id']}/variants/{variant['id']}",
        {"member_available": False, "member_price": None},
    )
    assert ok.status_code == 200 and ok.json()["member_price"] is None


def test_starting_price_flag_and_duration_override(api: Api, world: World) -> None:
    service = make_service(
        api,
        world.owner_a,
        "Neoplex",
        duration_minutes=90,
        variants=[{"regular_price": "3500", "is_starting_price": True, "duration_minutes": 120}],
    )
    assert service["variants"][0]["is_starting_price"] is True
    assert service["missing_duration"] is False


def test_list_filters_search_pagination(api: Api, world: World) -> None:
    category = make_category(api, world.owner_a, "Filters")
    for name in ("Alpha Cut", "Alpha_50% Special", "Beta Cut"):
        make_service(api, world.owner_a, name, category_id=category["id"])
    make_service(api, world.owner_a, "Men Alpha", audience="men")
    assert api.get(world.owner_a, "/services", q="alpha").json()["total"] == 3
    assert (
        api.get(world.owner_a, "/services", q="50%").json()["total"] == 1
    )  # % is literal, not a wildcard
    assert api.get(world.owner_a, "/services", q="_").json()["total"] == 1
    assert api.get(world.owner_a, "/services", category_id=category["id"]).json()["total"] == 3
    assert api.get(world.owner_a, "/services", audience="men", q="alpha").json()["total"] == 1
    page = api.get(world.owner_a, "/services", category_id=category["id"], limit=2, offset=0).json()
    rest = api.get(world.owner_a, "/services", category_id=category["id"], limit=2, offset=2).json()
    assert len(page["items"]) == 2 and len(rest["items"]) == 1 and page["total"] == 3
    assert api.get(world.owner_a, "/services", limit=0).status_code == 422
    assert api.get(world.owner_a, "/services", status="bogus").status_code == 422


# --------------------------------------------------------------------------- visibility (RLS through the API)
def test_non_managers_only_ever_see_active_services(api: Api, world: World) -> None:
    visible = make_service(api, world.owner_a, "Visible One")
    draft = api.post(
        world.owner_a, "/services", {"name": "Hidden Draft", "variants": [{"regular_price": "100"}]}
    ).json()
    inactive = make_service(api, world.owner_a, "Inactive One")
    api.patch(world.owner_a, f"/services/{inactive['id']}", {"status": "inactive"})

    owner_ids = {s["id"] for s in api.get(world.owner_a, "/services", limit=200).json()["items"]}
    assert {visible["id"], draft["id"], inactive["id"]} <= owner_ids
    for person in (world.manager_a1, world.accountant_a_a2, world.staff_a1, world.customer_a):
        ids = {s["id"] for s in api.get(person, "/services", limit=200).json()["items"]}
        assert visible["id"] in ids, person.email
        assert draft["id"] not in ids and inactive["id"] not in ids, person.email
        assert api.get(person, f"/services/{draft['id']}").status_code == 404, person.email


def test_cross_tenant_and_no_access_are_refused(
    api: Api, world: World, client: TestClient, keys: KeyPair
) -> None:
    service = make_service(api, world.owner_a, "Tenant A Only")
    assert api.get(world.owner_b, "/services").status_code == 403
    assert api.get(world.no_access, "/services").status_code == 403
    assert (
        client.get(
            f"/api/v1/organizations/{world.org_b}/services/{service['id']}",
            headers=auth(keys, world.owner_b),
        ).status_code
        == 404
    )
    other = Api(client, keys, world.org_b)
    assert service["id"] not in {
        s["id"] for s in other.get(world.owner_b, "/services", limit=200).json()["items"]
    }


def test_every_mutation_is_audited_with_the_actor(
    api: Api, world: World, admin: Connection
) -> None:
    service = make_service(api, world.owner_a, "Audited Service")
    api.patch(world.owner_a, f"/services/{service['id']}", {"description": "changed"})
    rows = admin.execute(
        text(
            "SELECT action, actor_user_id FROM salonos.audit_logs WHERE resource_id = :r ORDER BY occurred_at"
        ),
        {"r": service["id"]},
    ).all()
    assert [r[0] for r in rows] == ["catalogue.service_created", "catalogue.service_updated"]
    assert {r[1] for r in rows} == {world.owner_a.profile_id}


# --------------------------------------------------------------------------- branch overrides
def test_branch_catalogue_shows_one_price_and_retired_overrides_are_refused_and_ignored(
    api: Api, world: World, admin: Connection
) -> None:
    service = make_service(api, world.owner_a, "Override Me")
    short = service["variants"][0]
    base = api.get(world.owner_a, f"/branches/{world.branch_a1}/catalogue").json()
    entry = next(s for s in base if s["service_id"] == service["id"])
    assert (
        entry["variants"][0]["regular_price"] == "1500.00"
        and entry["variants"][0]["price_overridden"] is False
    )

    put = api.put(
        world.owner_a,
        f"/branches/{world.branch_a1}/variants/{short['id']}/override",
        {"regular_price": "1400", "member_price": "1200"},
    )
    # Stage 2 rule (3.1): overrides are retired, so setting one is refused with a clear code ...
    assert put.status_code == 409 and put.json()["error"]["code"] == "branch_overrides_retired"
    # ... and a legacy row that already exists is kept for the report but never read.
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, regular_price) "
            "VALUES (:o, :b, :v, 1400.00)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": short["id"]},
    )
    admin.commit()
    at_a1 = next(
        s
        for s in api.get(world.owner_a, f"/branches/{world.branch_a1}/catalogue").json()
        if s["service_id"] == service["id"]
    )
    at_a2 = next(
        s
        for s in api.get(world.owner_a, f"/branches/{world.branch_a2}/catalogue").json()
        if s["service_id"] == service["id"]
    )
    assert (
        at_a1["variants"][0]["regular_price"] == "1500.00"
        and at_a1["variants"][0]["price_overridden"] is False
    )
    assert (
        at_a2["variants"][0]["regular_price"] == "1500.00"
        and at_a2["variants"][0]["price_overridden"] is False
    )


def test_a_legacy_unavailable_row_no_longer_hides_a_service_at_that_branch(
    api: Api, world: World, admin: Connection
) -> None:
    service = make_service(api, world.owner_a, "Not At A1", variants=[{"regular_price": "100"}])
    variant = service["variants"][0]
    admin.execute(
        text(
            "INSERT INTO salonos.branch_variant_overrides (organization_id, branch_id, variant_id, is_available) "
            "VALUES (:o, :b, :v, false)"
        ),
        {"o": world.org_a, "b": world.branch_a1, "v": variant["id"]},
    )
    admin.commit()
    names_a1 = {
        s["name"] for s in api.get(world.owner_a, f"/branches/{world.branch_a1}/catalogue").json()
    }
    names_a2 = {
        s["name"] for s in api.get(world.owner_a, f"/branches/{world.branch_a2}/catalogue").json()
    }
    assert "Not At A1" in names_a1 and "Not At A1" in names_a2  # one menu for every branch (3.1)


def test_the_override_route_is_retired_whatever_the_body(api: Api, world: World) -> None:
    """Stage 2 rule (3.1): one menu and one price for every branch, so no override body is accepted any more."""
    service = make_service(api, world.owner_a, "Validate Override")
    variant = service["variants"][0]
    url = f"/branches/{world.branch_a1}/variants/{variant['id']}/override"
    for body in ({"regular_price": "5"}, {"is_available": False}, {"regular_price": "-1"}, {}):
        refused = api.put(world.owner_a, url, body)
        assert refused.status_code in (409, 422)
    assert api.put(world.owner_a, url, {"regular_price": "5"}).json()["error"]["code"] == (
        "branch_overrides_retired"
    )


def test_branch_endpoints_refuse_foreign_branches_and_readers(api: Api, world: World) -> None:
    service = make_service(api, world.owner_a, "Scoped")
    variant = service["variants"][0]
    # a branch of another organization is a 404 even for an owner holding an organization-wide grant
    assert api.get(world.owner_a, f"/branches/{world.branch_b1}/catalogue").status_code == 404
    assert (
        api.put(
            world.owner_a, f"/branches/{world.branch_b1}/variants/{variant['id']}/override", {}
        ).status_code
        == 404
    )
    # read-only roles cannot override; branch managers only read their own branch
    for person in (world.manager_a1, world.staff_a1, world.accountant_a_all, world.customer_a):
        assert (
            api.put(
                person,
                f"/branches/{world.branch_a1}/variants/{variant['id']}/override",
                {"regular_price": "1"},
            ).status_code
            == 403
        )
    assert api.get(world.manager_a1, f"/branches/{world.branch_a1}/catalogue").status_code == 200
    assert api.get(world.manager_a1, f"/branches/{world.branch_a2}/catalogue").status_code == 403


def test_branch_scoped_manage_is_pure_configuration_not_code(
    api: Api, world: World, admin: Connection
) -> None:
    """Branch-scoped manage stays configuration: the override route is still permission-gated, though retired (3.1)."""
    helper = add_custom_role(
        admin,
        world,
        key="branch_price_admin",
        permissions=["catalogue.read", "catalogue.manage"],
        branch=world.branch_a1,
        label="price_admin_a1",
    )
    service = make_service(api, world.owner_a, "Branch Priced")
    variant = service["variants"][0]
    assert (
        api.put(
            helper,
            f"/branches/{world.branch_a1}/variants/{variant['id']}/override",
            {"regular_price": "999"},
        ).status_code
        == 409  # allowed by permission, refused because overrides are retired
    )
    assert (
        api.put(
            helper,
            f"/branches/{world.branch_a2}/variants/{variant['id']}/override",
            {"regular_price": "999"},
        ).status_code
        == 403
    )
    # ... but organization-level catalogue changes stay with organization-wide managers
    assert (
        api.post(
            helper, "/services", {"name": "Nope", "variants": [{"regular_price": "1"}]}
        ).status_code
        == 403
    )
    assert api.patch(helper, f"/services/{service['id']}", {"name": "Renamed"}).status_code == 403

"""Staff API: designations, staff records, branch assignments, skills, and who may see what."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api, error_code, make_service
from tests.helpers import KeyPair, Person, World


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World) -> Api:
    return Api(client, keys, world.org_a)


def new_staff(
    api: Api, world: World, name: str, branches: list[uuid.UUID], **extra: object
) -> dict[str, Any]:
    response = api.post(
        world.owner_a,
        "/staff",
        {"full_name": name, "branch_ids": [str(b) for b in branches], **extra},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


# --------------------------------------------------------------------------- designations
def test_designations_are_owner_defined_and_nothing_is_seeded(api: Api, world: World) -> None:
    assert (
        api.get(world.owner_a, "/staff-designations").json() == []
    )  # open question P3-08: not invented
    created = api.post(
        world.owner_a, "/staff-designations", {"name": "Senior Stylist", "sort_order": 1}
    )
    assert created.status_code == 201
    assert (
        api.post(world.owner_a, "/staff-designations", {"name": "senior stylist"}).status_code
        == 409
    )
    assert api.post(world.owner_a, "/staff-designations", {"name": "   "}).status_code == 422
    assert (
        api.patch(
            world.owner_a, f"/staff-designations/{created.json()['id']}", {"name": "Lead Stylist"}
        ).json()["name"]
        == "Lead Stylist"
    )


def test_only_staff_managers_change_designations(api: Api, world: World) -> None:
    for person in (
        world.manager_a1,
        world.accountant_a_all,
        world.staff_a1,
        world.customer_a,
        world.owner_b,
    ):
        assert api.post(person, "/staff-designations", {"name": "X"}).status_code == 403, (
            person.email
        )


# --------------------------------------------------------------------------- staff records
def test_create_staff_with_designation_branches_and_skills(api: Api, world: World) -> None:
    designation = api.post(world.owner_a, "/staff-designations", {"name": "Stylist"}).json()
    service = make_service(api, world.owner_a, "Skill Service")
    member = new_staff(
        api,
        world,
        "Test Stylist",
        [world.branch_a1, world.branch_a2],
        designation_id=designation["id"],
        primary_branch_id=str(world.branch_a1),
        service_ids=[service["id"]],
        phone="+91 90000 00000",
        email="stylist@example.test",
        joined_on="2026-01-05",
    )
    assert member["designation_id"] == designation["id"]
    assert set(member["branch_ids"]) == {str(world.branch_a1), str(world.branch_a2)}
    assert member["primary_branch_id"] == str(world.branch_a1)
    assert member["service_ids"] == [service["id"]]
    assert member["phone"] == "+91 90000 00000"  # the owner may see contact details


@pytest.mark.parametrize(
    "body",
    [
        {"full_name": ""},
        {"full_name": "A", "phone": "abc"},
        {"full_name": "A", "email": "not-an-email"},
        {"full_name": "A", "status": "deleted"},
        {"full_name": "A", "organization_id": str(uuid.uuid4())},
    ],
)
def test_staff_validation(api: Api, world: World, body: dict[str, Any]) -> None:
    response = api.post(world.owner_a, "/staff", body)
    assert response.status_code == 422 and error_code(response) == "validation_error"


def test_references_must_belong_to_the_organization(
    api: Api, world: World, client: TestClient, keys: KeyPair
) -> None:
    other_service = make_service(Api(client, keys, world.org_b), world.owner_b, "Org B service")
    assert (
        api.post(
            world.owner_a, "/staff", {"full_name": "X", "branch_ids": [str(world.branch_b1)]}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a, "/staff", {"full_name": "X", "service_ids": [other_service["id"]]}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a, "/staff", {"full_name": "X", "designation_id": str(uuid.uuid4())}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a,
            "/staff",
            {
                "full_name": "X",
                "branch_ids": [str(world.branch_a1)],
                "primary_branch_id": str(world.branch_a2),
            },
        ).status_code
        == 422
    )
    # nothing from the failed requests was saved
    assert api.get(world.owner_a, "/staff", q="X").json()["total"] == 0


def test_staff_can_only_be_linked_to_a_login_of_the_same_organization(
    api: Api, world: World
) -> None:
    linked = new_staff(
        api, world, "Has Login", [world.branch_a1], user_profile_id=str(world.staff_a1.profile_id)
    )
    assert linked["user_profile_id"] == str(world.staff_a1.profile_id)
    # the same login cannot be attached to a second record
    again = api.post(
        world.owner_a,
        "/staff",
        {"full_name": "Dup Login", "user_profile_id": str(world.staff_a1.profile_id)},
    )
    assert again.status_code == 409
    # a signed-in person who belongs to no salon (or another one) cannot be linked
    for profile in (world.no_access.profile_id, world.owner_b.profile_id):
        assert (
            api.post(
                world.owner_a, "/staff", {"full_name": "No", "user_profile_id": str(profile)}
            ).status_code
            == 422
        )


def test_branch_assignment_replace_primary_and_ending(api: Api, world: World) -> None:
    member = new_staff(
        api, world, "Roamer", [world.branch_a1], primary_branch_id=str(world.branch_a1)
    )
    moved = api.put(
        world.owner_a,
        f"/staff/{member['id']}/branches",
        {"branch_ids": [str(world.branch_a2)], "primary_branch_id": str(world.branch_a2)},
    )
    assert moved.status_code == 200
    assert moved.json()["branch_ids"] == [str(world.branch_a2)] and moved.json()[
        "primary_branch_id"
    ] == str(world.branch_a2)
    both = api.put(
        world.owner_a,
        f"/staff/{member['id']}/branches",
        {
            "branch_ids": [str(world.branch_a1), str(world.branch_a2)],
            "primary_branch_id": str(world.branch_a1),
        },
    )
    assert set(both.json()["branch_ids"]) == {str(world.branch_a1), str(world.branch_a2)}
    assert both.json()["primary_branch_id"] == str(world.branch_a1)  # exactly one primary
    # the branch filter honours assignments
    assert member["id"] in [
        s["id"]
        for s in api.get(world.owner_a, "/staff", branch_id=str(world.branch_a2)).json()["items"]
    ]
    api.put(
        world.owner_a, f"/staff/{member['id']}/branches", {"branch_ids": [str(world.branch_a1)]}
    )
    assert member["id"] not in [
        s["id"]
        for s in api.get(world.owner_a, "/staff", branch_id=str(world.branch_a2)).json()["items"]
    ]


def test_skills_are_replaced_not_accumulated(api: Api, world: World) -> None:
    first, second = (
        make_service(api, world.owner_a, "Skill A"),
        make_service(api, world.owner_a, "Skill B"),
    )
    member = new_staff(
        api, world, "Skilled", [world.branch_a1], service_ids=[first["id"], second["id"]]
    )
    assert set(member["service_ids"]) == {first["id"], second["id"]}
    updated = api.put(
        world.owner_a, f"/staff/{member['id']}/skills", {"service_ids": [second["id"]]}
    )
    assert updated.json()["service_ids"] == [second["id"]]
    again = api.put(
        world.owner_a, f"/staff/{member['id']}/skills", {"service_ids": [first["id"], second["id"]]}
    )
    assert set(again.json()["service_ids"]) == {first["id"], second["id"]}


def test_update_and_filters(api: Api, world: World) -> None:
    designation = api.post(world.owner_a, "/staff-designations", {"name": "Beautician"}).json()
    member = new_staff(api, world, "Filter Me", [world.branch_a1], designation_id=designation["id"])
    new_staff(api, world, "Someone Else", [world.branch_a1])
    assert api.get(world.owner_a, "/staff", designation_id=designation["id"]).json()["total"] == 1
    assert api.get(world.owner_a, "/staff", q="filter").json()["total"] == 1
    assert (
        api.patch(world.owner_a, f"/staff/{member['id']}", {"status": "inactive"}).json()["status"]
        == "inactive"
    )
    assert api.get(world.owner_a, "/staff", status="inactive").json()["total"] == 1
    assert api.get(world.owner_a, "/staff", limit=0).status_code == 422


# --------------------------------------------------------------------------- who may see staff
def test_branch_scoped_readers_see_only_staff_assigned_to_their_branch(
    api: Api, world: World
) -> None:
    at_a1 = new_staff(api, world, "Only A1", [world.branch_a1])
    at_a2 = new_staff(api, world, "Only A2", [world.branch_a2])
    unassigned = new_staff(api, world, "Unassigned", [])

    def ids(person: Person) -> set[str]:
        response = api.get(person, "/staff", limit=200)
        assert response.status_code == 200, person.email
        return {s["id"] for s in response.json()["items"]}

    assert {at_a1["id"], at_a2["id"], unassigned["id"]} <= ids(world.owner_a)
    assert {at_a1["id"], at_a2["id"], unassigned["id"]} <= ids(world.accountant_a_all)
    manager = ids(world.manager_a1)
    assert at_a1["id"] in manager and at_a2["id"] not in manager and unassigned["id"] not in manager
    accountant_a2 = ids(world.accountant_a_a2)
    assert at_a2["id"] in accountant_a2 and at_a1["id"] not in accountant_a2
    assert api.get(world.manager_a1, f"/staff/{at_a2['id']}").status_code == 404


def test_contact_details_follow_the_branch_and_the_permission(api: Api, world: World) -> None:
    # D-13 (owner decision): Managers see contact details of staff in their OWN branches; roles without
    # `staff.contact.read` (for example the retired Accountant) and staff in other branches stay hidden.
    member = new_staff(
        api,
        world,
        "Private Person",
        [world.branch_a1],
        phone="+91 90000 11111",
        email="private@example.test",
    )
    seen_by_manager = api.get(world.manager_a1, f"/staff/{member['id']}").json()
    assert seen_by_manager["full_name"] == "Private Person"
    assert seen_by_manager["phone"] == "+91 90000 11111"
    assert (
        api.get(world.owner_a, f"/staff/{member['id']}").json()["email"] == "private@example.test"
    )
    listing = api.get(world.manager_a1, "/staff", q="Private").json()["items"][0]
    assert listing["email"] == "private@example.test"
    # not for a role without the contact permission (the retired Accountant), whatever it can see
    seen = api.get(world.accountant_a_all, f"/staff/{member['id']}")
    if seen.status_code == 200:
        assert seen.json()["phone"] is None and seen.json()["email"] is None


def test_roles_without_staff_read_and_other_tenants_are_refused(api: Api, world: World) -> None:
    for person in (world.staff_a1, world.customer_a, world.no_access, world.owner_b):
        assert api.get(person, "/staff").status_code == 403, person.email
        assert api.get(person, "/staff-designations").status_code == 403, person.email
    for person in (world.manager_a1, world.accountant_a_all, world.staff_a1, world.customer_a):
        assert api.post(person, "/staff", {"full_name": "Nope"}).status_code == 403, person.email


def test_inactive_staff_are_hidden_from_non_managers(api: Api, world: World) -> None:
    member = new_staff(api, world, "Leaver", [world.branch_a1])
    api.patch(world.owner_a, f"/staff/{member['id']}", {"status": "inactive"})
    assert member["id"] not in {
        s["id"] for s in api.get(world.manager_a1, "/staff", limit=200).json()["items"]
    }
    assert member["id"] in {
        s["id"] for s in api.get(world.owner_a, "/staff", limit=200).json()["items"]
    }


def test_staff_audit_never_contains_contact_details(
    api: Api, world: World, admin: Connection
) -> None:
    member = new_staff(
        api,
        world,
        "Audit Me",
        [world.branch_a1],
        phone="+91 98765 43210",
        email="audit.me@example.test",
    )
    api.patch(world.owner_a, f"/staff/{member['id']}", {"phone": "+91 91111 22222"})
    rows = admin.execute(
        text("SELECT action, metadata::text FROM salonos.audit_logs WHERE resource_id = :r"),
        {"r": member["id"]},
    ).all()
    assert {r[0] for r in rows} >= {"staff.created", "staff.updated"}
    joined = " ".join(r[1] for r in rows)
    assert "98765" not in joined and "audit.me@example.test" not in joined and "91111" not in joined

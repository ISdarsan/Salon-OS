"""Consent records, privacy requests and the customer's own data. No legal wording or policy is invented or seeded."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.helpers import KeyPair, World
from tests.phase4_helpers import P4
from tests.phase5_helpers import P5, booking_body


@pytest.fixture
def api(client: TestClient, keys: KeyPair, world: World, p4: P4, p5: P5) -> Api:
    return Api(client, keys, world.org_a)


def publish(
    api: Api, world: World, purpose: str = "marketing", body: str = "Owner-written test text."
) -> dict:  # type: ignore[type-arg]
    created = api.post(
        world.owner_a,
        "/portal-admin/consent-versions",
        {"purpose": purpose, "title": f"Title {purpose}", "body": body},
    )
    assert created.status_code == 201, created.text
    published = api.post(
        world.owner_a, f"/portal-admin/consent-versions/{created.json()['id']}/publish", {}
    )
    assert published.status_code == 200, published.text
    return dict(published.json())


# =========================================================================== consent
def test_no_consent_text_exists_until_the_owner_publishes_one(
    api: Api, world: World, admin: Connection
) -> None:
    assert api.get(world.customer_a, "/portal/consents").json() == []
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.consent_versions WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
        == 0
    )  # nothing seeded
    assert api.get(world.owner_a, "/portal-admin/consent-versions").json() == []


def test_consent_versions_are_authored_published_and_frozen(api: Api, world: World, p4: P4) -> None:
    draft = api.post(
        world.owner_a,
        "/portal-admin/consent-versions",
        {"purpose": "marketing", "title": "T", "body": "Draft body"},
    ).json()
    assert draft["status"] == "draft" and draft["version"] == 1
    assert api.get(world.customer_a, "/portal/consents").json() == []  # drafts stay private
    for person in (world.customer_a, world.manager_a1, p4.reception, world.staff_a1):
        assert (
            api.post(
                person,
                "/portal-admin/consent-versions",
                {"purpose": "x_y", "title": "T", "body": "B"},
            ).status_code
            == 403
        ), person.email
    assert (
        api.post(
            world.owner_a,
            "/portal-admin/consent-versions",
            {"purpose": "Bad Purpose", "title": "T", "body": "B"},
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.owner_a, f"/portal-admin/consent-versions/{draft['id']}/retire", {}
        ).status_code
        == 409
    )  # draft cannot be retired
    api.post(world.owner_a, f"/portal-admin/consent-versions/{draft['id']}/publish", {})
    assert (
        api.post(
            world.owner_a, f"/portal-admin/consent-versions/{draft['id']}/publish", {}
        ).status_code
        == 409
    )
    second = api.post(
        world.owner_a,
        "/portal-admin/consent-versions",
        {"purpose": "marketing", "title": "T2", "body": "New body"},
    ).json()
    assert (
        second["version"] == 2
    )  # a change is a new version; the published text itself can never be edited
    shown = api.get(world.customer_a, "/portal/consents").json()
    assert [(c["purpose"], c["version"], c["body"]) for c in shown] == [
        ("marketing", 1, "Draft body")
    ]


def test_consent_decisions_are_append_only_and_versioned(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    version = publish(api, world)
    granted = api.post(
        world.customer_a, "/portal/consents", {"version_id": version["id"], "decision": "granted"}
    )
    assert granted.status_code == 201 and granted.json()[0]["my_decision"] == "granted"
    withdrawn = api.post(
        world.customer_a, "/portal/consents", {"version_id": version["id"], "decision": "withdrawn"}
    )
    assert withdrawn.json()[0]["my_decision"] == "withdrawn"
    rows = admin.execute(
        text(
            "SELECT decision, source, version_id FROM salonos.customer_consents WHERE customer_id = :c ORDER BY recorded_at"
        ),
        {"c": p4.customer_login},
    ).all()
    assert [(r[0], r[1]) for r in rows] == [
        ("granted", "portal"),
        ("withdrawn", "portal"),
    ]  # history kept, never edited
    assert (
        api.get(p4.other_customer_login, "/portal/consents").json()[0]["my_decision"] is None
    )  # someone else's decision is not mine
    # not published / unknown / invalid
    draft = api.post(
        world.owner_a,
        "/portal-admin/consent-versions",
        {"purpose": "other_use", "title": "T", "body": "B"},
    ).json()
    assert (
        api.post(
            world.customer_a, "/portal/consents", {"version_id": draft["id"], "decision": "granted"}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.customer_a, "/portal/consents", {"version_id": version["id"], "decision": "maybe"}
        ).status_code
        == 422
    )
    assert (
        api.post(
            world.customer_a,
            "/portal/consents",
            {
                "version_id": version["id"],
                "decision": "granted",
                "customer_id": str(p4.other_customer_record),
            },
        ).status_code
        == 422
    )
    for person in (world.staff_a1, world.accountant_a_all, p4.reception):
        assert (
            api.post(
                person, "/portal/consents", {"version_id": version["id"], "decision": "granted"}
            ).status_code
            == 403
        )
    api.post(world.owner_a, f"/portal-admin/consent-versions/{version['id']}/retire", {})
    assert (
        api.get(world.customer_a, "/portal/consents").json() == []
    )  # retired texts are no longer offered
    assert (
        api.post(
            world.customer_a,
            "/portal/consents",
            {"version_id": version["id"], "decision": "granted"},
        ).status_code
        == 422
    )


# =========================================================================== privacy requests
def test_privacy_request_lifecycle_and_reviewer_rules(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    created = api.post(
        world.customer_a,
        "/portal/privacy-requests",
        {"kind": "deletion", "note": "Please remove me"},
    )
    assert created.status_code == 201 and created.json()["status"] == "submitted"
    rid = created.json()["id"]
    assert (
        api.post(world.customer_a, "/portal/privacy-requests", {"kind": "deletion"}).status_code
        == 409
    )  # one open request per kind
    assert (
        api.post(world.customer_a, "/portal/privacy-requests", {"kind": "access"}).status_code
        == 201
    )
    assert (
        api.post(world.customer_a, "/portal/privacy-requests", {"kind": "erase"}).status_code == 422
    )
    assert "privacy_request" in [
        n["kind"] for n in api.get(world.owner_a, "/notifications").json()["items"]
    ]

    # who can see and decide
    assert api.get(world.customer_a, "/portal/privacy-requests").json()[0]["customer_note"] in (
        "Please remove me",
        None,
    )
    assert api.get(p4.other_customer_login, "/portal/privacy-requests").json() == []
    for person in (p4.reception, world.manager_a1, world.staff_a1, world.customer_a):
        assert api.get(person, "/portal-admin/privacy-requests").status_code == 403, person.email
        assert (
            api.post(
                person, f"/portal-admin/privacy-requests/{rid}/decision", {"status": "approved"}
            ).status_code
            == 403
        )
    listing = api.get(world.owner_a, "/portal-admin/privacy-requests").json()
    assert {r["id"] for r in listing} >= {rid} and listing[0]["customer_name"]

    # transitions are enforced
    def decide(status: str, note: str | None = None) -> Any:
        return api.post(
            world.owner_a,
            f"/portal-admin/privacy-requests/{rid}/decision",
            {"status": status, "note": note},
        )

    assert decide("approved").status_code == 409  # must be reviewed first
    assert decide("in_review").status_code == 200
    assert (
        api.post(world.customer_a, f"/portal/privacy-requests/{rid}/cancel", {}).status_code == 409
    )  # picked up: no longer withdrawable
    approved = decide("approved", "Approved in principle")
    assert (
        approved.status_code == 200 and approved.json()["decision_note"] == "Approved in principle"
    )
    assert decide("in_review").status_code == 409
    assert decide("fulfilled").status_code == 200
    assert decide("rejected").status_code == 409  # final
    events = [
        (e["from_status"], e["to_status"])
        for e in api.get(world.customer_a, "/portal/privacy-requests").json()[-1]["events"]
    ]
    assert events[0] == (None, "submitted") and events[-1] == ("approved", "fulfilled")

    # approving a deletion request deletes NOTHING by itself: records still exist (a person acts under a policy, P5-03)
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.customers WHERE id = :c AND status = 'active'"),
            {"c": p4.customer_login},
        ).scalar_one()
        == 1
    )
    assert api.get(world.customer_a, "/portal/profile").status_code == 200
    kinds = [n["kind"] for n in api.get(world.customer_a, "/notifications").json()["items"]]
    assert "privacy_decision" in kinds


def test_a_customer_can_withdraw_only_their_own_unreviewed_request(
    api: Api, world: World, p4: P4
) -> None:
    mine = api.post(world.customer_a, "/portal/privacy-requests", {"kind": "access"}).json()
    assert (
        api.post(
            p4.other_customer_login, f"/portal/privacy-requests/{mine['id']}/cancel", {}
        ).status_code
        == 404
    )
    cancelled = api.post(world.customer_a, f"/portal/privacy-requests/{mine['id']}/cancel", {})
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert (
        api.post(world.customer_a, "/portal/privacy-requests", {"kind": "access"}).status_code
        == 201
    )  # a new one is allowed after


@pytest.mark.usefixtures("ready_a1")
def test_my_data_returns_only_the_signed_in_customers_data(api: Api, world: World, p4: P4) -> None:
    api.post(world.customer_a, "/portal/bookings", booking_body(world, p4))
    api.post(
        p4.other_customer_login,
        "/portal/bookings",
        booking_body(world, p4, hour=15, customer_note="Other private note"),
    )
    version = publish(api, world)
    api.post(
        world.customer_a, "/portal/consents", {"version_id": version["id"], "decision": "granted"}
    )
    data = api.get(world.customer_a, "/portal/my-data")
    assert data.status_code == 200
    body = data.json()
    assert (
        body["profile"]["account_email"] == world.customer_a.email
        and len(body["appointments"]) == 1
    )
    assert body["consents"][0]["my_decision"] == "granted"
    assert "Other private note" not in data.text and "Other Customer" not in data.text
    assert api.get(world.accountant_a_all, "/portal/my-data").status_code == 403
    assert api.get(world.owner_b, "/portal/my-data").status_code == 403


def test_privacy_and_portal_actions_are_audited(
    api: Api, world: World, p4: P4, admin: Connection
) -> None:
    version = publish(api, world)
    api.post(
        world.customer_a, "/portal/consents", {"version_id": version["id"], "decision": "granted"}
    )
    api.post(world.customer_a, "/portal/privacy-requests", {"kind": "access"})
    api.get(world.customer_a, "/portal/my-data")
    actions = set(admin.execute(text("SELECT action FROM salonos.audit_logs")).scalars().all())
    assert {
        "consent.version_created",
        "consent.version_published",
        "consent.granted",
        "privacy.access_requested",
        "privacy.data_viewed",
    } <= actions

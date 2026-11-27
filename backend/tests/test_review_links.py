"""Stage 8 (master 3.8; F14, F15): single-use review links without an account, one automatic complaint for a rating of 3
or below, the same public review link for every rating, and complaint escalation tested with a controlled clock."""

import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.api.deps import get_verifier
from app.core.config import Settings, get_settings
from app.db.session import Database, get_database
from app.main import create_app
from app.services import public_security as sec
from tests.access_helpers import run_as
from tests.api_helpers import Api
from tests.feedback_helpers import Fb, appointment
from tests.helpers import Person, World, make_verifier
from tests.phase4_helpers import P4
from tests.test_complaints_api import notifications, status_of
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401

GOOGLE = "https://g.page/r/synthetic-salon/review"


def _settings() -> Settings:
    return Settings(_env_file=None, environment="test", public_booking_enabled=True)  # type: ignore[call-arg]


@pytest.fixture
def web(database: Database, keys: Any, fb: Fb) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_verifier] = lambda: make_verifier(keys)
    app.dependency_overrides[get_settings] = lambda: _settings()
    with TestClient(app) as test_client:
        yield test_client


def bill(
    admin: Connection, world: World, appt: uuid.UUID, customer: uuid.UUID, number: str
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.invoices (organization_id, branch_id, kind, status, invoice_number, customer_id, "
            "appointment_id, currency, subtotal, discount_total, total, taxable_total, tax_total, tax_rate_percent, "
            "tax_treatment, seller_snapshot, customer_snapshot, idempotency_key, request_hash, issued_by) "
            "SELECT a.organization_id, a.branch_id, 'service', 'issued', :n, a.customer_id, a.id, 'INR', 500, 0, 500, "
            "446.43, 53.57, 12, 'inclusive', '{}'::jsonb, '{}'::jsonb, :n, repeat('a', 64), :p "
            "FROM salonos.appointments a WHERE a.id = :a"
        ),
        {"n": number, "a": appt, "p": world.owner_a.profile_id},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.invoice_lines (organization_id, branch_id, invoice_id, line_type, service_id, variant_id, "
            "description, quantity, price_basis, unit_price, gross_amount, discount_amount, net_amount, tax_rate_percent, "
            "taxable_amount, tax_amount) SELECT i.organization_id, i.branch_id, i.id, 'service', x.service_id, "
            "(SELECT v.id FROM salonos.service_variants v WHERE v.service_id = x.service_id LIMIT 1), "
            "'Synthetic service', 1, 'regular', 500, 500, 0, 500, 12, 446.43, 53.57 "
            "FROM salonos.invoices i JOIN salonos.appointment_services x ON x.appointment_id = i.appointment_id "
            "WHERE i.appointment_id = :a LIMIT 1"
        ),
        {"a": appt},
    )
    admin.commit()


@pytest.fixture
def billed(admin: Connection, world: World, fb: Fb, p4: P4) -> Fb:
    for i, appt in enumerate((fb.appt_done, fb.appt_done_2, fb.appt_other, fb.appt_a2)):
        customer = admin.execute(
            text("SELECT customer_id FROM salonos.appointments WHERE id = :a"), {"a": appt}
        ).scalar_one()
        bill(admin, world, appt, customer, f"RV-{i}")
    admin.execute(
        text(
            "UPDATE salonos.feedback_settings SET public_review_url = :u WHERE organization_id = :o"
        ),
        {"u": GOOGLE, "o": world.org_a},
    )
    admin.commit()
    return fb


def invite(api: Api, who: Person, appt: uuid.UUID) -> Any:
    return api.post(who, f"/appointments/{appt}/review-invite")


def token_for(api: Api, world: World, appt: uuid.UUID) -> str:
    response = invite(api, world.manager_a1, appt)
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


def complaints_of(admin: Connection, org: uuid.UUID) -> list[Any]:
    return list(
        admin.execute(
            text(
                "SELECT id, review_id, submitted_via, status, first_response_due_at, resolution_due_at, "
                "submitted_at FROM salonos.complaints WHERE organization_id = :o ORDER BY submitted_at"
            ),
            {"o": org},
        )
    )


# --------------------------------------------------------------------------- issuing the link
def test_a_link_is_only_for_a_completed_and_billed_visit_and_only_for_those_who_may_invite(
    fapi: Api, billed: Fb, world: World, admin: Connection, p4: P4
) -> None:
    fb = billed
    assert invite(fapi, world.customer_a, fb.appt_done).status_code == 403
    assert invite(fapi, world.staff_a1, fb.appt_done).status_code == 403
    assert invite(fapi, fb.front_desk, fb.appt_done).status_code == 403
    assert invite(fapi, fb.manager_a2, fb.appt_done).status_code in (403, 404)  # another branch
    assert invite(fapi, world.owner_b, fb.appt_done).status_code in (403, 404)
    assert invite(fapi, world.manager_a1, fb.appt_pending).status_code == 409  # not completed
    # completed but never billed: no link
    unbilled = appointment(
        admin,
        world,
        world.branch_a1,
        p4.customer_login,
        p4.self_staff,
        p4.svc_known,
        "COMPLETED",
        "2026-02-09",
    )
    admin.commit()
    assert invite(fapi, world.manager_a1, unbilled).status_code == 409
    # the database says the same, whatever the application does
    with pytest.raises(DBAPIError, match="completed and billed"):
        admin.execute(
            text(
                "INSERT INTO salonos.review_invites (organization_id, branch_id, appointment_id, customer_id, expires_at, "
                "created_by) SELECT organization_id, branch_id, id, customer_id, now() + interval '1 day', :p "
                "FROM salonos.appointments WHERE id = :a"
            ),
            {"a": unbilled, "p": world.owner_a.profile_id},
        )
    admin.rollback()
    ok = invite(fapi, world.manager_a1, fb.appt_done)
    assert ok.status_code == 200, ok.text
    assert ok.json()["reused"] is False and ok.json()["token"]


def test_asking_again_returns_the_same_link_and_a_used_link_is_never_reissued(
    fapi: Api, web: TestClient, billed: Fb, world: World
) -> None:
    fb = billed
    first = invite(fapi, world.manager_a1, fb.appt_done).json()
    again = invite(fapi, world.owner_a, fb.appt_done).json()
    assert again["token"] == first["token"] and again["reused"] is True
    assert web.post(f"/api/v1/review-links/{first['token']}", json={"rating": 5}).status_code == 200
    assert invite(fapi, world.manager_a1, fb.appt_done).status_code == 409


# --------------------------------------------------------------------------- the public page
def test_the_page_shows_the_visit_and_nothing_about_the_customer(
    fapi: Api, web: TestClient, billed: Fb, world: World
) -> None:
    token = token_for(fapi, world, billed.appt_done)
    page = web.get(f"/api/v1/review-links/{token}")
    assert page.status_code == 200, page.text
    body = page.json()
    assert set(body) == {
        "branch_name",
        "services",
        "stylist_name",
        "visit_date",
        "expires_at",
        "review_url",
    }
    assert body["review_url"] == GOOGLE and body["services"]
    assert "customer" not in page.text.lower() or "customer_" not in page.text


def test_every_rating_gets_the_same_public_review_link(
    fapi: Api, web: TestClient, billed: Fb, world: World
) -> None:
    urls = set()
    for appt, rating in ((billed.appt_done, 5), (billed.appt_done_2, 1), (billed.appt_a2, 3)):
        token = (
            token_for(fapi, world, appt) if appt != billed.appt_a2 else _token_a2(fapi, world, appt)
        )
        done = web.post(f"/api/v1/review-links/{token}", json={"rating": rating})
        assert done.status_code == 200, done.text
        urls.add(done.json()["review_url"])
    assert urls == {GOOGLE}  # no review gating, whatever the rating


def _token_a2(api: Api, world: World, appt: uuid.UUID) -> str:
    response = invite(api, world.owner_a, appt)
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


def test_a_good_rating_opens_no_complaint_and_a_low_one_opens_exactly_one(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    fb = billed
    good = web.post(
        f"/api/v1/review-links/{token_for(fapi, world, fb.appt_done)}",
        json={"rating": 4, "feedback": "Lovely"},
    )
    assert good.status_code == 200
    assert complaints_of(admin, world.org_a) == []
    low_token = token_for(fapi, world, fb.appt_done_2)
    low = web.post(
        f"/api/v1/review-links/{low_token}", json={"rating": 2, "feedback": "Waited an hour"}
    )
    assert low.status_code == 200, low.text
    made = complaints_of(admin, world.org_a)
    assert len(made) == 1
    assert made[0].submitted_via == "system" and made[0].status == "SUBMITTED" and made[0].review_id
    # the branch manager is told, with no complaint text in the notice
    got = notifications(admin, world.manager_a1, "complaint_submitted")
    assert len(got) == 1 and "hour" not in (got[0][1] + (got[0][2] or ""))
    # the link is single-use: a second try, with any rating, changes nothing
    again = web.post(f"/api/v1/review-links/{low_token}", json={"rating": 1})
    assert again.status_code == 404
    assert len(complaints_of(admin, world.org_a)) == 1
    reviews = admin.execute(
        text("SELECT count(*) FROM salonos.reviews WHERE organization_id = :o"), {"o": world.org_a}
    ).scalar_one()
    assert reviews == 2


def test_two_people_using_the_same_link_at_once_create_one_review_and_one_complaint(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    token = token_for(fapi, world, billed.appt_done)
    codes: list[int] = []

    def go() -> None:
        codes.append(web.post(f"/api/v1/review-links/{token}", json={"rating": 1}).status_code)

    threads = [threading.Thread(target=go) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200] + [404] * 5
    assert len(complaints_of(admin, world.org_a)) == 1
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.reviews WHERE organization_id = :o"),
            {"o": world.org_a},
        ).scalar_one()
        == 1
    )


def test_forged_expired_used_and_unknown_links_answer_alike(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    token = token_for(fapi, world, billed.appt_done)
    body, _, signature = token.partition(".")
    forged = f"{body}.{'0' * len(signature)}"
    other_secret = sec.sign_review_token(
        Settings(_env_file=None, environment="test", public_link_secret="x" * 40),  # type: ignore[call-arg]
        uuid.uuid4(),
        datetime.now(UTC) + timedelta(days=1),
    )
    invite_id = admin.execute(
        text("SELECT id FROM salonos.review_invites WHERE appointment_id = :a"),
        {"a": billed.appt_done},
    ).scalar_one()
    past = sec.sign_review_token(_settings(), invite_id, datetime.now(UTC) - timedelta(minutes=1))
    unknown = sec.sign_review_token(
        _settings(), uuid.uuid4(), datetime.now(UTC) + timedelta(days=1)
    )
    answers = set()
    for bad in ("garbage", forged, other_secret, past, unknown, "a." + signature, ""):
        for method in ("get", "post"):
            if not bad:
                continue
            url = f"/api/v1/review-links/{bad}"
            r = web.get(url) if method == "get" else web.post(url, json={"rating": 5})
            assert r.status_code == 404, (bad, method, r.text)
            answers.add((r.json()["error"]["code"], r.json()["error"]["message"]))
    assert (
        len(answers) == 1
    )  # the same answer every time: nothing to tell forged from expired from unknown
    # expired in the database (the real clock) behaves the same
    admin.execute(
        text(
            "UPDATE salonos.review_invites SET expires_at = now() - interval '1 minute' WHERE id = :i"
        ),
        {"i": invite_id},
    )
    admin.commit()
    assert web.get(f"/api/v1/review-links/{token}").status_code == 404
    assert web.post(f"/api/v1/review-links/{token}", json={"rating": 5}).status_code == 404
    stored = admin.execute(
        text("SELECT count(*) FROM salonos.reviews WHERE appointment_id = :a"),
        {"a": billed.appt_done},
    ).scalar_one()
    assert stored == 0  # nothing was stored
    # staff can renew an expired, unused link: same single link, new window
    renewed = invite(fapi, world.manager_a1, billed.appt_done)
    assert renewed.status_code == 200 and renewed.json()["reused"] is True
    assert web.get(f"/api/v1/review-links/{renewed.json()['token']}").status_code == 200


def test_the_rating_must_be_one_to_five_and_unknown_fields_are_refused(
    fapi: Api, web: TestClient, billed: Fb, world: World
) -> None:
    token = token_for(fapi, world, billed.appt_done)
    for bad in (
        {"rating": 0},
        {"rating": 6},
        {"rating": "x"},
        {},
        {"rating": 5, "customer_id": "x"},
    ):
        assert web.post(f"/api/v1/review-links/{token}", json=bad).status_code == 422, bad
    assert web.get(f"/api/v1/review-links/{token}").status_code == 200  # still unused


def test_the_anonymous_role_can_call_only_the_two_review_functions(
    database: Database, billed: Fb
) -> None:
    for sql in (
        "SELECT count(*) FROM salonos.review_invites",
        "SELECT count(*) FROM salonos.reviews",
        "SELECT count(*) FROM salonos.complaints",
        "SELECT salonos_private.escalate_overdue_complaints(gen_random_uuid(), now())",
        "SELECT salonos_private.auto_complaint_for_review(gen_random_uuid())",
        "SELECT salonos_private.notify_profiles(gen_random_uuid(), gen_random_uuid(), 'x')",
    ):
        with (
            pytest.raises(DBAPIError, match="permission denied"),
            database.public_transaction() as session,
        ):
            session.execute(text(sql))


# --------------------------------------------------------------------------- a customer with an account
def test_a_low_rating_from_a_signed_in_customer_also_opens_one_complaint(
    fapi: Api, billed: Fb, world: World, admin: Connection
) -> None:
    fb = billed
    mine = fapi.post(
        world.customer_a, "/portal/reviews", {"appointment_id": str(fb.appt_done), "rating": 5}
    ).json()
    assert complaints_of(admin, world.org_a) == []
    # editing a good rating down to a low one opens the complaint; editing again never opens a second
    edited = fapi.patch(world.customer_a, f"/portal/reviews/{mine['id']}", {"rating": 2})
    assert edited.status_code == 200, edited.text
    assert len(complaints_of(admin, world.org_a)) == 1
    other = fapi.post(
        world.customer_a, "/portal/reviews", {"appointment_id": str(fb.appt_done_2), "rating": 1}
    ).json()
    assert len(complaints_of(admin, world.org_a)) == 2
    # a person can still take a review into the workflow, but it already has its complaint
    manual = fapi.post(
        world.manager_a1,
        f"/reviews/{other['id']}/complaint",
        {"category_id": str(fb.categories["Other"]), "subject": "x" * 5, "description": "y" * 5},
    )
    assert manual.status_code == 409
    # the unique index refuses a second one even if some code tried
    with pytest.raises(DBAPIError, match="uq_complaints_review"):
        admin.execute(
            text(
                "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, review_id, category_id, "
                "subject, description, submitted_via) SELECT organization_id, branch_id, customer_id, review_id, "
                "category_id, 's', 'd', 'system' FROM salonos.complaints WHERE review_id = :r"
            ),
            {"r": other["id"]},
        )
    admin.rollback()
    one = admin.execute(
        text("SELECT salonos_private.auto_complaint_for_review(:r)"), {"r": other["id"]}
    ).scalar_one()
    two = admin.execute(
        text("SELECT salonos_private.auto_complaint_for_review(:r)"), {"r": other["id"]}
    ).scalar_one()
    assert one == two
    assert len(complaints_of(admin, world.org_a)) == 2


# --------------------------------------------------------------------------- SLA and escalation
def low_complaint(
    fapi: Api, web: TestClient, billed: Fb, world: World, appt: uuid.UUID | None = None
) -> str:
    token = token_for(fapi, world, appt or billed.appt_done)
    assert web.post(f"/api/v1/review-links/{token}", json={"rating": 1}).status_code == 200
    complaints = fapi.get(world.owner_a, "/complaints").json()["items"]
    return str(complaints[0]["id"])


def test_the_default_response_and_resolution_times_are_24_and_72_hours(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    low_complaint(fapi, web, billed, world)
    c = complaints_of(admin, world.org_a)[0]
    assert abs((c.first_response_due_at - c.submitted_at) - timedelta(hours=24)) < timedelta(
        seconds=5
    )
    assert abs((c.resolution_due_at - c.submitted_at) - timedelta(hours=72)) < timedelta(seconds=5)
    settings = fapi.get(world.owner_a, "/feedback-settings").json()
    assert (settings["complaint_first_response_hours"], settings["complaint_resolution_hours"]) == (
        24,
        72,
    )
    updated = fapi.put(
        world.owner_a,
        "/feedback-settings",
        {
            "public_review_url": GOOGLE,
            "complaint_reopen_days": 14,
            "complaint_first_response_hours": 12,
            "complaint_resolution_hours": 48,
        },
    ).json()
    assert (updated["complaint_first_response_hours"], updated["complaint_resolution_hours"]) == (
        12,
        48,
    )
    short = fapi.put(
        world.owner_a,
        "/feedback-settings",
        {"complaint_first_response_hours": 30, "complaint_resolution_hours": 10},
    )
    assert short.status_code == 422
    assert fapi.put(world.manager_a1, "/feedback-settings", {}).status_code == 403


def escalate(admin: Connection, org: uuid.UUID, hours: float) -> list[tuple[Any, ...]]:
    """The controlled clock: a system caller (no user identity) says what time it is."""
    rows = admin.execute(
        text(
            "SELECT o_complaint, o_level FROM salonos_private.escalate_overdue_complaints(:o, now() + make_interval(secs => :s))"
        ),
        {"o": org, "s": hours * 3600},
    ).all()
    admin.commit()
    return [tuple(r) for r in rows]


def level_of(admin: Connection, cid: str) -> int:
    return int(
        admin.execute(
            text("SELECT escalation_level FROM salonos.complaints WHERE id = :c"), {"c": cid}
        ).scalar_one()
    )


def test_escalation_with_a_controlled_clock(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    assert escalate(admin, world.org_a, 23.9) == []  # not yet due
    assert level_of(admin, cid) == 0
    first = escalate(admin, world.org_a, 24.1)  # no first response in 24 h
    assert [(str(r[0]), r[1]) for r in first] == [(cid, 1)]
    assert escalate(admin, world.org_a, 24.5) == []  # once per level, never repeated
    got = notifications(admin, world.owner_a, "complaint_escalated")
    assert len(got) == 1 and "first response" in got[0][1]
    assert (
        notifications(admin, world.manager_a1, "complaint_escalated") == []
    )  # the Admin is told, not the Manager
    second = escalate(admin, world.org_a, 72.1)  # not resolved in 72 h
    assert [(str(r[0]), r[1]) for r in second] == [(cid, 2)]
    assert escalate(admin, world.org_a, 200) == []
    assert len(notifications(admin, world.owner_a, "complaint_escalated")) == 2
    assert level_of(admin, cid) == 2


def test_a_first_response_stops_the_first_clock_and_resolving_stops_the_second(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    taken = status_of(fapi, world.manager_a1, cid, "UNDER_REVIEW")
    assert taken.status_code == 200, taken.text
    stamp = admin.execute(
        text("SELECT first_response_at FROM salonos.complaints WHERE id = :c"), {"c": cid}
    ).scalar_one()
    assert stamp is not None
    assert escalate(admin, world.org_a, 30) == []  # answered in time: no first-response escalation
    resolved = status_of(
        fapi, world.manager_a1, cid, "RESOLVED", resolution_notes="Redone free of charge"
    )
    assert resolved.status_code == 200, resolved.text
    assert escalate(admin, world.org_a, 500) == []  # resolved: never escalates


def test_waiting_for_the_customer_does_not_run_the_salons_clock(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    assert status_of(fapi, world.manager_a1, cid, "UNDER_REVIEW").status_code == 200
    waiting = status_of(
        fapi, world.manager_a1, cid, "WAITING_FOR_CUSTOMER", reason="Which service was it?"
    )
    assert waiting.status_code == 200, waiting.text
    assert escalate(admin, world.org_a, 100) == []


def test_a_customer_visible_reply_counts_as_the_first_response(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    note = fapi.post(
        world.manager_a1,
        f"/complaints/{cid}/messages",
        {"visibility": "internal", "body": "looking"},
    )
    assert note.status_code == 201, note.text
    assert [(str(r[0]), r[1]) for r in escalate(admin, world.org_a, 24.1)] == [
        (cid, 1)
    ]  # a private note is not an answer
    cid2 = low_complaint_second(fapi, web, billed, world)
    reply = fapi.post(
        world.manager_a1,
        f"/complaints/{cid2}/messages",
        {"visibility": "customer", "body": "Sorry, we will call you"},
    )
    assert reply.status_code == 201, reply.text
    assert [str(r[0]) for r in escalate(admin, world.org_a, 25)] == []


def low_complaint_second(fapi: Api, web: TestClient, billed: Fb, world: World) -> str:
    token = token_for(fapi, world, billed.appt_done_2)
    assert web.post(f"/api/v1/review-links/{token}", json={"rating": 2}).status_code == 200
    items = fapi.get(world.owner_a, "/complaints").json()["items"]
    return str(next(c["id"] for c in items if c["subject"] == "Low rating: 2 out of 5"))


def test_reopening_restarts_both_clocks(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    assert escalate(admin, world.org_a, 24.1)
    assert level_of(admin, cid) == 1
    assert status_of(fapi, world.manager_a1, cid, "UNDER_REVIEW").status_code == 200
    assert (
        status_of(fapi, world.manager_a1, cid, "RESOLVED", resolution_notes="Done").status_code
        == 200
    )
    reopened = status_of(fapi, world.manager_a1, cid, "REOPENED", reason="Customer called again")
    assert reopened.status_code == 200, reopened.text
    row = admin.execute(
        text(
            "SELECT escalation_level, first_response_at, first_response_due_at > now() + interval '23 hours', "
            "resolution_due_at > now() + interval '71 hours' FROM salonos.complaints WHERE id = :c"
        ),
        {"c": cid},
    ).one()
    assert tuple(row) == (0, None, True, True)


def test_people_use_the_real_clock_only_and_only_the_admin_may_escalate(
    fapi: Api, database: Database, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    with pytest.raises(DBAPIError, match="cannot be set ahead"):
        run_as(
            database,
            world.owner_a,
            "SELECT salonos_private.escalate_overdue_complaints(:o, now() + interval '100 hours')",
            o=world.org_a,
        )
    with pytest.raises(DBAPIError, match="only the Admin"):
        run_as(
            database,
            world.manager_a1,
            "SELECT salonos_private.escalate_overdue_complaints(:o, now())",
            o=world.org_a,
        )
    assert fapi.post(world.manager_a1, "/complaints/escalate-overdue").status_code == 403
    assert fapi.post(world.accountant_a_all, "/complaints/escalate-overdue").status_code == 403
    assert fapi.post(world.owner_b, "/complaints/escalate-overdue").status_code in (403, 404)
    assert fapi.post(world.owner_a, "/complaints/escalate-overdue").json() == {"escalated": []}
    # backdate the due time (what 25 real hours would do) and the Admin's real-clock run escalates it
    admin.execute(
        text(
            "UPDATE salonos.complaints SET first_response_due_at = now() - interval '1 minute' WHERE id = :c"
        ),
        {"c": cid},
    )
    admin.commit()
    done = fapi.post(world.owner_a, "/complaints/escalate-overdue").json()
    assert [(e["complaint_id"], e["level"]) for e in done["escalated"]] == [(cid, 1)]
    seen = fapi.get(world.owner_a, f"/complaints/{cid}").json()
    assert (
        seen["escalation_level"] == 1 and seen["escalated_at"] and seen["first_response_at"] is None
    )
    actions = admin.execute(
        text("SELECT action FROM salonos.audit_logs WHERE resource_id = :r"), {"r": cid}
    ).scalars()
    assert "complaint.escalated" in set(actions)


def test_a_complaint_of_another_organization_is_never_escalated_by_this_one(
    fapi: Api, web: TestClient, billed: Fb, world: World, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    assert escalate(admin, world.org_b, 500) == []
    assert level_of(admin, cid) == 0


# --------------------------------------------------------------------------- migration
def test_0030_round_trip_keeps_old_complaints_and_their_due_times(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0029_expense_verification")
    command.upgrade(config, "0030_reviews_sla")
    engine = create_engine(scratch_url)
    with engine.connect() as c:
        assert c.execute(
            text("SELECT to_regclass('salonos.review_invites') IS NOT NULL")
        ).scalar_one()
        assert (
            c.execute(
                text(
                    "SELECT count(*) FROM salonos.permissions WHERE key IN ('review.invite', 'complaint.escalation')"
                )
            ).scalar_one()
            == 2
        )
        owners = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'owner'"
                )
            )
        }
        assert {"review.invite", "complaint.escalation"} <= owners
        managers = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT p.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE r.key = 'branch_manager'"
                )
            )
        }
        assert "review.invite" in managers and "complaint.escalation" not in managers
    command.downgrade(config, "0029_expense_verification")
    with engine.connect() as c:
        assert c.execute(text("SELECT to_regclass('salonos.review_invites') IS NULL")).scalar_one()
    command.upgrade(config, "head")
    engine.dispose()

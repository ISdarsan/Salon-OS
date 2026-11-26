"""Stage 4: anonymous public booking. Flow, safeguards, abuse and concurrency.

All people, phone numbers and salons here are synthetic. The fake provider keeps codes in memory so the tests can read
what a real customer would have received; nothing is ever sent anywhere."""

import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.api.deps import get_verifier
from app.core.config import Settings, get_settings
from app.db.session import Database, get_database
from app.main import create_app
from app.schemas.public import PublicBookingCreate
from app.schemas.scheduling import ServiceItem
from app.services import public_booking as svc
from app.services.appointment_service import pending_expiry
from app.services.notification_provider import (
    FakeProvider,
    fake_provider,
    get_provider,
    process_outbox,
)
from tests.helpers import World, make_verifier
from tests.phase4_helpers import P4, TZ_NAME, ready_a1  # noqa: F401

PHONE = "+14155550101"
OTHER_PHONE = "+14155550102"
ZONE = ZoneInfo(TZ_NAME)


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "test",
        "public_booking_enabled": True,
        "public_otp_cooldown_seconds": 0,
        "public_otp_phone_per_hour": 50,
        "public_otp_ip_per_hour": 500,
        "rate_limit_trusted_proxy_hops": 1,  # tests choose the client address through X-Forwarded-For
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


@pytest.fixture
def provider() -> Iterator[FakeProvider]:
    fake = fake_provider()
    fake.reset()
    yield fake
    fake.reset()


@pytest.fixture
def salon(admin: Connection, world: World, p4: P4, ready_a1: None) -> dict[str, Any]:  # noqa: F811
    """Branch A1 is ready; two named stylists work 10:00-18:00 every day."""
    admin.execute(
        text("UPDATE salonos.staff_members SET display_name = :n WHERE id = :i"),
        {"n": "Asha", "i": p4.stylist1},
    )
    admin.execute(
        text("UPDATE salonos.staff_members SET display_name = :n WHERE id = :i"),
        {"n": "Bina", "i": p4.stylist2},
    )
    for stylist in (p4.stylist1, p4.stylist2):
        for weekday in range(1, 8):
            admin.execute(
                text(
                    "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, "
                    "start_time, end_time, effective_from) VALUES (:o, :s, :b, :w, '10:00', '18:00', '2020-01-01')"
                ),
                {"o": world.org_a, "s": stylist, "b": world.branch_a1, "w": weekday},
            )
    admin.commit()
    slug = admin.execute(
        text("SELECT slug FROM salonos.organizations WHERE id = :o"), {"o": world.org_a}
    ).scalar_one()
    day = (datetime.now(ZONE) + timedelta(days=3)).date()
    return {"slug": slug, "day": day}


@pytest.fixture
def web(
    database: Database, salon: dict[str, Any], provider: FakeProvider, keys: Any
) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_verifier] = lambda: make_verifier(keys)
    app.dependency_overrides[get_settings] = lambda: _settings()
    with TestClient(app) as test_client:
        yield test_client


def _url(salon: dict[str, Any], path: str) -> str:
    return f"/api/v1/public/{salon['slug']}{path}"


def _slots(
    web: TestClient, salon: dict[str, Any], world: World, p4: P4, stylist: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"date": salon["day"].isoformat(), "service": str(p4.svc_known)}
    if stylist:
        params["stylist_id"] = str(stylist)
    response = web.get(_url(salon, f"/branches/{world.branch_a1}/slots"), params=params)
    assert response.status_code == 200, response.text
    return list(response.json()["slots"])


def _verify(web: TestClient, salon: dict[str, Any], provider: FakeProvider, phone: str) -> str:
    issued = web.post(_url(salon, "/otp/request"), json={"phone": phone})
    assert issued.status_code == 202, issued.text
    verification = issued.json()["verification_id"]
    checked = web.post(
        _url(salon, "/otp/verify"),
        json={"phone": phone, "verification_id": verification, "code": provider.last_code(phone)},
    )
    assert checked.status_code == 200, checked.text
    return str(verification)


def _book(
    web: TestClient,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    verification: str,
    start: str,
    *,
    phone: str = PHONE,
    stylist: uuid.UUID | None = None,
    name: str = "Test Customer",
) -> Any:
    return web.post(
        _url(salon, "/bookings"),
        json={
            "branch_id": str(world.branch_a1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": start,
            "stylist_id": str(stylist) if stylist else None,
            "name": name,
            "phone": phone,
            "verification_id": verification,
        },
    )


# --------------------------------------------------------------------------- catalogue and slots
def test_public_booking_is_off_unless_enabled(database: Database, salon: dict[str, Any]) -> None:
    app = create_app()
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_settings] = lambda: _settings(public_booking_enabled=False)
    with TestClient(app) as off:
        assert off.get(_url(salon, "/branches")).status_code == 404


def test_catalogue_shows_only_what_a_booking_page_needs(
    web: TestClient, salon: dict[str, Any], world: World, p4: P4
) -> None:
    branches = web.get(_url(salon, "/branches")).json()
    assert [b["id"] for b in branches] == [str(world.branch_a1)]  # A2 is not ready
    assert set(branches[0]) == {"id", "name", "city", "address", "timezone"}

    services = web.get(_url(salon, f"/branches/{world.branch_a1}/services")).json()
    ids = {s["id"] for s in services}
    assert str(p4.svc_known) in ids
    assert str(p4.svc_unknown) not in ids  # no duration, so not bookable online

    stylists = web.get(_url(salon, f"/branches/{world.branch_a1}/stylists")).json()
    assert {"Asha", "Bina"} <= {s["name"] for s in stylists}
    assert all(set(s) == {"id", "name"} for s in stylists)  # no phone, e-mail, pay or login

    assert web.get(_url(salon, f"/branches/{world.branch_a2}/services")).status_code == 404
    assert web.get("/api/v1/public/no-such-salon/branches").status_code == 404


def test_slots_follow_the_rules_of_the_master_prompt(
    web: TestClient, salon: dict[str, Any], world: World, p4: P4
) -> None:
    slots = _slots(web, salon, world, p4)
    starts = [datetime.fromisoformat(s["starts_at"]).astimezone(ZONE) for s in slots]
    assert starts, "a working day should offer slots"
    assert all(s.minute % 15 == 0 and s.second == 0 for s in starts)  # 15 minute step
    assert (starts[0].hour, starts[0].minute) == (10, 0) and (
        starts[-1].hour,
        starts[-1].minute,
    ) == (17, 0)  # the last 60 minute slot ends exactly at closing time
    assert set(slots[0]["stylist_ids"]) == {str(p4.stylist1), str(p4.stylist2)}
    only = _slots(web, salon, world, p4, p4.stylist2)
    assert all(s["stylist_ids"] == [str(p4.stylist2)] for s in only)

    # today: nothing earlier than one hour from now
    today = datetime.now(ZONE).date()
    near = web.get(
        _url(salon, f"/branches/{world.branch_a1}/slots"),
        params={"date": today.isoformat(), "service": str(p4.svc_known)},
    ).json()["slots"]
    earliest = datetime.now(UTC) + timedelta(hours=1)
    assert all(datetime.fromisoformat(s["starts_at"]) >= earliest for s in near)
    # beyond 30 days: nothing
    far = (datetime.now(ZONE) + timedelta(days=45)).date()
    assert (
        web.get(
            _url(salon, f"/branches/{world.branch_a1}/slots"),
            params={"date": far.isoformat(), "service": str(p4.svc_known)},
        ).json()["slots"]
        == []
    )


# --------------------------------------------------------------------------- the whole flow
def test_full_flow_holds_the_slot_and_the_manage_link_works(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    slots = _slots(web, salon, world, p4)
    start = slots[8]["starts_at"]
    verification = _verify(web, salon, provider, PHONE)
    created = _book(web, salon, world, p4, verification, start, stylist=p4.stylist1)
    assert created.status_code == 201, created.text
    booking = created.json()
    assert booking["status"] == "PENDING" and booking["stylist_name"] == "Asha"
    assert "code" not in created.text.lower() or "verification" in created.text.lower()

    # PENDING holds its slot: Asha is gone for that start, Bina is not
    after = {s["starts_at"]: s["stylist_ids"] for s in _slots(web, salon, world, p4)}
    assert str(p4.stylist1) not in after.get(start, [])
    assert str(p4.stylist2) in after[start]

    row = admin.execute(
        text(
            "SELECT status, source, staff_id, requested_staff_id, expires_at, starts_at FROM salonos.appointments "
            "WHERE customer_id IN (SELECT id FROM salonos.customers WHERE phone_e164 = :p)"
        ),
        {"p": PHONE},
    ).one()
    assert row.status == "PENDING" and row.source == "customer" and row.staff_id == p4.stylist1
    assert row.expires_at <= row.starts_at - timedelta(
        hours=1
    )  # 12h hold, capped one hour before the start
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.customer_branch_links WHERE branch_id = :b AND customer_id IN "
                "(SELECT id FROM salonos.customers WHERE phone_e164 = :p)"
            ),
            {"b": world.branch_a1, "p": PHONE},
        ).scalar_one()
        == 1
    )
    # the salon is told, and the customer's message waits in the outbox (nothing is delivered by the database)
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.notifications WHERE kind = 'booking_requested' "
                "AND recipient_profile_id = :u"
            ),
            {"u": p4.reception.profile_id},
        ).scalar_one()
        == 1
    )
    token = booking["manage_token"]
    assert (
        admin.execute(
            text(
                "SELECT payload ->> 'manage_token' FROM salonos.notification_outbox WHERE kind = 'booking_requested' "
                "AND recipient_phone = :p"
            ),
            {"p": PHONE},
        ).scalar_one()
        == token
    )
    database = web.app.dependency_overrides[get_database]()
    assert process_outbox(database, provider) >= 1
    assert any(m.phone == PHONE and m.kind == "booking_requested" for m in provider.messages)

    # manage link: view, ask for a change, cancel
    link = f"/api/v1/booking-links/{token}"
    view = web.get(link).json()
    assert (
        view["status"] == "PENDING"
        and view["can_cancel"] is True
        and view["stylist_name"] == "Asha"
    )
    assert set(view) == {
        "status",
        "starts_at",
        "ends_at",
        "expires_at",
        "branch_name",
        "timezone",
        "stylist_name",
        "services",
        "can_cancel",
    }
    assert (
        web.post(
            f"{link}/change-request", json={"message": "Could we go an hour later?"}
        ).status_code
        == 200
    )
    assert web.post(f"{link}/cancel").status_code == 200
    assert web.get(link).json()["status"] == "CANCELLED"
    assert web.post(f"{link}/cancel").status_code == 409  # already closed
    freed = {s["starts_at"]: s["stylist_ids"] for s in _slots(web, salon, world, p4)}
    assert str(p4.stylist1) in freed[start]  # cancelling released the slot


def test_the_customer_identity_is_the_phone_number_across_branches(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    slots = _slots(web, salon, world, p4)
    first = _verify(web, salon, provider, PHONE)
    assert (
        _book(web, salon, world, p4, first, slots[0]["starts_at"], stylist=p4.stylist1).status_code
        == 201
    )
    second = _verify(web, salon, provider, PHONE)
    assert (
        _book(
            web,
            salon,
            world,
            p4,
            second,
            slots[12]["starts_at"],
            stylist=p4.stylist1,
            name="A Different Spelling",
        ).status_code
        == 201
    )
    customers = admin.execute(
        text(
            "SELECT full_name, identity_conflict FROM salonos.customers "
            "WHERE phone_e164 = :p AND organization_id = :o"
        ),
        {"p": PHONE, "o": world.org_a},
    ).all()
    assert (
        len(customers) == 1 and customers[0].identity_conflict is False
    )  # one person, never duplicated


def test_existing_records_with_one_number_are_flagged_not_merged(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    for name in ("Older Record One", "Older Record Two"):
        admin.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, '+1 (415) 555-0199')"
            ),
            {"o": world.org_a, "n": name},
        )
    admin.commit()
    phone = "+14155550199"
    slots = _slots(web, salon, world, p4)
    verification = _verify(web, salon, provider, phone)
    assert (
        _book(web, salon, world, p4, verification, slots[2]["starts_at"], phone=phone).status_code
        == 201
    )
    rows = admin.execute(
        text(
            "SELECT full_name, identity_conflict FROM salonos.customers "
            "WHERE phone_e164 = :p AND organization_id = :o ORDER BY full_name"
        ),
        {"p": phone, "o": world.org_a},
    ).all()
    assert [r.full_name for r in rows] == [
        "Older Record One",
        "Older Record Two",
    ]  # not merged, none created
    assert all(r.identity_conflict for r in rows)


# --------------------------------------------------------------------------- one-time codes and abuse
def test_a_booking_needs_a_verified_phone_that_matches(
    web: TestClient, salon: dict[str, Any], world: World, p4: P4, provider: FakeProvider
) -> None:
    start = _slots(web, salon, world, p4)[3]["starts_at"]
    unverified = web.post(_url(salon, "/otp/request"), json={"phone": PHONE}).json()[
        "verification_id"
    ]
    assert (
        _book(web, salon, world, p4, unverified, start).status_code == 400
    )  # issued, never checked
    assert _book(web, salon, world, p4, str(uuid.uuid4()), start).status_code == 400  # unknown id
    verified = _verify(web, salon, provider, PHONE)
    assert (
        _book(web, salon, world, p4, verified, start, phone=OTHER_PHONE).status_code == 400
    )  # other number
    assert _book(web, salon, world, p4, verified, start).status_code == 201
    assert _book(web, salon, world, p4, verified, start).status_code == 400  # single use


def test_five_wrong_codes_lock_the_challenge_even_for_the_right_code(
    web: TestClient, salon: dict[str, Any], provider: FakeProvider
) -> None:
    issued = web.post(_url(salon, "/otp/request"), json={"phone": PHONE}).json()
    good = provider.last_code(PHONE)
    wrong = "000000" if good != "000000" else "111111"
    for _ in range(5):
        bad = web.post(
            _url(salon, "/otp/verify"),
            json={"phone": PHONE, "verification_id": issued["verification_id"], "code": wrong},
        )
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_code"
    late = web.post(
        _url(salon, "/otp/verify"),
        json={"phone": PHONE, "verification_id": issued["verification_id"], "code": good},
    )
    assert late.status_code == 400  # locked: the right code no longer works


def test_an_expired_code_does_not_verify_and_a_resend_replaces_the_old_one(
    web: TestClient, admin: Connection, salon: dict[str, Any], provider: FakeProvider
) -> None:
    first = web.post(_url(salon, "/otp/request"), json={"phone": PHONE}).json()
    first_code = provider.last_code(PHONE)
    second = web.post(_url(salon, "/otp/request"), json={"phone": PHONE}).json()
    stale = web.post(
        _url(salon, "/otp/verify"),
        json={"phone": PHONE, "verification_id": first["verification_id"], "code": first_code},
    )
    assert stale.status_code == 400  # replaced by the resend
    admin.execute(
        text(
            "UPDATE salonos.otp_challenges SET expires_at = now() - interval '1 second' WHERE id = :i"
        ),
        {"i": second["verification_id"]},
    )
    admin.commit()
    expired = web.post(
        _url(salon, "/otp/verify"),
        json={
            "phone": PHONE,
            "verification_id": second["verification_id"],
            "code": provider.last_code(PHONE),
        },
    )
    assert expired.status_code == 400 and expired.json()["error"]["code"] == "invalid_code"


def test_codes_are_hashed_never_stored_returned_or_logged(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    provider: FakeProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    response = web.post(_url(salon, "/otp/request"), json={"phone": PHONE})
    code = provider.last_code(PHONE)
    assert len(code) == 6 and code.isdigit()
    assert code not in response.text
    stored = admin.execute(
        text(
            "SELECT code_hash FROM salonos.otp_challenges WHERE phone_e164 = :p "
            "ORDER BY created_at DESC LIMIT 1"
        ),
        {"p": PHONE},
    ).scalar_one()
    assert code not in stored and len(stored) == 64
    assert f" {code}" not in caplog.text and PHONE not in caplog.text
    assert code not in str(
        admin.execute(text("SELECT payload FROM salonos.notification_outbox")).all()
    )


def test_requests_for_known_and_unknown_numbers_look_identical(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, 'Known Person', :p)"
        ),
        {"o": world.org_a, "p": OTHER_PHONE},
    )
    admin.commit()
    known = web.post(_url(salon, "/otp/request"), json={"phone": OTHER_PHONE})
    unknown = web.post(_url(salon, "/otp/request"), json={"phone": "+14155550177"})
    assert known.status_code == unknown.status_code == 202
    assert set(known.json()) == set(unknown.json())
    wrong_known = web.post(
        _url(salon, "/otp/verify"),
        json={
            "phone": OTHER_PHONE,
            "verification_id": known.json()["verification_id"],
            "code": "123456",
        },
    )
    wrong_unknown = web.post(
        _url(salon, "/otp/verify"),
        json={"phone": "+14155550177", "verification_id": str(uuid.uuid4()), "code": "123456"},
    )
    assert wrong_known.status_code == wrong_unknown.status_code == 400
    assert wrong_known.json()["error"]["message"] == wrong_unknown.json()["error"]["message"]
    # a number written without a country code is refused for everyone alike
    assert web.post(_url(salon, "/otp/request"), json={"phone": "4155550123"}).status_code == 422


def test_resend_cooldown_and_per_phone_and_per_address_limits(
    database: Database, salon: dict[str, Any], provider: FakeProvider
) -> None:
    app = create_app()
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_settings] = lambda: _settings(
        public_otp_cooldown_seconds=30, public_otp_phone_per_hour=3, public_otp_ip_per_hour=4
    )
    with TestClient(app) as limited:
        ask = lambda phone, ip="198.51.100.1": limited.post(  # noqa: E731
            _url(salon, "/otp/request"), json={"phone": phone}, headers={"X-Forwarded-For": ip}
        )
        assert ask("+14155550201").status_code == 202
        assert ask("+14155550201").status_code == 429  # cooldown: resend too soon
        assert "retry-after" in {k.lower() for k in ask("+14155550201").headers}
        # per address: four codes an hour, whatever the numbers
        assert [ask(f"+1415555030{i}").status_code for i in range(3)] == [202, 202, 202]
        assert ask("+14155550304").status_code == 429
        assert (
            ask("+14155550305", ip="198.51.100.2").status_code == 202
        )  # another address is unaffected


def test_per_phone_hourly_limit(
    database: Database, admin: Connection, salon: dict[str, Any]
) -> None:
    settings = _settings(public_otp_phone_per_hour=2)
    outcomes = []
    for _ in range(4):
        with database.public_transaction() as session:
            try:
                svc.issue_code(session, settings, "+14155550401", "203.0.113.9")
                outcomes.append("ok")
            except Exception as error:  # noqa: BLE001
                outcomes.append(type(error).__name__)
    assert outcomes == ["ok", "ok", "PublicRateLimitedError", "PublicRateLimitedError"]


def test_manage_links_that_are_forged_expired_or_malformed_all_answer_alike(
    web: TestClient, salon: dict[str, Any], world: World, p4: P4, provider: FakeProvider
) -> None:
    start = _slots(web, salon, world, p4)[5]["starts_at"]
    token = _book(web, salon, world, p4, _verify(web, salon, provider, PHONE), start).json()[
        "manage_token"
    ]
    body, _, signature = token.partition(".")
    forged = f"{body}.{'0' * len(signature)}"
    tampered = f"{body[:-2]}AA.{signature}"
    settings = _settings()
    from app.services import public_security as sec

    expired = sec.sign_manage_token(settings, uuid.uuid4(), datetime.now(UTC) - timedelta(hours=1))
    unknown = sec.sign_manage_token(settings, uuid.uuid4(), datetime.now(UTC) + timedelta(days=1))
    answers = set()
    for candidate in (forged, tampered, expired, unknown, "garbage", "a.b"):
        response = web.get(f"/api/v1/booking-links/{candidate}")
        assert response.status_code == 404
        answers.add(response.text.replace(response.json()["error"]["request_id"], ""))
    assert len(answers) == 1


# --------------------------------------------------------------------------- double booking
def _make_challenge(database: Database, settings: Settings, phone: str) -> uuid.UUID:
    provider = fake_provider()
    with database.public_transaction() as session:
        issued, normalised, code = svc.issue_code(session, settings, phone, "203.0.113.50")
    provider.send_code(normalised, code)
    with database.public_transaction() as session:
        verdict = svc.check_code(
            session, settings, phone, issued.verification_id, code, "203.0.113.50"
        )
    assert verdict == "ok"
    return issued.verification_id


def _race(
    racing: Database,
    settings: Settings,
    org: uuid.UUID,
    branch: uuid.UUID,
    service: uuid.UUID,
    start: datetime,
    stylist: uuid.UUID | None,
    people: int,
) -> list[str]:
    challenges = [
        (f"+1415555{5000 + i}", _make_challenge(racing, settings, f"+1415555{5000 + i}"))
        for i in range(people)
    ]
    barrier = threading.Barrier(people)
    results: list[str] = []
    lock = threading.Lock()

    def worker(phone: str, verification: uuid.UUID) -> None:
        data = PublicBookingCreate(
            branch_id=branch,
            services=[ServiceItem(service_id=service)],
            starts_at=start,
            stylist_id=stylist,
            name="Racer",
            phone=phone,
            verification_id=verification,
        )
        barrier.wait(timeout=30)
        try:
            with racing.public_transaction() as session:
                svc.create_request(session, settings, data, org, datetime.now(UTC))
            outcome = "booked"
        except Exception as error:  # noqa: BLE001
            outcome = type(error).__name__
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=c) for c in challenges]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)
    return results


@pytest.fixture
def racing(database: Database) -> Iterator[Database]:
    url = database.engine.url.render_as_string(hide_password=False)
    db = Database(url, app_role="salonos_app", pool_size=14, max_overflow=4)
    yield db
    db.dispose()


def test_concurrent_requests_for_one_stylist_and_slot_book_exactly_one(
    racing: Database,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    settings = _settings()
    with racing.public_transaction() as session:
        slots = svc.available_slots(
            session,
            world.org_a,
            world.branch_a1,
            salon["day"],
            [ServiceItem(service_id=p4.svc_known)],
            p4.stylist1,
            datetime.now(UTC),
        ).slots
    start = slots[4].starts_at
    results = _race(
        racing, settings, world.org_a, world.branch_a1, p4.svc_known, start, p4.stylist1, 8
    )
    assert results.count("booked") == 1, results
    assert set(results) - {"booked"} == {"PublicSlotTakenError"}
    taken = admin.execute(
        text(
            "SELECT count(*) FROM salonos.appointments WHERE staff_id = :s AND starts_at = :t AND status = 'PENDING'"
        ),
        {"s": p4.stylist1, "t": start},
    ).scalar_one()
    assert taken == 1


def test_any_available_spreads_across_stylists_and_never_exceeds_them(
    racing: Database,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    settings = _settings()
    with racing.public_transaction() as session:
        slots = svc.available_slots(
            session,
            world.org_a,
            world.branch_a1,
            salon["day"],
            [ServiceItem(service_id=p4.svc_known)],
            None,
            datetime.now(UTC),
        ).slots
    start = slots[6].starts_at
    assert len(slots[6].stylist_ids) == 2
    results = _race(racing, settings, world.org_a, world.branch_a1, p4.svc_known, start, None, 8)
    assert results.count("booked") == 2, results  # two stylists, two bookings, no more
    rows = (
        admin.execute(
            text(
                "SELECT staff_id FROM salonos.appointments WHERE starts_at = :t AND status = 'PENDING'"
            ),
            {"t": start},
        )
        .scalars()
        .all()
    )
    assert sorted(rows) == sorted([p4.stylist1, p4.stylist2])


# --------------------------------------------------------------------------- the anonymous database role
def _as_public(database: Database, sql: str, **params: Any) -> Any:
    with database.public_transaction() as session:
        return session.execute(text(sql), params).all()


def test_the_anonymous_role_cannot_read_or_write_any_table(
    database: Database, world: World
) -> None:
    for table in (
        "customers",
        "appointments",
        "user_profiles",
        "staff_members",
        "otp_challenges",
        "notification_outbox",
        "public_rate_events",
        "memberships",
        "audit_logs",
    ):
        with pytest.raises(DBAPIError) as error:
            _as_public(database, f"SELECT 1 FROM salonos.{table} LIMIT 1")
        assert "permission denied" in str(error.value).lower(), table
    with pytest.raises(DBAPIError):
        _as_public(database, "UPDATE salonos.appointments SET status = 'CANCELLED'")
    with pytest.raises(DBAPIError):
        _as_public(
            database,
            "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'x')",
            o=world.org_a,
        )


def test_the_anonymous_role_can_run_only_the_public_functions(
    database: Database, admin: Connection
) -> None:
    allowed = {
        row[0]
        for row in admin.execute(
            text(
                "SELECT p.proname FROM pg_proc p WHERE p.pronamespace = 'salonos_private'::regnamespace "
                "AND has_function_privilege('salonos_public', p.oid, 'EXECUTE')"
            )
        )
    }
    assert allowed and all(name.startswith("public_") for name in allowed), allowed
    assert (
        not {
            "has_permission",
            "expire_pending_bookings",
            "public_branch_ready",
            "public_notify_confirmers",
            "staff_busy_intervals",
            "auth_user_id",
        }
        & allowed
    )
    role = admin.execute(
        text(
            "SELECT rolcanlogin, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = 'salonos_public'"
        )
    ).one()
    assert tuple(role) == (False, False, False)
    for denied in (
        "SELECT salonos_private.has_permission(:o, NULL, 'x')",
        "SELECT salonos_private.expire_pending_bookings(now())",
        "SELECT salonos_private.public_branch_ready(:o, :o)",
    ):
        with pytest.raises(DBAPIError):
            _as_public(database, denied, o=uuid.uuid4())
    # no USAGE on the data schema at all
    with pytest.raises(DBAPIError):
        _as_public(database, "SELECT * FROM salonos.organizations")


def test_public_functions_reveal_nothing_about_customers_or_staff(
    database: Database, world: World, p4: P4, salon: dict[str, Any], admin: Connection
) -> None:
    admin.execute(
        text(
            "UPDATE salonos.staff_members SET phone = '+14155550999', email = 'private@example.test' WHERE id = :i"
        ),
        {"i": p4.stylist1},
    )
    admin.commit()
    with database.public_transaction() as session:
        everything = str(
            session.execute(
                text("SELECT * FROM salonos_private.public_stylists(:o, :b)"),
                {"o": world.org_a, "b": world.branch_a1},
            ).all()
        )
    assert "555" not in everything and "private@" not in everything


# --------------------------------------------------------------------------- expiry and the state machine
def test_pending_expiry_is_twelve_hours_or_one_hour_before_the_start() -> None:
    created = datetime(2031, 5, 5, 8, 0, tzinfo=UTC)
    assert pending_expiry(created, created + timedelta(days=3)) == created + timedelta(hours=12)
    assert pending_expiry(created, created + timedelta(hours=5)) == created + timedelta(hours=4)


def test_expiry_releases_the_slot_notifies_and_cannot_be_confirmed(
    web: TestClient,
    admin: Connection,
    database: Database,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
) -> None:
    start = _slots(web, salon, world, p4)[7]["starts_at"]
    created = _book(
        web, salon, world, p4, _verify(web, salon, provider, PHONE), start, stylist=p4.stylist1
    )
    assert created.status_code == 201
    appointment = admin.execute(
        text(
            "SELECT id, expires_at FROM salonos.appointments WHERE staff_id = :s AND starts_at = :t"
        ),
        {"s": p4.stylist1, "t": start},
    ).one()
    with database.admin_connection() as connection:
        early = connection.execute(
            text("SELECT salonos_private.expire_pending_bookings(:t)"),
            {"t": appointment.expires_at - timedelta(minutes=1)},
        ).scalar_one()
        assert (
            early >= 0
        )  # the job is global: other tests' leftovers may also be due, this one is not yet
        connection.commit()
        assert (
            connection.execute(
                text("SELECT status FROM salonos.appointments WHERE id = :i"), {"i": appointment.id}
            ).scalar_one()
            == "PENDING"
        )
        done = connection.execute(
            text("SELECT salonos_private.expire_pending_bookings(:t)"),
            {"t": appointment.expires_at + timedelta(minutes=1)},
        ).scalar_one()
        connection.commit()
    assert done >= 1
    status = admin.execute(
        text("SELECT status FROM salonos.appointments WHERE id = :i"), {"i": appointment.id}
    ).scalar_one()
    assert status == "EXPIRED"
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.notification_outbox WHERE kind = 'booking_expired' AND appointment_id = :a"
            ),
            {"a": appointment.id},
        ).scalar_one()
        == 1
    )
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.notifications WHERE kind = 'booking_expired' AND resource_id = :a "
                "AND recipient_profile_id = :u"
            ),
            {"a": appointment.id, "u": p4.reception.profile_id},
        ).scalar_one()
        == 1
    )
    # slot released: the same stylist can be booked at that time by someone else
    other = _book(
        web,
        salon,
        world,
        p4,
        _verify(web, salon, provider, OTHER_PHONE),
        start,
        phone=OTHER_PHONE,
        stylist=p4.stylist1,
    )
    assert other.status_code == 201
    # the old request's link now shows it as expired and cannot be cancelled
    link = f"/api/v1/booking-links/{created.json()['manage_token']}"
    assert web.get(link).json()["status"] == "EXPIRED"
    assert web.post(f"{link}/cancel").status_code == 409


def test_a_lapsed_request_cannot_be_confirmed_even_before_the_job_runs(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
    keys: Any,
) -> None:
    from tests.api_helpers import Api

    start = _slots(web, salon, world, p4)[9]["starts_at"]
    assert (
        _book(
            web, salon, world, p4, _verify(web, salon, provider, PHONE), start, stylist=p4.stylist1
        ).status_code
        == 201
    )
    appointment = admin.execute(
        text("SELECT id FROM salonos.appointments WHERE staff_id = :s AND starts_at = :t"),
        {"s": p4.stylist1, "t": start},
    ).scalar_one()
    admin.execute(
        text(
            "UPDATE salonos.appointments SET expires_at = now() - interval '1 minute' WHERE id = :i"
        ),
        {"i": appointment},
    )
    admin.commit()
    api = Api(web, keys, world.org_a)
    refused = api.post(p4.reception, f"/appointments/{appointment}/confirm", {})
    assert refused.status_code == 409 and "expired" in refused.text


def test_confirming_needs_stylist_and_end_and_reject_has_its_own_state(
    web: TestClient,
    admin: Connection,
    salon: dict[str, Any],
    world: World,
    p4: P4,
    provider: FakeProvider,
    keys: Any,
) -> None:
    from tests.api_helpers import Api

    api = Api(web, keys, world.org_a)
    created = api.post(
        world.customer_a,
        "/booking-requests",
        {
            "branch_id": str(world.branch_a1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": _slots(web, salon, world, p4)[1]["starts_at"],
        },
    )
    assert created.status_code == 201, created.text
    appointment = created.json()["id"]
    assert created.json()["status"] == "PENDING"
    expires = admin.execute(
        text("SELECT expires_at FROM salonos.appointments WHERE id = :i"), {"i": appointment}
    ).scalar_one()
    assert expires is not None  # the signed-in request path holds for the same 12 hours
    no_stylist = api.post(p4.reception, f"/appointments/{appointment}/confirm", {})
    assert no_stylist.status_code == 422
    ok = api.post(
        p4.reception, f"/appointments/{appointment}/confirm", {"staff_id": str(p4.stylist1)}
    )
    assert ok.status_code == 200 and ok.json()["status"] == "CONFIRMED"
    # invalid transitions fail: a confirmed booking cannot be rejected or expire
    assert (
        api.post(
            p4.reception, f"/appointments/{appointment}/reject", {"reason": "Fully booked"}
        ).status_code
        == 409
    )
    with pytest.raises(DBAPIError):
        admin.execute(
            text("UPDATE salonos.appointments SET status = 'EXPIRED' WHERE id = :i"),
            {"i": appointment},
        )
    admin.rollback()


# --------------------------------------------------------------------------- production guard and the fake provider
def test_public_booking_with_the_fake_provider_cannot_start_in_production() -> None:
    with pytest.raises(ValueError, match="production"):
        Settings(
            _env_file=None,
            environment="production",
            public_booking_enabled=True,  # type: ignore[call-arg]
            public_link_secret="x" * 40,
        )
    # disabled in production it is fine; a secret is required elsewhere when enabled
    Settings(_env_file=None, environment="production", public_booking_enabled=False)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="PUBLIC_LINK_SECRET"):
        Settings(_env_file=None, environment="staging", public_booking_enabled=True)  # type: ignore[call-arg]
    with pytest.raises(RuntimeError):
        get_provider(Settings(_env_file=None, environment="production"))  # type: ignore[call-arg]


def test_the_fake_provider_logs_neither_codes_nor_numbers(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    fake = FakeProvider()
    fake.send_code("+14155550123", "424242")
    assert "424242" not in caplog.text and "+14155550123" not in caplog.text


def test_0025_round_trip(scratch_url: str) -> None:  # noqa: F811
    from alembic import command
    from sqlalchemy import create_engine

    from tests.test_phase4_migration import _config

    config = _config(scratch_url)
    command.upgrade(config, "0025_public_booking")
    engine = create_engine(scratch_url)
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM salonos.otp_challenges")).scalar_one()
            == 0
        )
    command.downgrade(config, "0024_booking_integrity")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT to_regclass('salonos.otp_challenges')")).scalar_one()
            is None
        )
        assert (
            connection.execute(
                text(
                    "SELECT count(*) FROM pg_proc WHERE proname LIKE 'public\\_%' AND pronamespace = 'salonos_private'::regnamespace"
                )
            ).scalar_one()
            == 0
        )
    command.upgrade(config, "0025_public_booking")
    engine.dispose()


from tests.test_phase4_migration import scratch_url  # noqa: E402, F401


def test_enabling_public_booking_always_needs_a_secret_outside_tests() -> None:
    for env in ("local", "staging"):
        with pytest.raises(ValueError, match="PUBLIC_LINK_SECRET"):
            Settings(_env_file=None, environment=env, public_booking_enabled=True)  # type: ignore[call-arg]


def test_duplicate_numbers_are_flagged_in_the_database_whoever_writes_them(
    admin: Connection, world: World
) -> None:
    for name in ("Desk Entry One", "Desk Entry Two"):
        admin.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, '+44 20 7946 0958')"
            ),
            {"o": world.org_a, "n": name},
        )
    admin.commit()
    flags = (
        admin.execute(
            text(
                "SELECT identity_conflict FROM salonos.customers "
                "WHERE organization_id = :o AND phone_e164 = '+442079460958'"
            ),
            {"o": world.org_a},
        )
        .scalars()
        .all()
    )
    assert flags == [
        True,
        True,
    ]  # flagged for review at the moment of the second record, never merged

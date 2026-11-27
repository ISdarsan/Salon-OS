# ruff: noqa: F811
"""Stage 9 (master 3.9; F16): the outbox worker never double-sends and enforces consent; churn is a fixed rule.

Done when: retries never double-send; consent is enforced. Synthetic data only."""

import random
import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.db.session import Database
from app.services import notification_worker as worker
from app.services import public_security as sec
from app.services.notification_provider import (
    BACKOFF,
    MAX_ATTEMPTS,
    FakeProvider,
    Message,
    process_outbox,
)
from tests.access_helpers import run_as
from tests.api_helpers import Api
from tests.feedback_helpers import Fb, appointment
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.test_phase4_migration import scratch_url  # noqa: F401
from tests.test_review_links import (  # noqa: F401  (fixtures and helpers reused)
    billed,
    low_complaint,
    web,
)

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
TODAY = NOW.date()
BIG = 1000  # leftovers of other tests may share the outbox; never starve our rows


def _settings() -> Settings:
    return Settings(_env_file=None, environment="test", public_booking_enabled=True)


def phone() -> str:
    return f"+9198{random.randint(10**7, 10**8 - 1)}"  # noqa: S311 (synthetic number)


def new_customer(
    admin: Connection, world: World, name: str, number: str | None = None
) -> uuid.UUID:
    cid = admin.execute(
        text(
            "INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, :p) RETURNING id"
        ),
        {"o": world.org_a, "n": name, "p": number or phone()},
    ).scalar_one()
    admin.commit()
    return uuid.UUID(str(cid))


def visit(
    admin: Connection,
    world: World,
    p4: P4,
    customer: uuid.UUID,
    days_ago: int,
    status: str = "COMPLETED",
    branch: uuid.UUID | None = None,
    base: date = TODAY,
) -> uuid.UUID:
    day = (base - timedelta(days=days_ago)).isoformat()
    appt = appointment(
        admin, world, branch or world.branch_a1, customer, None, p4.svc_known, status, day
    )
    admin.commit()
    return appt


def refresh(admin: Connection, world: World, now: datetime = NOW) -> int:
    n = admin.execute(
        text("SELECT salonos_private.refresh_churn(:o, :n)"), {"o": world.org_a, "n": now}
    ).scalar_one()
    admin.commit()
    return int(n)


def verdict(admin: Connection, world: World, customer: uuid.UUID) -> Any:
    return admin.execute(
        text(
            "SELECT at_risk, rule, threshold_days, median_gap_days, days_since, excluded_reason, reason, visits, "
            "last_branch_id FROM salonos.churn_status WHERE organization_id = :o AND customer_id = :c"
        ),
        {"o": world.org_a, "c": customer},
    ).one_or_none()


# =============================================================================================== churn rule
def test_three_or_more_visits_are_at_risk_after_one_and_a_half_times_the_median_gap(
    admin: Connection, world: World, p4: P4
) -> None:
    c = new_customer(admin, world, "Regular Rita")
    # visits 30, 20 and 10 days before the check date -> gaps 10 and 10 -> median 10 -> limit 15 days
    for ago in (40, 30, 20):
        visit(admin, world, p4, c, ago)
    refresh(admin, world, NOW - timedelta(days=5))  # 15 days since the last visit
    v = verdict(admin, world, c)
    assert (v.visits, v.rule, float(v.median_gap_days), float(v.threshold_days)) == (
        3,
        "gap_median",
        10.0,
        15.0,
    )
    assert v.days_since == 15 and v.at_risk is False  # exactly 15 is NOT more than 15
    refresh(admin, world, NOW - timedelta(days=4))
    v = verdict(admin, world, c)
    assert v.days_since == 16 and v.at_risk is True
    assert "16 days" in v.reason and "10 days" in v.reason and "15 days" in v.reason


def test_the_median_not_the_average_decides(admin: Connection, world: World, p4: P4) -> None:
    c = new_customer(admin, world, "Median Mina")
    # gaps 10, 10, 60: median 10 (limit 15); the average would be 26.7 (limit 40)
    for ago in (150, 140, 130, 70):
        visit(admin, world, p4, c, ago)
    refresh(admin, world, NOW - timedelta(days=54))  # last visit 70 days ago -> 16 days since
    v = verdict(admin, world, c)
    assert float(v.median_gap_days) == 10.0 and v.days_since == 16 and v.at_risk is True


def test_with_fewer_than_three_visits_the_limit_is_sixty_days(
    admin: Connection, world: World, p4: P4
) -> None:
    c = new_customer(admin, world, "Newcomer Neha")
    visit(admin, world, p4, c, 80)
    visit(admin, world, p4, c, 70)
    refresh(admin, world, NOW - timedelta(days=10))  # 60 days since the last visit
    v = verdict(admin, world, c)
    assert (v.rule, float(v.threshold_days), v.median_gap_days) == ("fixed_60", 60.0, None)
    assert v.at_risk is False
    refresh(admin, world, NOW - timedelta(days=9))  # 61 days
    v = verdict(admin, world, c)
    assert v.at_risk is True and "60 days" in v.reason


def test_two_appointments_on_one_day_are_one_visit_and_other_statuses_do_not_count(
    admin: Connection, world: World, p4: P4
) -> None:
    c = new_customer(admin, world, "Same Day Sana")
    visit(admin, world, p4, c, 100)
    visit(admin, world, p4, c, 100)  # same local day: one visit
    visit(admin, world, p4, c, 90, status="CANCELLED")
    visit(admin, world, p4, c, 80, status="NO_SHOW")
    refresh(admin, world)
    v = verdict(admin, world, c)
    assert v.visits == 1 and v.rule == "fixed_60" and v.at_risk is True


def test_a_customer_with_an_upcoming_booking_is_not_at_risk_and_the_reason_says_so(
    admin: Connection, world: World, p4: P4
) -> None:
    booked = new_customer(admin, world, "Booked Bela")
    lapsed = new_customer(admin, world, "Cancelled Chitra")
    for c in (booked, lapsed):
        visit(admin, world, p4, c, 120)
    visit(admin, world, p4, booked, -5, status="CONFIRMED")  # five days AFTER the check date
    visit(admin, world, p4, lapsed, -5, status="CANCELLED")  # a cancelled booking does not count
    refresh(admin, world)
    b, lp = verdict(admin, world, booked), verdict(admin, world, lapsed)
    assert b.at_risk is False and b.excluded_reason == "upcoming_booking"
    assert "upcoming booking" in b.reason
    assert lp.at_risk is True and lp.excluded_reason is None


def test_customers_without_a_completed_visit_or_not_active_have_no_verdict(
    admin: Connection, world: World, p4: P4
) -> None:
    never = new_customer(admin, world, "Never Visited")
    visit(admin, world, p4, never, 200, status="PENDING")
    gone = new_customer(admin, world, "Archived Asha")
    visit(admin, world, p4, gone, 200)
    admin.execute(
        text("UPDATE salonos.customers SET status = 'archived' WHERE id = :c"), {"c": gone}
    )
    admin.commit()
    refresh(admin, world)
    assert verdict(admin, world, never) is None and verdict(admin, world, gone) is None


def test_refreshing_twice_gives_the_same_answer_and_follows_new_facts(
    admin: Connection, world: World, p4: P4
) -> None:
    c = new_customer(admin, world, "Repeat Rani")
    visit(admin, world, p4, c, 100)
    first = refresh(admin, world)
    again = refresh(admin, world)
    assert first == again
    assert verdict(admin, world, c).at_risk is True
    visit(admin, world, p4, c, 3)  # she came back
    refresh(admin, world)
    v = verdict(admin, world, c)
    assert v.at_risk is False and v.visits == 2 and v.days_since == 3


def test_a_person_cannot_set_the_churn_clock_ahead(
    database: Database, admin: Connection, world: World
) -> None:
    ahead = datetime.now(UTC) + timedelta(days=3)
    with pytest.raises(DBAPIError, match="cannot be set ahead"):
        run_as(
            database,
            world.owner_a,
            "SELECT salonos_private.refresh_churn(:o, :n)",
            o=world.org_a,
            n=ahead,
        )
    with pytest.raises(DBAPIError, match="only the Admin"):
        run_as(
            database,
            world.manager_a1,
            "SELECT salonos_private.refresh_churn(:o, :n)",
            o=world.org_a,
            n=datetime.now(UTC),
        )


def test_the_churn_list_follows_branch_scope_and_permissions(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    a1 = new_customer(admin, world, "Lapsed At A1")
    a2 = new_customer(admin, world, "Lapsed At A2")
    visit(admin, world, p4, a1, 100, branch=world.branch_a1)
    visit(admin, world, p4, a2, 100, branch=world.branch_a2)
    refresh(admin, world)
    owner = fapi.get(world.owner_a, "/churn")
    assert owner.status_code == 200
    names = {r["customer_name"] for r in owner.json()}
    assert {"Lapsed At A1", "Lapsed At A2"} <= names
    row = next(r for r in owner.json() if r["customer_name"] == "Lapsed At A1")
    assert row["at_risk"] is True and row["reason"] and row["marketing_consent"] is False
    # a Manager sees only the branch they manage; a Manager of the other branch sees the other customer
    m1 = {r["customer_name"] for r in fapi.get(world.manager_a1, "/churn").json()}
    m2 = {r["customer_name"] for r in fapi.get(fb.manager_a2, "/churn").json()}
    assert "Lapsed At A1" in m1 and "Lapsed At A2" not in m1
    assert "Lapsed At A2" in m2 and "Lapsed At A1" not in m2
    # nobody else, and nobody in another organization
    assert fapi.get(world.customer_a, "/churn").status_code == 403
    assert fapi.get(world.staff_a1, "/churn").status_code == 403
    assert fapi.get(world.owner_b, "/churn").status_code in (403, 404)
    # refreshing is the Admin's (org-wide) job
    assert fapi.post(world.manager_a1, "/churn/refresh").status_code == 403
    assert fapi.post(world.owner_a, "/churn/refresh").status_code == 200


# ========================================================================================= the outbox
def enqueue(
    admin: Connection,
    world: World,
    *,
    key: str | None = None,
    category: str = "transactional",
    customer: uuid.UUID | None = None,
    number: str | None = None,
    kind: str = "booking_confirmed",
    not_before: datetime | None = None,
) -> tuple[uuid.UUID, str]:
    row = admin.execute(
        text(
            "SELECT o_id, o_outcome FROM salonos_private.enqueue_notification("
            ":o, :k, :cat, :k, :c, :p, '{}'::jsonb, :key, NULL, :nb)"
        ),
        {
            "o": world.org_a,
            "k": kind,
            "cat": category,
            "c": customer,
            "p": number or phone(),
            "key": key,
            "nb": not_before,
        },
    ).one()
    admin.commit()
    return uuid.UUID(str(row[0])), str(row[1])


def outbox_row(admin: Connection, row_id: uuid.UUID) -> Any:
    admin.rollback()
    return admin.execute(
        text(
            "SELECT status, attempts, available_at, last_error, suppressed_reason, sent_at "
            "FROM salonos.notification_outbox WHERE id = :i"
        ),
        {"i": row_id},
    ).one()


class Watching:
    """A provider that records every call by key and can fail (and even lose the acknowledgement) for chosen keys."""

    def __init__(self, fail: dict[str, int] | None = None, lose_ack: bool = False) -> None:
        self.inner = FakeProvider()
        self.requires_approved_templates = False
        self.calls: Counter[str] = Counter()
        self.fail = dict(fail or {})
        self.lose_ack = lose_ack
        self._lock = threading.Lock()

    def send_code(self, phone: str, code: str) -> None:  # pragma: no cover - not used
        self.inner.send_code(phone, code)

    def send_message(self, message: Message) -> None:
        with self._lock:
            self.calls[message.idempotency_key] += 1
            failing = self.fail.get(message.idempotency_key, 0) > 0
            if failing:
                self.fail[message.idempotency_key] -= 1
        if failing:
            if self.lose_ack:
                self.inner.send_message(
                    message
                )  # the provider took it, the acknowledgement got lost
            raise TimeoutError("provider timeout")
        self.inner.send_message(message)

    def delivered(self, key: str) -> int:
        return sum(1 for m in self.inner.messages if m.idempotency_key == key)


def test_queueing_with_the_same_key_twice_makes_one_message(
    admin: Connection, world: World
) -> None:
    key = f"k-{uuid.uuid4()}"
    first, outcome1 = enqueue(admin, world, key=key)
    second, outcome2 = enqueue(admin, world, key=key)
    assert (outcome1, outcome2) == ("queued", "duplicate") and first == second
    assert (
        admin.execute(
            text("SELECT count(*) FROM salonos.notification_outbox WHERE idempotency_key = :k"),
            {"k": key},
        ).scalar_one()
        == 1
    )


def test_a_failed_send_is_retried_later_with_backoff_and_never_sent_twice(
    database: Database, admin: Connection, world: World
) -> None:
    key = f"retry-{uuid.uuid4()}"
    row_id, _ = enqueue(admin, world, key=key, not_before=NOW - timedelta(hours=1))
    provider = Watching(fail={key: 2})
    process_outbox(database, provider, limit=BIG, now=NOW)
    r = outbox_row(admin, row_id)
    assert (r.status, r.attempts, r.last_error) == ("pending", 1, "TimeoutError")
    assert r.available_at == NOW + BACKOFF[0]
    process_outbox(database, provider, limit=BIG, now=NOW + timedelta(seconds=30))  # too early
    assert provider.calls[key] == 1
    process_outbox(database, provider, limit=BIG, now=NOW + BACKOFF[0])
    r = outbox_row(admin, row_id)
    assert (r.status, r.attempts) == ("pending", 2) and r.available_at == NOW + BACKOFF[
        0
    ] + BACKOFF[1]
    process_outbox(database, provider, limit=BIG, now=NOW + timedelta(hours=1))
    r = outbox_row(admin, row_id)
    assert (r.status, r.attempts, r.last_error) == ("sent", 3, None) and r.sent_at is not None
    assert provider.calls[key] == 3 and provider.delivered(key) == 1
    process_outbox(
        database, provider, limit=BIG, now=NOW + timedelta(days=1)
    )  # sent rows are never picked again
    assert provider.calls[key] == 3


def test_a_lost_acknowledgement_does_not_send_twice(
    database: Database, admin: Connection, world: World
) -> None:
    """The provider accepted the message, the worker never heard back, so it retries: the provider sees the same key."""
    key = f"lost-{uuid.uuid4()}"
    row_id, _ = enqueue(admin, world, key=key, not_before=NOW - timedelta(hours=1))
    provider = Watching(fail={key: 1}, lose_ack=True)
    process_outbox(database, provider, limit=BIG, now=NOW)
    assert outbox_row(admin, row_id).status == "pending"
    process_outbox(database, provider, limit=BIG, now=NOW + timedelta(minutes=2))
    assert outbox_row(admin, row_id).status == "sent"
    assert provider.calls[key] == 2  # asked twice ...
    assert provider.delivered(key) == 1  # ... delivered once
    assert provider.inner.duplicates == 1


def test_after_the_last_attempt_the_message_is_failed_not_retried_forever(
    database: Database, admin: Connection, world: World
) -> None:
    key = f"dead-{uuid.uuid4()}"
    row_id, _ = enqueue(admin, world, key=key, not_before=NOW - timedelta(hours=1))
    provider = Watching(fail={key: 99})
    clock = NOW
    for _ in range(MAX_ATTEMPTS + 2):
        process_outbox(database, provider, limit=BIG, now=clock)
        clock += timedelta(hours=2)
    r = outbox_row(admin, row_id)
    assert (r.status, r.attempts) == ("failed", MAX_ATTEMPTS)
    assert provider.calls[key] == MAX_ATTEMPTS and provider.delivered(key) == 0


def test_two_workers_at_once_send_every_message_exactly_once(
    database: Database, admin: Connection, world: World
) -> None:
    keys = [f"par-{uuid.uuid4()}" for _ in range(24)]
    for k in keys:
        enqueue(admin, world, key=k, not_before=NOW - timedelta(hours=1))
    provider = Watching()
    errors: list[BaseException] = []

    def run() -> None:
        try:
            process_outbox(database, provider, limit=BIG, now=NOW)
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert [provider.calls[k] for k in keys] == [1] * len(keys)  # no key was handed out twice
    assert all(provider.delivered(k) == 1 for k in keys)


def test_a_transactional_message_without_a_number_is_suppressed_not_pretend_sent(
    database: Database, admin: Connection, world: World
) -> None:
    key = f"nophone-{uuid.uuid4()}"
    row_id = admin.execute(
        text(
            "INSERT INTO salonos.notification_outbox (organization_id, kind, recipient_phone, idempotency_key, "
            "available_at) VALUES (:o, 'booking_confirmed', NULL, :k, :t) RETURNING id"
        ),
        {"o": world.org_a, "k": key, "t": NOW - timedelta(hours=1)},
    ).scalar_one()
    admin.commit()
    provider = Watching()
    process_outbox(database, provider, limit=BIG, now=NOW)
    r = outbox_row(admin, uuid.UUID(str(row_id)))
    assert (r.status, r.suppressed_reason) == ("suppressed", "no_phone")
    assert provider.calls[key] == 0


# ============================================================================================ consent
def publish_marketing_text(admin: Connection, world: World) -> uuid.UUID:
    vid = admin.execute(
        text(
            "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, status, "
            "published_at, published_by, created_by) VALUES (:o, 'marketing', 1, 'Synthetic test text', "
            "'Synthetic wording for tests only.', 'published', now(), :p, :p) RETURNING id"
        ),
        {"o": world.org_a, "p": world.owner_a.profile_id},
    ).scalar_one()
    admin.commit()
    return uuid.UUID(str(vid))


def consent(
    admin: Connection, world: World, customer: uuid.UUID, version: uuid.UUID, decision: str
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.customer_consents (organization_id, customer_id, version_id, decision, source, "
            "recorded_by, recorded_at) VALUES (:o, :c, :v, :d, 'staff', :p, clock_timestamp())"
        ),
        {
            "o": world.org_a,
            "c": customer,
            "v": version,
            "d": decision,
            "p": world.owner_a.profile_id,
        },
    )
    admin.commit()


def test_marketing_without_consent_is_stored_as_suppressed_and_never_sent(
    database: Database, admin: Connection, world: World
) -> None:
    c = new_customer(admin, world, "No Consent Nina")
    key = f"mk-{uuid.uuid4()}"
    row_id, outcome = enqueue(
        admin, world, key=key, category="marketing", customer=c, kind="winback",
        not_before=NOW - timedelta(hours=1),
    )  # fmt: skip
    assert outcome == "suppressed"
    provider = Watching()
    process_outbox(database, provider, limit=BIG, now=NOW)
    r = outbox_row(admin, row_id)
    assert (r.status, r.suppressed_reason) == ("suppressed", "no_consent")
    assert provider.calls[key] == 0
    # a marketing message must name a customer, whatever path queued it
    with pytest.raises(DBAPIError):
        enqueue(admin, world, key=f"x-{uuid.uuid4()}", category="marketing", customer=None)
    admin.rollback()


def test_marketing_with_consent_is_sent_and_a_withdrawal_before_sending_wins(
    database: Database, admin: Connection, world: World
) -> None:
    version = publish_marketing_text(admin, world)
    yes = new_customer(admin, world, "Consenting Chaya")
    changed = new_customer(admin, world, "Changed Mind Mira")
    consent(admin, world, yes, version, "granted")
    consent(admin, world, changed, version, "granted")
    k_yes, k_changed = f"mk-{uuid.uuid4()}", f"mk-{uuid.uuid4()}"
    id_yes, o1 = enqueue(admin, world, key=k_yes, category="marketing", customer=yes, kind="winback", not_before=NOW - timedelta(hours=1))  # fmt: skip
    id_changed, o2 = enqueue(admin, world, key=k_changed, category="marketing", customer=changed, kind="winback", not_before=NOW - timedelta(hours=1))  # fmt: skip
    assert (o1, o2) == ("queued", "queued")
    consent(admin, world, changed, version, "withdrawn")  # the opt-out arrives after queueing
    provider = Watching()
    process_outbox(database, provider, limit=BIG, now=NOW)
    assert outbox_row(admin, id_yes).status == "sent" and provider.delivered(k_yes) == 1
    r = outbox_row(admin, id_changed)
    assert (r.status, r.suppressed_reason) == ("suppressed", "consent_withdrawn")
    assert provider.calls[k_changed] == 0
    sent = next(m for m in provider.inner.messages if m.idempotency_key == k_yes)
    assert (sent.category, sent.template) == ("marketing", "winback")
    # granting again later is a new record and makes a new message possible (a new key)
    consent(admin, world, changed, version, "granted")
    _, o3 = enqueue(
        admin,
        world,
        key=f"mk-{uuid.uuid4()}",
        category="marketing",
        customer=changed,
        kind="winback",
    )
    assert o3 == "queued"


def test_only_the_system_or_an_admin_with_the_right_may_queue(
    database: Database, admin: Connection, world: World
) -> None:
    c = new_customer(admin, world, "Guard Gita")
    sql = (
        "SELECT o_outcome FROM salonos_private.enqueue_notification("
        ":o, 'winback', :cat, 'winback', :c, NULL, '{}'::jsonb, :k, NULL, NULL)"
    )
    # a Manager has no marketing.send; nobody may queue a transactional message by hand
    for who, cat in ((world.manager_a1, "marketing"), (world.owner_a, "transactional")):
        with pytest.raises(DBAPIError, match="not allowed"):
            run_as(database, who, sql, o=world.org_a, cat=cat, c=c, k=f"g-{uuid.uuid4()}")
    ok = run_as(
        database, world.owner_a, sql, o=world.org_a, cat="marketing", c=c, k=f"g-{uuid.uuid4()}"
    )
    assert ok.scalar_one() == "suppressed"  # allowed to ask; still no consent
    # the application role cannot read the outbox at all
    try:
        rows = run_as(
            database, world.owner_a, "SELECT count(*) FROM salonos.notification_outbox"
        ).scalar_one()
    except DBAPIError:
        rows = 0  # no privilege at all is as good as no visible rows
    assert rows == 0


def test_marketing_consent_endpoints(fapi: Api, admin: Connection, world: World) -> None:
    c = new_customer(admin, world, "Endpoint Esha")
    path = f"/customers/{c}/marketing-consent"
    no_text = fapi.put(world.owner_a, path, {"decision": "granted"})
    assert no_text.status_code == 422 and "Publish a consent text" in no_text.text
    publish_marketing_text(admin, world)
    assert fapi.get(world.owner_a, path).json()["granted"] is False
    assert fapi.put(world.owner_a, path, {"decision": "granted"}).json()["granted"] is True
    assert fapi.put(world.owner_a, path, {"decision": "withdrawn"}).json()["granted"] is False
    assert fapi.put(world.owner_a, path, {"decision": "maybe"}).status_code == 422
    for who in (world.manager_a1, world.staff_a1, world.customer_a):
        assert fapi.put(who, path, {"decision": "granted"}).status_code == 403
        assert fapi.get(who, path).status_code == 403
    assert fapi.get(world.owner_b, path).status_code in (403, 404)
    records = admin.execute(
        text(
            "SELECT decision, source FROM salonos.customer_consents WHERE customer_id = :c ORDER BY recorded_at"
        ),
        {"c": c},
    ).all()
    assert [tuple(r) for r in records] == [
        ("granted", "staff"),
        ("withdrawn", "staff"),
    ]  # append-only history


def test_winback_goes_only_to_consenting_at_risk_customers_once_per_lapse(
    fapi: Api, database: Database, admin: Connection, world: World, p4: P4, fb: Fb
) -> None:
    version = publish_marketing_text(admin, world)
    yes = new_customer(admin, world, "Win Yamini")
    no = new_customer(admin, world, "Silent Sheela")
    out = new_customer(admin, world, "Opted Out Om")
    fine = new_customer(admin, world, "Recent Rekha")
    real = datetime.now(UTC).date()  # queueing refreshes churn with the real clock
    for c in (yes, no, out):
        visit(admin, world, p4, c, 100, base=real)
    visit(admin, world, p4, fine, 5, base=real)
    consent(admin, world, yes, version, "granted")
    consent(admin, world, out, version, "granted")
    consent(admin, world, out, version, "withdrawn")
    ids = [str(x) for x in (yes, no, out, fine)]
    assert fapi.post(world.manager_a1, "/churn/queue-winback", {}).status_code == 403
    assert fapi.post(world.owner_b, "/churn/queue-winback", {}).status_code in (403, 404)
    first = fapi.post(world.owner_a, "/churn/queue-winback", {"customer_ids": ids})
    assert first.status_code == 200, first.text
    assert first.json() == {"queued": 1, "suppressed": 2, "duplicate": 0, "skipped": 1}
    again = fapi.post(world.owner_a, "/churn/queue-winback", {"customer_ids": ids})
    assert again.json() == {"queued": 0, "suppressed": 0, "duplicate": 3, "skipped": 1}
    provider = Watching()
    process_outbox(database, provider, limit=BIG, now=datetime.now(UTC) + timedelta(minutes=1))
    mine = [m for m in provider.inner.messages if m.template == "winback"]
    keys = {f"winback:{c}:" for c in (yes, no, out, fine)}
    got = [m for m in mine if any(m.idempotency_key.startswith(k) for k in keys)]
    assert len(got) == 1 and got[0].idempotency_key.startswith(f"winback:{yes}:")
    assert got[0].category == "marketing" and got[0].payload == {
        "days_since": got[0].payload["days_since"]
    }


# ======================================================================================== the worker
def phone_up(admin: Connection, customer: uuid.UUID) -> str:
    number = phone()
    admin.execute(
        text("UPDATE salonos.customers SET phone = :p WHERE id = :c"), {"p": number, "c": customer}
    )
    admin.commit()
    return number


def test_the_worker_queues_one_review_link_per_billed_visit_and_it_works(
    database: Database, admin: Connection, world: World, p4: P4, fb: Fb, billed: Fb
) -> None:
    number = phone_up(admin, p4.customer_login)
    now = datetime(2026, 2, 5, 14, 0, tzinfo=UTC)  # the billed visits are 2-5 February
    queued = worker.queue_review_links(database, _settings(), now, limit=5000)
    assert (
        queued >= 3
    )  # customer_login has appt_done, appt_done_2, appt_a2 (the other customer has no number)
    rows = admin.execute(
        text(
            "SELECT idempotency_key, recipient_phone, category, template, payload FROM salonos.notification_outbox "
            "WHERE organization_id = :o AND kind = 'review_link' ORDER BY idempotency_key"
        ),
        {"o": world.org_a},
    ).all()
    keys = {r.idempotency_key for r in rows}
    assert {f"review_link:{a}" for a in (fb.appt_done, fb.appt_done_2, fb.appt_a2)} <= keys
    assert f"review_link:{fb.appt_other}" not in keys  # no phone number: nothing to send to
    assert f"review_link:{fb.appt_pending}" not in keys  # never completed and billed
    mine = next(r for r in rows if r.idempotency_key == f"review_link:{fb.appt_done}")
    assert (mine.recipient_phone, mine.category, mine.template) == (
        number,
        "transactional",
        "review_link",
    )
    invite = sec.read_review_token(_settings(), mine.payload["review_token"], now)
    assert str(
        admin.execute(
            text("SELECT appointment_id FROM salonos.review_invites WHERE id = :i"), {"i": invite}
        ).scalar_one()
    ) == str(fb.appt_done)
    # created by the system, not a person; running again queues nothing new
    assert (
        admin.execute(
            text("SELECT created_by FROM salonos.review_invites WHERE id = :i"), {"i": invite}
        ).scalar_one()
        is None
    )
    assert worker.queue_review_links(database, _settings(), now, limit=5000) == 0
    # old visits get no link
    assert f"review_link:{fb.appt_done}" in keys
    later = datetime(2026, 3, 1, tzinfo=UTC)
    admin.execute(
        text("DELETE FROM salonos.notification_outbox WHERE idempotency_key = :k"),
        {"k": f"review_link:{fb.appt_a2}"},
    )
    admin.commit()
    assert worker.queue_review_links(database, _settings(), later, limit=5000) == 0


def test_the_web_page_accepts_the_link_the_worker_queued(
    database: Database, admin: Connection, world: World, p4: P4, fb: Fb, billed: Fb, web: TestClient
) -> None:
    phone_up(admin, p4.customer_login)
    now = datetime.now(UTC)
    admin.execute(
        text(
            "UPDATE salonos.appointments SET starts_at = :t, ends_at = :t + interval '1 hour' WHERE id = :a"
        ),
        {"t": now - timedelta(hours=3), "a": fb.appt_done},
    )
    admin.commit()
    worker.queue_review_links(database, _settings(), now, limit=5000)
    payload = admin.execute(
        text("SELECT payload FROM salonos.notification_outbox WHERE idempotency_key = :k"),
        {"k": f"review_link:{fb.appt_done}"},
    ).scalar_one()
    token = payload["review_token"]
    page = web.get(f"/api/v1/review-links/{token}")
    assert page.status_code == 200, page.text
    assert web.post(f"/api/v1/review-links/{token}", json={"rating": 5}).status_code == 200
    assert (
        web.post(f"/api/v1/review-links/{token}", json={"rating": 5}).status_code == 404
    )  # single use


def test_confirming_rejecting_or_cancelling_a_booking_queues_one_message_each(
    admin: Connection, world: World, p4: P4
) -> None:
    c = new_customer(admin, world, "Booking Bani")
    appt = visit(admin, world, p4, c, -3, status="PENDING")

    def history(event: str, to: str, as_person: bool) -> uuid.UUID:
        if as_person:
            admin.execute(
                text("SELECT set_config('app.auth_user_id', :u, true)"),
                {"u": str(world.owner_a.auth_user_id)},
            )
        hid = admin.execute(
            text(
                "INSERT INTO salonos.appointment_status_history (organization_id, branch_id, appointment_id, "
                "event_type, to_status, reason) VALUES (:o, :b, :a, :e, :t, 'test') RETURNING id"
            ),
            {"o": world.org_a, "b": world.branch_a1, "a": appt, "e": event, "t": to},
        ).scalar_one()
        admin.commit()
        return uuid.UUID(str(hid))

    def queued(hid: uuid.UUID) -> list[Any]:
        return list(
            admin.execute(
                text(
                    "SELECT kind, category, recipient_phone FROM salonos.notification_outbox WHERE idempotency_key = :k"
                ),
                {"k": f"booking_status:{hid}"},
            )
        )

    confirmed = history("confirmed", "CONFIRMED", True)
    rejected = history("rejected", "REJECTED", True)
    by_salon = history("status_changed", "CANCELLED", True)
    by_customer = history(
        "status_changed", "CANCELLED", False
    )  # the public cancel queues its own message (0025)
    assert [r.kind for r in queued(confirmed)] == ["booking_confirmed"]
    assert [r.kind for r in queued(rejected)] == ["booking_rejected"]
    assert [r.kind for r in queued(by_salon)] == ["booking_cancelled_by_salon"]
    assert queued(by_customer) == []
    assert all(
        r.category == "transactional" for h in (confirmed, rejected, by_salon) for r in queued(h)
    )


def test_the_worker_escalates_overdue_complaints_and_audits_it_as_the_system(
    fapi: Api, web: TestClient, billed: Fb, world: World, database: Database, admin: Connection
) -> None:
    cid = low_complaint(fapi, web, billed, world)
    assert worker.escalate_all(database, datetime.now(UTC) + timedelta(hours=25)) >= 1
    admin.rollback()
    assert (
        admin.execute(
            text("SELECT escalation_level FROM salonos.complaints WHERE id = :c"), {"c": cid}
        ).scalar_one()
        == 1
    )
    audit = admin.execute(
        text(
            "SELECT actor_user_id, metadata FROM salonos.audit_logs WHERE action = 'complaint.escalated' AND resource_id = :c"
        ),
        {"c": cid},
    ).all()
    assert len(audit) == 1 and audit[0].actor_user_id is None
    assert (
        worker.escalate_all(database, datetime.now(UTC) + timedelta(hours=26)) >= 0
    )  # level 1 is not repeated
    assert (
        admin.execute(
            text(
                "SELECT count(*) FROM salonos.audit_logs WHERE action = 'complaint.escalated' AND resource_id = :c"
            ),
            {"c": cid},
        ).scalar_one()
        == 1
    )


def test_one_failing_step_does_not_stop_the_others(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any, **__: Any) -> int:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(worker, "escalate_all", boom)
    report = worker.run_cycle(database, _settings(), FakeProvider(), now=NOW)
    assert report.errors == ["escalate: RuntimeError"]
    assert report.churn_rows >= 0 and report.messages_handled >= 0


def test_the_cli_worker_runs_once_and_never_in_production(
    database: Database, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import cli

    monkeypatch.setattr(cli, "get_database", lambda: database)
    assert cli.main(["worker"]) == 0
    assert "worker: expired" in capsys.readouterr().out
    monkeypatch.setenv("ENVIRONMENT", "production")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises((RuntimeError, ValueError, SystemExit)):
            cli.main(["worker"])
    finally:
        monkeypatch.delenv("ENVIRONMENT")
        get_settings.cache_clear()


def test_the_default_outbox_columns_keep_old_messages_working(
    admin: Connection, world: World
) -> None:
    """The 0025 functions insert without a template or category: both get safe defaults."""
    row = admin.execute(
        text(
            "INSERT INTO salonos.notification_outbox (organization_id, kind, recipient_phone) "
            "VALUES (:o, 'booking_requested', '+919800000000') RETURNING template, category, status"
        ),
        {"o": world.org_a},
    ).one()
    admin.rollback()
    assert tuple(row) == ("booking_requested", "transactional", "pending")


# ================================================================================================ migration
def test_0031_round_trip_keeps_old_messages(scratch_url: str) -> None:
    from alembic import command
    from sqlalchemy import create_engine

    from tests.test_phase4_migration import _config

    config = _config(scratch_url)
    command.upgrade(config, "0030_reviews_sla")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('Synthetic Org', 'syn-0031') RETURNING id"
            )
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.notification_outbox (organization_id, kind, recipient_phone, status) "
                "VALUES (:o, 'booking_requested', '+919800000001', 'sent')"
            ),
            {"o": org},
        )
    command.upgrade(config, "0031_notifications_churn")
    with engine.connect() as c:
        row = c.execute(
            text("SELECT template, category, idempotency_key FROM salonos.notification_outbox")
        ).one()
        assert tuple(row) == ("booking_requested", "transactional", None)
        assert c.execute(
            text("SELECT to_regclass('salonos.churn_status') IS NOT NULL")
        ).scalar_one()
    command.downgrade(config, "0030_reviews_sla")
    with engine.connect() as c:
        assert c.execute(text("SELECT to_regclass('salonos.churn_status') IS NULL")).scalar_one()
        cols = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'salonos' "
                    "AND table_name = 'notification_outbox'"
                )
            )
        }
        assert not {"category", "template", "idempotency_key", "customer_id"} & cols
        assert c.execute(text("SELECT count(*) FROM salonos.notification_outbox")).scalar_one() == 1
    command.upgrade(config, "head")
    engine.dispose()


def test_winback_uses_fresh_verdicts_and_a_suppressed_message_gets_another_chance(
    fapi: Api, database: Database, admin: Connection, world: World, p4: P4
) -> None:
    version = publish_marketing_text(admin, world)
    real = datetime.now(UTC).date()
    booked, late = (
        new_customer(admin, world, "Booked Since"),
        new_customer(admin, world, "Late Consent"),
    )
    for c in (booked, late):
        visit(admin, world, p4, c, 100, base=real)
        consent(admin, world, c, version, "granted") if c == booked else None
    fapi.post(world.owner_a, "/churn/refresh")  # both at risk
    visit(
        admin, world, p4, booked, -3, status="CONFIRMED", base=real
    )  # she books AFTER the refresh
    r = fapi.post(
        world.owner_a, "/churn/queue-winback", {"customer_ids": [str(booked), str(late)]}
    ).json()
    assert r == {
        "queued": 0,
        "suppressed": 1,
        "duplicate": 0,
        "skipped": 1,
    }  # booked is excluded, late has no consent
    consent(admin, world, late, version, "granted")
    again = fapi.post(world.owner_a, "/churn/queue-winback", {"customer_ids": [str(late)]}).json()
    assert again == {"queued": 1, "suppressed": 0, "duplicate": 0, "skipped": 0}
    provider = Watching()
    process_outbox(database, provider, limit=BIG, now=datetime.now(UTC) + timedelta(minutes=1))
    assert any(m.idempotency_key.startswith(f"winback:{late}:") for m in provider.inner.messages)


# ---- C4 fixes, item 8: every message template is a draft until the owner approves it ---------------------------------
@dataclass
class StrictProvider(FakeProvider):
    """Stands in for a real provider: it must never be handed a template the owner has not approved."""

    requires_approved_templates: bool = True


def test_every_template_is_a_draft_and_a_real_provider_is_never_handed_one(
    database: Database, admin: Connection, world: World
) -> None:
    from app.services import message_templates as mt

    assert frozenset() == mt.APPROVED and all(t.status == "draft" for t in mt.TEMPLATES.values())
    assert mt.status_of("never_heard_of_it") == "draft"  # an unknown key is a draft too
    key = f"draft-{uuid.uuid4()}"
    row_id, _ = enqueue(
        admin, world, key=key, kind="booking_staff_changed", not_before=NOW - timedelta(hours=1)
    )
    strict = StrictProvider()
    process_outbox(database, strict, limit=BIG, now=NOW)
    r = outbox_row(admin, row_id)
    assert (r.status, r.suppressed_reason) == ("suppressed", "template_not_approved")
    assert [m for m in strict.messages if m.idempotency_key == key] == []
    # the development provider sends nothing anywhere, so a draft may flow through it (this is what the demo uses)
    row2, _ = enqueue(
        admin,
        world,
        key=f"draft-{uuid.uuid4()}",
        kind="booking_staff_changed",
        not_before=NOW - timedelta(hours=1),
    )
    process_outbox(database, FakeProvider(), limit=BIG, now=NOW)
    assert outbox_row(admin, row2).status == "sent"


def test_every_template_the_system_queues_is_registered() -> None:
    import re
    from pathlib import Path

    from app.services import message_templates as mt

    app = Path(__file__).resolve().parents[1] / "app"
    used = set()
    for path in app.rglob("*.py"):
        used |= set(
            re.findall(
                r"'(?:transactional|marketing)', '([a-z_]+)'", path.read_text(encoding="utf-8")
            )
        )
    assert used, "the scan found no queued template at all: the pattern needs updating"
    assert used <= set(mt.TEMPLATES), f"unregistered templates: {sorted(used - set(mt.TEMPLATES))}"

"""Rate limiting: classification, window behaviour, concurrency, identity keys, 429 shape, no leaks, no spoofing."""

from __future__ import annotations

import threading
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.ratelimit import MemoryBackend, classify, client_address, install, reset_rate_limits
from tests.api_helpers import Api, auth
from tests.helpers import World

ORG = uuid.UUID("11111111-1111-1111-1111-111111111111")
BASE = f"/organizations/{ORG}"
AGENT = 60  # default RATE_LIMIT_AGENT_PER_MINUTE
EXPORT = 120  # default RATE_LIMIT_EXPORT_PER_MINUTE


# ----------------------------------------------------------------------------------------------- classification
@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", f"{BASE}/branches/{ORG}/agent-runs", "agent"),
        ("POST", f"{BASE}/agent-runs/{ORG}/execute", "agent"),
        ("POST", f"{BASE}/agent-runs/{uuid.UUID(int=1)}/retry", "agent"),
        ("POST", f"{BASE}/agent-proposals/{ORG}/execute", "sensitive"),
        ("POST", f"{BASE}/invoices/{ORG}/refunds", "sensitive"),
        ("POST", f"{BASE}/invoices/{ORG}/payments", "sensitive"),
        ("POST", f"{BASE}/payroll/runs/{ORG}/finalize", "sensitive"),
        ("POST", f"{BASE}/customers/lookup", "sensitive"),
        ("POST", f"{BASE}/access/lookup", "sensitive"),
        ("POST", "/portal/enroll", "sensitive"),
        ("GET", f"{BASE}/reports/financial-summary/export.csv", "export"),
        ("GET", f"{BASE}/payroll/runs/{ORG}/export.csv", "export"),
        ("POST", f"{BASE}/appointments", "write"),
        ("PATCH", f"{BASE}/complaints/{ORG}", "write"),
        ("DELETE", f"{BASE}/anything", "write"),
        ("POST", "/something-else", "write"),
    ],
)
def test_routes_fall_into_the_documented_classes(method: str, path: str, expected: str) -> None:
    found = classify(method, path)
    assert found is not None and found[0] == expected


def test_plain_reads_have_no_class_and_the_organization_comes_from_the_path() -> None:
    assert classify("GET", f"{BASE}/appointments") is None
    assert classify("GET", "/me") is None
    found = classify("POST", f"{BASE}/appointments")
    assert found == ("write", ORG)
    assert classify("POST", "/organizations/not-a-uuid/appointments") == ("write", None)


# ---------------------------------------------------------------------------------------------------- backend
def test_a_window_allows_the_limit_then_refuses_with_retry_guidance_then_resets() -> None:
    store = MemoryBackend()
    results = [store.hit("k", 3, 60, now=100.0 + i) for i in range(3)]
    assert all(r.allowed for r in results)
    refused = store.hit("k", 3, 60, now=103.0)
    assert not refused.allowed and 55 <= refused.retry_after <= 60
    assert not store.hit("k", 3, 60, now=159.0).allowed
    # the oldest hit leaves the window at 160: one more is allowed, the next is not
    assert store.hit("k", 3, 60, now=160.5).allowed
    assert not store.hit("k", 3, 60, now=160.6).allowed
    # a whole window later everything is free again
    assert store.hit("k", 3, 60, now=400.0).allowed


def test_keys_are_independent() -> None:
    store = MemoryBackend()
    assert store.hit("a", 1, 60, now=0).allowed and not store.hit("a", 1, 60, now=1).allowed
    assert store.hit("b", 1, 60, now=1).allowed


def test_concurrent_requests_never_exceed_the_limit() -> None:
    store = MemoryBackend()
    allowed: list[bool] = []
    guard = threading.Lock()
    start = threading.Barrier(40)

    def worker() -> None:
        start.wait()
        verdict = store.hit("shared", 10, 60)
        with guard:
            allowed.append(verdict.allowed)

    threads = [threading.Thread(target=worker) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 10 and len(allowed) == 40


def test_idle_keys_are_evicted_so_memory_stays_bounded() -> None:
    store = MemoryBackend()
    store._SWEEP_AT = 50
    for i in range(200):
        store.hit(f"k{i}", 5, 60, now=0.0)
    store.hit("late", 5, 60, now=500.0)
    assert len(store._hits) < 50


# --------------------------------------------------------------------------------------------- a small app
def small_app(**overrides: Any) -> TestClient:
    settings = Settings(_env_file=None, **overrides)
    app = FastAPI()
    install(app, settings)

    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/things")
    def things() -> dict[str, str]:
        return {"ok": "yes"}

    @app.post("/api/v1/things")
    def make() -> dict[str, str]:
        return {"ok": "yes"}

    return TestClient(app)


def test_the_address_limit_answers_429_with_the_standard_envelope_and_retry_after() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_ip_per_minute=3)
    assert [c.get("/api/v1/things").status_code for _ in range(3)] == [200, 200, 200]
    refused = c.get("/api/v1/things")
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1
    error = refused.json()["error"]
    assert error["code"] == "rate_limited" and error["retry_after_seconds"] >= 1
    assert "request_id" in error


def test_health_probes_are_never_limited() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_ip_per_minute=1)
    assert all(c.get("/api/v1/health").status_code == 200 for _ in range(10))


def test_unsigned_writes_use_the_stricter_unauthenticated_bucket() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_unauth_per_minute=2)
    assert [c.post("/api/v1/things").status_code for _ in range(2)] == [200, 200]
    assert c.post("/api/v1/things").status_code == 429
    assert c.get("/api/v1/things").status_code == 200  # reads fall under the address limit only


def test_an_arbitrary_forwarded_for_header_cannot_evade_the_limit() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_ip_per_minute=3)
    codes = [
        c.get("/api/v1/things", headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code
        for i in range(5)
    ]
    assert codes == [200, 200, 200, 429, 429]


def test_behind_a_trusted_proxy_the_entry_the_proxy_appended_is_used() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_ip_per_minute=2, rate_limit_trusted_proxy_hops=1)
    # the client may prepend anything; the proxy appends the real peer last
    one = {"X-Forwarded-For": "6.6.6.6, 203.0.113.9"}
    other = {"X-Forwarded-For": "6.6.6.7, 203.0.113.10"}
    assert [c.get("/api/v1/things", headers=one).status_code for _ in range(3)] == [200, 200, 429]
    assert c.get("/api/v1/things", headers=other).status_code == 200


def test_client_address_ignores_a_malformed_forwarded_entry() -> None:
    class Req:
        client = type("C", (), {"host": "198.51.100.1"})()
        headers = {"x-forwarded-for": "not-an-ip"}

    assert client_address(Req(), 1) == "198.51.100.1"  # type: ignore[arg-type]
    assert client_address(Req(), 0) == "198.51.100.1"  # type: ignore[arg-type]


def test_it_can_be_switched_off() -> None:
    reset_rate_limits()
    c = small_app(rate_limit_enabled=False, rate_limit_ip_per_minute=1)
    assert all(c.get("/api/v1/things").status_code == 200 for _ in range(5))


# ------------------------------------------------------------------------------------------- the real app
def agent_calls(
    client: TestClient, world: World, keys: Any, who: Any, count: int, org: Any = None
) -> list[int]:
    url = f"/api/v1/organizations/{org or world.org_a}/agent-runs/{uuid.UUID(int=1)}/retry"
    return [client.post(url, headers=auth(keys, who)).status_code for _ in range(count)]


def test_the_agent_limit_is_per_user_and_does_not_touch_other_people(
    client: TestClient, world: World, api6: Api
) -> None:
    keys = api6.keys
    codes = agent_calls(client, world, keys, world.owner_a, AGENT + 1)
    assert 429 not in codes[:AGENT] and codes[AGENT] == 429
    # another signed-in person (same address, same organization) keeps their own allowance
    assert 429 not in agent_calls(client, world, keys, world.manager_a1, 3)
    # and the same person is still blocked on their next try
    assert agent_calls(client, world, keys, world.owner_a, 1) == [429]


def test_changing_the_organization_in_the_path_does_not_buy_a_fresh_allowance(
    client: TestClient, world: World, api6: Api
) -> None:
    keys = api6.keys
    codes = [
        agent_calls(client, world, keys, world.owner_a, 1, org=uuid.uuid4())[0]
        for _ in range(2 * AGENT + 5)
    ]
    # ten per (user, organization) can never be exceeded here, but the user-wide bucket (twice the limit) still bites
    assert codes[: 2 * AGENT].count(429) == 0 and codes[2 * AGENT :] == [429] * 5


def test_the_429_looks_the_same_for_real_and_unknown_organizations(
    client: TestClient, world: World, api6: Api
) -> None:
    keys = api6.keys
    real = agent_calls(client, world, keys, world.owner_a, AGENT + 1)
    assert real[-1] == 429
    real_body = client.post(
        f"/api/v1/organizations/{world.org_a}/agent-runs/{uuid.UUID(int=1)}/retry",
        headers=auth(keys, world.owner_a),
    ).json()["error"]
    reset_rate_limits()
    fake = uuid.uuid4()
    agent_calls(client, world, keys, world.owner_a, AGENT, org=fake)
    fake_body = client.post(
        f"/api/v1/organizations/{fake}/agent-runs/{uuid.UUID(int=1)}/retry",
        headers=auth(keys, world.owner_a),
    ).json()["error"]
    assert (real_body["code"], real_body["message"]) == (fake_body["code"], fake_body["message"])


def test_bad_tokens_exhaust_only_the_address_bucket_never_a_real_account(
    client: TestClient, world: World, api6: Api
) -> None:
    url = f"/api/v1/organizations/{world.org_a}/appointments"
    bad = {"Authorization": "Bearer not-a-real-token"}
    codes = [client.post(url, headers=bad, json={}).status_code for _ in range(35)]
    assert codes[:30].count(429) == 0 and codes[30:] == [429] * 5
    # a genuine signed-in person at the same address is unaffected by that
    good = client.post(url, headers=auth(api6.keys, world.owner_a), json={})
    assert good.status_code != 429


def test_the_429_carries_the_request_id_and_cors_headers(
    client: TestClient, world: World, api6: Api
) -> None:
    keys = api6.keys
    agent_calls(client, world, keys, world.owner_a, AGENT)
    response = client.post(
        f"/api/v1/organizations/{world.org_a}/agent-runs/{uuid.UUID(int=1)}/retry",
        headers={
            **auth(keys, world.owner_a),
            "Origin": "http://localhost:5173",
            "X-Request-ID": "abc123",
        },
    )
    assert response.status_code == 429
    assert response.headers["X-Request-ID"] == "abc123"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.json()["error"]["request_id"] == "abc123"


def test_sensitive_and_export_classes_have_their_own_allowance(
    client: TestClient, world: World, api6: Api
) -> None:
    keys = api6.keys
    export = f"/api/v1/organizations/{world.org_a}/expenses/export.csv"
    codes = [
        client.get(export, headers=auth(keys, world.owner_a)).status_code for _ in range(EXPORT + 1)
    ]
    assert codes[EXPORT] == 429 and 429 not in codes[:EXPORT]
    # exhausting exports does not block ordinary reads or the agent class
    assert (
        client.get(
            f"/api/v1/organizations/{world.org_a}/appointments", headers=auth(keys, world.owner_a)
        ).status_code
        != 429
    )
    assert 429 not in agent_calls(client, world, keys, world.owner_a, 2)


def test_the_documented_defaults_match_the_configuration() -> None:
    settings = Settings(_env_file=None)
    assert (settings.rate_limit_agent_per_minute, settings.rate_limit_export_per_minute) == (
        AGENT,
        EXPORT,
    )

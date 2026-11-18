from fastapi.testclient import TestClient


def test_health_returns_ok(plain_client: TestClient) -> None:
    response = plain_client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "salonos-api"
    assert set(body) == {"status", "service", "version", "environment", "time"}


def test_health_does_not_leak_secrets(plain_client: TestClient) -> None:
    text = plain_client.get("/api/v1/health").text.lower()

    for forbidden in ("password", "secret", "database_url", "key"):
        assert forbidden not in text


def test_cors_allows_configured_frontend_origin(plain_client: TestClient) -> None:
    response = plain_client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})

    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_cors_does_not_allow_other_origins(plain_client: TestClient) -> None:
    response = plain_client.get("/api/v1/health", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers


def test_unknown_route_uses_the_standard_error_shape(plain_client: TestClient) -> None:
    response = plain_client.get("/api/v1/nope")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"]
    assert response.headers["X-Request-ID"] == error["request_id"]


def test_ready_reports_not_ready_without_a_database_and_hides_details(
    plain_client: TestClient,
) -> None:
    response = plain_client.get("/api/v1/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "unavailable"}}


def test_ready_reports_ready_with_a_migrated_database(client: TestClient) -> None:
    response = client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}


def test_request_id_is_echoed_when_valid_and_replaced_when_not(plain_client: TestClient) -> None:
    ok = plain_client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert ok.headers["X-Request-ID"] == "abc123"
    bad = plain_client.get("/api/v1/health", headers={"X-Request-ID": "bad id\twith spaces"})
    assert bad.headers["X-Request-ID"] != "bad id\twith spaces"


def test_cors_preflight_allows_the_auth_and_scope_headers_the_frontend_sends(
    plain_client: TestClient,
) -> None:
    """Browsers preflight requests carrying Authorization / X-Organization-Id / X-Branch-Id."""
    response = plain_client.options(
        "/api/v1/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-organization-id,x-branch-id",
        },
    )

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    for header in ("authorization", "x-organization-id", "x-branch-id"):
        assert header in allowed


def test_cors_preflight_allows_the_idempotency_key_header_on_posts(
    plain_client: TestClient,
) -> None:
    """Billing and inventory POSTs send Idempotency-Key; without this the browser blocks them before they reach the API."""
    response = plain_client.options(
        "/api/v1/organizations/x/branches/y/goods-receipts",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,idempotency-key,x-organization-id",
        },
    )

    assert response.status_code == 200
    assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()

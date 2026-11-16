"""JWT verification: only correctly signed, unexpired tokens for the right audience/issuer pass."""

import http.server
import json
import threading
import time
import uuid
from collections.abc import Iterator

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import Settings
from app.core.errors import NotAuthenticatedError
from app.core.security import JWTVerifier
from tests.helpers import (
    TEST_AUDIENCE,
    TEST_ISSUER,
    KeyPair,
    make_token,
    make_verifier,
    new_key_pair,
)

SUB = uuid.uuid4()


@pytest.fixture(scope="module")
def keys() -> KeyPair:
    return new_key_pair()


def code_of(verifier: JWTVerifier, token: str) -> str:
    with pytest.raises(NotAuthenticatedError) as info:
        verifier.verify(token)
    return info.value.code


def test_valid_token_is_accepted(keys: KeyPair) -> None:
    token = make_token(
        keys, SUB, email="user@example.test", extra={"user_metadata": {"full_name": "Test User"}}
    )
    claims = make_verifier(keys).verify(token)
    assert claims.sub == SUB
    assert claims.email == "user@example.test"
    assert claims.full_name == "Test User"


def test_expired_token_is_rejected_with_specific_code(keys: KeyPair) -> None:
    assert code_of(make_verifier(keys), make_token(keys, SUB, expires_in=-60)) == "token_expired"


def test_wrong_audience_and_issuer_are_rejected(keys: KeyPair) -> None:
    verifier = make_verifier(keys)
    assert code_of(verifier, make_token(keys, SUB, audience="someone-else")) == "invalid_token"
    assert (
        code_of(verifier, make_token(keys, SUB, issuer="https://evil.example/auth/v1"))
        == "invalid_token"
    )


def test_token_signed_by_another_key_is_rejected(keys: KeyPair) -> None:
    attacker = new_key_pair()
    assert code_of(make_verifier(keys), make_token(attacker, SUB)) == "invalid_token"


def test_missing_required_claims_are_rejected(keys: KeyPair) -> None:
    verifier = make_verifier(keys)
    for claim in ("sub", "exp", "aud", "iat"):
        assert code_of(verifier, make_token(keys, SUB, omit=(claim,))) == "invalid_token", claim


def test_non_authenticated_roles_are_rejected(keys: KeyPair) -> None:
    verifier = make_verifier(keys)
    assert code_of(verifier, make_token(keys, SUB, role="anon")) == "invalid_token"
    assert code_of(verifier, make_token(keys, SUB, role="service_role")) == "invalid_token"


def test_malformed_subject_is_rejected(keys: KeyPair) -> None:
    assert code_of(make_verifier(keys), make_token(keys, "not-a-uuid")) == "invalid_token"


@pytest.mark.parametrize("garbage", ["", "abc", "a.b.c", "Bearer x", "eyJhbGciOiJub25lIn0.e30."])
def test_garbage_is_rejected(keys: KeyPair, garbage: str) -> None:
    assert code_of(make_verifier(keys), garbage) == "invalid_token"


def test_alg_none_is_rejected(keys: KeyPair) -> None:
    now = int(time.time())
    unsigned = jwt.encode(
        {
            "sub": str(SUB),
            "aud": TEST_AUDIENCE,
            "iss": TEST_ISSUER,
            "iat": now,
            "exp": now + 600,
            "role": "authenticated",
        },
        key="",
        algorithm="none",
    )
    assert code_of(make_verifier(keys), unsigned) == "invalid_token"


def test_hs256_downgrade_is_rejected_when_no_secret_is_configured(keys: KeyPair) -> None:
    """Classic algorithm-confusion attack: sign HS256 using the public key bytes as the secret."""
    now = int(time.time())
    forged = jwt.encode(
        {
            "sub": str(SUB),
            "aud": TEST_AUDIENCE,
            "iss": TEST_ISSUER,
            "iat": now,
            "exp": now + 600,
            "role": "authenticated",
        },
        key="attacker-chosen-secret-value-1234567890",
        algorithm="HS256",
    )
    assert code_of(make_verifier(keys), forged) == "invalid_token"


def test_hs256_is_accepted_only_with_the_configured_legacy_secret(keys: KeyPair) -> None:
    secret = "legacy-shared-secret-value-0123456789abcdef"
    now = int(time.time())
    payload = {
        "sub": str(SUB),
        "aud": TEST_AUDIENCE,
        "iss": TEST_ISSUER,
        "iat": now,
        "exp": now + 600,
        "role": "authenticated",
    }
    verifier = make_verifier(keys, hs256_secret=secret)
    assert verifier.verify(jwt.encode(payload, secret, algorithm="HS256")).sub == SUB
    assert (
        code_of(verifier, jwt.encode(payload, secret + "x", algorithm="HS256")) == "invalid_token"
    )


def test_unconfigured_verifier_rejects_everything() -> None:
    verifier = JWTVerifier(issuer=None, audience=TEST_AUDIENCE)
    key = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(
        {
            "sub": str(SUB),
            "aud": TEST_AUDIENCE,
            "iat": 1,
            "exp": int(time.time()) + 600,
            "role": "authenticated",
        },
        key,
        algorithm="ES256",
    )
    assert code_of(verifier, token) == "invalid_token"


# --- the real key-fetching path: JWKS over HTTP (what a hosted Supabase project uses) -------------------


def _serve_jwks(
    public_key: ec.EllipticCurvePublicKey, kid: str, path: str
) -> tuple[http.server.HTTPServer, str]:
    jwk = jwt.algorithms.ECAlgorithm.to_jwk(public_key, as_dict=True)
    jwk.update({"kid": kid, "use": "sig", "alg": "ES256"})
    body = json.dumps({"keys": [jwk]}).encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            status = 200 if self.path == path else 404
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body if status == 200 else b"{}")

        def log_message(self, *args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


@pytest.fixture
def jwks_project(keys: KeyPair) -> Iterator[tuple[str, str]]:
    server, base = _serve_jwks(keys.public_key, "test-key-1", "/auth/v1/.well-known/jwks.json")
    yield base, "test-key-1"
    server.shutdown()


def test_verifier_fetches_signing_keys_from_the_projects_jwks_endpoint(
    keys: KeyPair, jwks_project: tuple[str, str]
) -> None:
    base, kid = jwks_project
    verifier = JWTVerifier.from_settings(Settings(_env_file=None, supabase_url=base))
    token = make_token(keys, SUB, issuer=f"{base}/auth/v1", headers={"kid": kid})
    assert verifier.verify(token).sub == SUB


def test_jwks_verification_rejects_forged_and_unknown_keys(
    keys: KeyPair, jwks_project: tuple[str, str]
) -> None:
    base, kid = jwks_project
    verifier = JWTVerifier.from_settings(Settings(_env_file=None, supabase_url=base))
    issuer = f"{base}/auth/v1"
    forged = make_token(
        new_key_pair(), SUB, issuer=issuer, headers={"kid": kid}
    )  # right kid, wrong key
    assert code_of(verifier, forged) == "invalid_token"
    unknown = make_token(keys, SUB, issuer=issuer, headers={"kid": "rotated-away"})
    assert code_of(verifier, unknown) == "invalid_token"
    wrong_issuer = make_token(
        keys, SUB, issuer="https://evil.example/auth/v1", headers={"kid": kid}
    )
    assert code_of(verifier, wrong_issuer) == "invalid_token"


def test_jwks_url_can_be_overridden_when_a_project_publishes_keys_elsewhere(keys: KeyPair) -> None:
    server, base = _serve_jwks(keys.public_key, "alt-key", "/auth/v1/jwks")
    try:
        settings = Settings(
            _env_file=None, supabase_url=base, supabase_jwks_url=f"{base}/auth/v1/jwks"
        )
        assert settings.jwks_url == f"{base}/auth/v1/jwks"
        token = make_token(keys, SUB, issuer=f"{base}/auth/v1", headers={"kid": "alt-key"})
        assert JWTVerifier.from_settings(settings).verify(token).sub == SUB
        # With the default path the same project would 404 and every token would be rejected safely.
        default = JWTVerifier.from_settings(Settings(_env_file=None, supabase_url=base))
        assert code_of(default, token) == "invalid_token"
    finally:
        server.shutdown()

"""JWT verification: only correctly signed, unexpired tokens for the right audience/issuer pass."""

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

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

"""Supabase JWT verification.

The backend verifies every access token independently. Nothing a client sends (user id,
organization id, branch id, role) is trusted until it has been checked against the verified token
and the database.

Supported signing:
  * Asymmetric keys (ES256 / RS256 / EdDSA) via the project's JWKS endpoint  -> default for Supabase
  * Legacy shared secret (HS256) only when SUPABASE_JWT_SECRET is configured

The `none` algorithm is never accepted, and the algorithm in the token header cannot downgrade an
asymmetric project to HS256 (no secret is configured in that case).
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import jwt
from jwt import PyJWKClient

from app.core.config import Settings
from app.core.errors import NotAuthenticatedError

logger = logging.getLogger(__name__)

ASYMMETRIC_ALGORITHMS = ("ES256", "RS256", "EdDSA")
SYMMETRIC_ALGORITHM = "HS256"


@dataclass(frozen=True)
class TokenClaims:
    """The verified identity extracted from an access token."""

    sub: uuid.UUID
    email: str | None
    full_name: str | None
    phone: str | None
    expires_at: int


class SigningKeyProvider(Protocol):
    def get_key(self, token: str) -> Any: ...


class JWKSKeyProvider:
    """Fetches (and caches) signing keys from the Supabase JWKS endpoint."""

    def __init__(self, jwks_url: str) -> None:
        self._client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=5)

    def get_key(self, token: str) -> Any:
        return self._client.get_signing_key_from_jwt(token).key


class JWTVerifier:
    def __init__(
        self,
        *,
        issuer: str | None,
        audience: str,
        leeway_seconds: int = 10,
        key_provider: SigningKeyProvider | None = None,
        hs256_secret: str | None = None,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway_seconds
        self._key_provider = key_provider
        self._hs256_secret = hs256_secret

    @classmethod
    def from_settings(cls, settings: Settings) -> "JWTVerifier":
        provider = JWKSKeyProvider(settings.jwks_url) if settings.jwks_url else None
        secret = (
            settings.supabase_jwt_secret.get_secret_value()
            if settings.supabase_jwt_secret
            else None
        )
        return cls(
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            leeway_seconds=settings.jwt_leeway_seconds,
            key_provider=provider,
            hs256_secret=secret,
        )

    def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise NotAuthenticatedError("Invalid access token.", code="invalid_token") from exc

        algorithm = header.get("alg")
        try:
            key = self._resolve_key(token, algorithm)
            payload = jwt.decode(
                token,
                key=key,
                algorithms=[str(algorithm)],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={
                    "require": ["exp", "sub", "aud", "iat"],
                    "verify_iss": self._issuer is not None,
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise NotAuthenticatedError(
                "The access token has expired.", code="token_expired"
            ) from exc
        except NotAuthenticatedError:
            raise
        except jwt.PyJWTError as exc:
            logger.info("JWT rejected: %s", type(exc).__name__)
            raise NotAuthenticatedError("Invalid access token.", code="invalid_token") from exc

        return self._to_claims(payload)

    def _resolve_key(self, token: str, algorithm: object) -> Any:
        if algorithm in ASYMMETRIC_ALGORITHMS:
            if self._key_provider is None:
                raise NotAuthenticatedError(
                    "Authentication is not configured.", code="invalid_token"
                )
            return self._key_provider.get_key(token)
        if algorithm == SYMMETRIC_ALGORITHM:
            if not self._hs256_secret:
                raise NotAuthenticatedError("Invalid access token.", code="invalid_token")
            return self._hs256_secret
        raise NotAuthenticatedError("Invalid access token.", code="invalid_token")

    @staticmethod
    def _to_claims(payload: dict[str, Any]) -> TokenClaims:
        # Anonymous (publishable-key) tokens and service tokens must not authenticate users.
        if payload.get("role") != "authenticated":
            raise NotAuthenticatedError("Invalid access token.", code="invalid_token")
        try:
            subject = uuid.UUID(str(payload["sub"]))
        except ValueError as exc:
            raise NotAuthenticatedError("Invalid access token.", code="invalid_token") from exc
        metadata = payload.get("user_metadata")
        meta: dict[str, Any] = metadata if isinstance(metadata, dict) else {}
        full_name = meta.get("full_name") or meta.get("name")
        return TokenClaims(
            sub=subject,
            email=payload.get("email") if isinstance(payload.get("email"), str) else None,
            full_name=str(full_name) if full_name else None,
            phone=payload.get("phone") if isinstance(payload.get("phone"), str) else None,
            expires_at=int(payload["exp"]),
        )

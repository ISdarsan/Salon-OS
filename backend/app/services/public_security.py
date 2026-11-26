"""Small security helpers for the anonymous booking path: phone normalisation, keyed hashes, signed manage links.

* A phone number is accepted only as E.164 (`+` and 8 to 15 digits, spaces, dashes and brackets allowed). No country is
  guessed; a number without `+` is refused (decision D-040).
* One-time codes and client addresses are stored only as HMAC-SHA256 digests under a server secret.
* A manage link is `<payload>.<signature>` with an expiry; it names exactly one appointment and one purpose.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.errors import UnprocessableError

_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
_DEV_SECRET = "salonos-local-development-link-secret-not-for-production"  # noqa: S105 - local/test only; Settings requires a real secret elsewhere


class InvalidLinkError(Exception):
    """The link is malformed, forged or expired. Callers answer with one generic 404, never the reason."""


def normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[ ().-]", "", raw.strip())
    if not _E164.match(cleaned):
        raise UnprocessableError("Enter the phone number with its country code, like +14155550123.")
    return cleaned


def _secret(settings: Settings) -> bytes:
    if settings.public_link_secret is not None:
        return settings.public_link_secret.get_secret_value().encode()
    if settings.environment in ("local", "test"):
        return _DEV_SECRET.encode()
    raise RuntimeError(
        "PUBLIC_LINK_SECRET is not set"
    )  # unreachable: Settings refuses this combination


def _digest(settings: Settings, *parts: str) -> str:
    return hmac.new(_secret(settings), "|".join(parts).encode(), hashlib.sha256).hexdigest()


def new_code() -> str:
    """Six digits from the operating system's secure generator."""
    return f"{secrets.randbelow(1_000_000):06d}"


def code_hash(settings: Settings, challenge_phone: str, code: str) -> str:
    # Bound to the phone number: a code for one number cannot verify another.
    return _digest(settings, "otp", challenge_phone, code)


def address_key(settings: Settings, address: str) -> str:
    return _digest(settings, "ip", address)


def sign_manage_token(settings: Settings, appointment_id: uuid.UUID, expires_at: datetime) -> str:
    payload = json.dumps(
        {"a": str(appointment_id), "e": int(expires_at.timestamp()), "p": "manage"},
        separators=(",", ":"),
    ).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"{body}.{_digest(settings, 'manage', body)}"


def read_manage_token(settings: Settings, token: str, now: datetime | None = None) -> uuid.UUID:
    try:
        body, _, signature = token.partition(".")
        if (
            not body
            or not signature
            or not hmac.compare_digest(signature, _digest(settings, "manage", body))
        ):
            raise InvalidLinkError
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if data.get("p") != "manage" or int(data["e"]) < int(
            (now or datetime.now(UTC)).timestamp()
        ):
            raise InvalidLinkError
        return uuid.UUID(str(data["a"]))
    except InvalidLinkError:
        raise
    except Exception as exc:  # any malformed input is just "invalid"
        raise InvalidLinkError from exc

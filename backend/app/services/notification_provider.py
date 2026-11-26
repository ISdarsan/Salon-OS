"""Delivery of one-time codes and outbox messages.

Only a FAKE provider exists (decision D-038). It sends nothing anywhere: it keeps what it was asked to send in memory so
tests can read it, and it logs only that a message was handled, never a code, a link or a phone number. `get_provider`
refuses to hand it out in production, and `Settings` refuses to start with public booking enabled there, so the fake
cannot be switched on by accident. A real provider is a later, separately approved change (it needs a paid service).
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import text

from app.core.config import Settings
from app.db.session import Database

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Message:
    phone: str
    kind: str
    payload: dict[str, object]


class Provider(Protocol):
    def send_code(self, phone: str, code: str) -> None: ...
    def send_message(self, message: Message) -> None: ...


@dataclass
class FakeProvider:
    """Test-only. Holds codes and messages in memory; reachable only through this object."""

    codes: dict[str, list[str]] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def send_code(self, phone: str, code: str) -> None:
        with self._lock:
            self.codes.setdefault(phone, []).append(code)
        logger.info("one-time code handled by the fake provider")  # never the code or the number

    def send_message(self, message: Message) -> None:
        with self._lock:
            self.messages.append(message)
        logger.info("message handled by the fake provider", extra={"kind": message.kind})

    def last_code(self, phone: str) -> str:
        return self.codes[phone][-1]

    def reset(self) -> None:
        with self._lock:
            self.codes.clear()
            self.messages.clear()


_fake = FakeProvider()


def get_provider(settings: Settings) -> Provider:
    if settings.environment == "production":
        raise RuntimeError("The fake notification provider cannot be used in production.")
    return _fake


def fake_provider() -> FakeProvider:
    return _fake


def process_outbox(database: Database, provider: Provider, *, limit: int = 100) -> int:
    """Hand pending outbox rows to the provider. Run by a job (owner connection), never by a request."""
    sent = 0
    with database.admin_connection() as connection:
        rows = connection.execute(
            text(
                "SELECT id, kind, recipient_phone, payload FROM salonos.notification_outbox "
                "WHERE status = 'pending' AND available_at <= now() ORDER BY created_at LIMIT :n "
                "FOR UPDATE SKIP LOCKED"
            ),
            {"n": limit},
        ).all()
        for row_id, kind, phone, payload in rows:
            try:
                if phone:
                    provider.send_message(Message(phone=phone, kind=kind, payload=dict(payload)))
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET status = 'sent', sent_at = :t, "
                        "attempts = attempts + 1 WHERE id = :i"
                    ),
                    {"t": datetime.now(UTC), "i": row_id},
                )
                sent += 1
            except Exception:
                logger.exception("outbox delivery failed", extra={"kind": kind})
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET attempts = attempts + 1, "
                        "status = CASE WHEN attempts + 1 >= 5 THEN 'failed' ELSE status END, "
                        "available_at = now() + interval '5 minutes' WHERE id = :i"
                    ),
                    {"i": row_id},
                )
        connection.commit()
    return sent

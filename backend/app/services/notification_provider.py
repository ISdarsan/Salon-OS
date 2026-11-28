"""Delivery of one-time codes and outbox messages.

Only a FAKE provider exists (decision D-038). It sends nothing anywhere: it keeps what it was asked to send in memory so
tests can read it, and it logs only that a message was handled, never a code, a link or a phone number. `get_provider`
refuses to hand it out in production, and `Settings` refuses to start with public booking enabled there, so the fake
cannot be switched on by accident. A real provider is a later, separately approved change (it needs a paid service).
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import text

from app.core.config import Settings
from app.db.session import Database
from app.services.message_templates import is_approved

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Message:
    """What a provider is asked to send. `idempotency_key` is what makes a retry safe: a provider that has already
    accepted a key must not send it again (real SMS and WhatsApp providers offer this; the fake one does the same)."""

    phone: str
    kind: str
    payload: dict[str, object]
    template: str = ""
    category: str = "transactional"
    idempotency_key: str = ""


class Provider(Protocol):
    # A real provider sets this True: it is then never handed a message whose template the owner has not approved.
    requires_approved_templates: bool

    def send_code(self, phone: str, code: str) -> None: ...
    def send_message(self, message: Message) -> None: ...


@dataclass
class FakeProvider:
    """Test-only. Holds codes and messages in memory; reachable only through this object."""

    codes: dict[str, list[str]] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)
    duplicates: int = 0
    requires_approved_templates: bool = (
        False  # sends nothing anywhere, so drafts may flow through it
    )
    _seen: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def send_code(self, phone: str, code: str) -> None:
        with self._lock:
            self.codes.setdefault(phone, []).append(code)
        logger.info("one-time code handled by the fake provider")  # never the code or the number

    def send_message(self, message: Message) -> None:
        with self._lock:
            if message.idempotency_key and message.idempotency_key in self._seen:
                self.duplicates += (
                    1  # already accepted: a retry after a lost acknowledgement must not send twice
                )
                return
            if message.idempotency_key:
                self._seen.add(message.idempotency_key)
            self.messages.append(message)
        logger.info("message handled by the fake provider", extra={"kind": message.kind})

    def last_code(self, phone: str) -> str:
        return self.codes[phone][-1]

    def reset(self) -> None:
        with self._lock:
            self.codes.clear()
            self.messages.clear()
            self._seen.clear()
            self.duplicates = 0


_fake = FakeProvider()


def get_provider(settings: Settings) -> Provider:
    if settings.environment == "production":
        raise RuntimeError("The fake notification provider cannot be used in production.")
    return _fake


def fake_provider() -> FakeProvider:
    return _fake


# Waiting time before the next attempt, by number of attempts so far; after MAX_ATTEMPTS the message is marked failed.
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1))
MAX_ATTEMPTS = 5


def process_outbox(
    database: Database, provider: Provider, *, limit: int = 100, now: datetime | None = None
) -> int:
    """Hand pending outbox rows to the provider, one row per transaction. Run by the worker (owner connection).

    * A row is claimed with FOR UPDATE SKIP LOCKED, so two workers never take the same row.
    * A marketing row is checked for consent AGAIN here (and the customer's current number is used): an opt-out
      between queueing and sending wins. Such a row becomes `suppressed`, never sent.
    * Every send carries the row's idempotency key (or `outbox:<id>`). If the provider accepted the message but the
      acknowledgement was lost, the retry carries the same key and the provider does not send twice.
    * A failure keeps the row pending with a growing delay (1, 5, 15 minutes, 1 hour); the fifth failure marks it failed.
      Only the exception class is stored, never a number, a code or a link.
    """
    now = now or datetime.now(UTC)
    handled = 0
    for _ in range(limit):
        with database.admin_connection() as connection:
            row = connection.execute(
                text(
                    "SELECT id, organization_id, kind, category, template, customer_id, recipient_phone, payload, "
                    "idempotency_key, attempts FROM salonos.notification_outbox "
                    "WHERE status = 'pending' AND available_at <= :now ORDER BY available_at, created_at "
                    "LIMIT 1 FOR UPDATE SKIP LOCKED"
                ),
                {"now": now},
            ).one_or_none()
            if row is None:
                return handled
            (row_id, org, kind, category, template, customer, phone, payload, key, attempts) = row
            if category == "marketing":
                current = connection.execute(
                    text(
                        "SELECT c.phone_e164, salonos_private.marketing_consent_ok(c.organization_id, c.id) "
                        "FROM salonos.customers c WHERE c.organization_id = :o AND c.id = :c AND c.status = 'active'"
                    ),
                    {"o": org, "c": customer},
                ).one_or_none()
                reason = (
                    "no_customer"
                    if current is None
                    else "no_phone"
                    if not current[0]
                    else "consent_withdrawn"
                    if not current[1]
                    else None
                )
                if reason is not None:
                    connection.execute(
                        text(
                            "UPDATE salonos.notification_outbox SET status = 'suppressed', suppressed_reason = :r "
                            "WHERE id = :i"
                        ),
                        {"r": reason, "i": row_id},
                    )
                    connection.commit()
                    handled += 1
                    continue
                phone = current[0] if current else phone
            if getattr(provider, "requires_approved_templates", False) and not is_approved(
                template
            ):
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET status = 'suppressed', "
                        "suppressed_reason = 'template_not_approved' WHERE id = :i"
                    ),
                    {"i": row_id},
                )
                connection.commit()
                handled += 1
                continue
            if not phone:
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET status = 'suppressed', "
                        "suppressed_reason = 'no_phone' WHERE id = :i"
                    ),
                    {"i": row_id},
                )
                connection.commit()
                handled += 1
                continue
            try:
                if phone:
                    provider.send_message(
                        Message(
                            phone=phone,
                            kind=kind,
                            payload=dict(payload),
                            template=template,
                            category=category,
                            idempotency_key=key or f"outbox:{row_id}",
                        )
                    )
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET status = 'sent', sent_at = :t, "
                        "attempts = attempts + 1, last_error = NULL WHERE id = :i"
                    ),
                    {"t": now, "i": row_id},
                )
            except Exception as error:
                logger.error("outbox delivery failed: %s (%s)", kind, type(error).__name__)
                failed = attempts + 1 >= MAX_ATTEMPTS
                delay = BACKOFF[min(attempts, len(BACKOFF) - 1)]
                connection.execute(
                    text(
                        "UPDATE salonos.notification_outbox SET attempts = attempts + 1, last_error = :e, "
                        "status = :s, available_at = :a WHERE id = :i"
                    ),
                    {
                        "e": type(error).__name__[:200],
                        "s": "failed" if failed else "pending",
                        "a": now + delay,
                        "i": row_id,
                    },
                )
            connection.commit()
            handled += 1
    return handled

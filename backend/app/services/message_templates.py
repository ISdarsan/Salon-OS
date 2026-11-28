"""Customer message templates: every one is a DRAFT until the owner approves it.

A template here is a KEY and its purpose, never wording: the provider account owns the text (D-061), and Indian SMS needs the
owner to register each template with the chosen provider. Nothing is invented. Until the owner approves a template (adds
its key to `APPROVED`, after registering it with the provider) a provider that sets `requires_approved_templates` is never
handed a message that uses it: the message is `suppressed` with the reason `template_not_approved`, not sent and not lost.

The development provider does not require approval (it sends nothing anywhere), so tests and the demo still run."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class TemplateInfo:
    key: str
    category: str  # transactional or marketing
    purpose: str
    status: str = "draft"  # draft until the owner approves the wording with the provider


TEMPLATES: Final[dict[str, TemplateInfo]] = {
    t.key: t
    for t in (
        TemplateInfo(
            "booking_requested",
            "transactional",
            "Tells the customer their booking request was received",
        ),
        TemplateInfo(
            "booking_cancelled", "transactional", "Tells the customer their booking was cancelled"
        ),
        TemplateInfo(
            "booking_expired", "transactional", "Tells the customer an unconfirmed request expired"
        ),
        TemplateInfo(
            "booking_staff_changed", "transactional", "S2: the stylist for a booking changed"
        ),
        TemplateInfo(
            "complaint_followup", "transactional", "S3: follow-up after a complaint was opened"
        ),
        TemplateInfo(
            "review_link", "transactional", "A single-use link to review a completed visit"
        ),
        TemplateInfo(
            "winback", "marketing", "Admin-queued 'we miss you' message (needs marketing consent)"
        ),
        TemplateInfo(
            "winback_offer",
            "marketing",
            "S5: win-back offer with open slots (needs marketing consent)",
        ),
    )
}

# Owner decision: a key is added here only after the owner has approved the wording and registered it with the provider.
APPROVED: Final[frozenset[str]] = frozenset()


def status_of(template: str) -> str:
    """'approved' only for a key the owner approved; an unknown key is a draft too (nothing is sent on a guess)."""
    return "approved" if template in APPROVED else "draft"


def is_approved(template: str) -> bool:
    return status_of(template) == "approved"

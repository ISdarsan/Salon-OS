"""The model's part in a scenario case (Stage 10, C4 fixes): ranking, explaining and drafting.

CODE already decided the facts (the case findings) and what is proposed. The model is given those findings and may only
rank them, explain them in one sentence each and write DRAFT wording. Everything it says passes the same validation as
every other agent step (unknown refs, numbers not in the facts, forbidden phrases), and a rejected text is replaced by the
code's own sentence and marked `source: code`. Drafts are drafts for the owner to approve: nothing is sent from here.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.agents.business.common import Confidence
from app.services.agents.business.llm_step import Candidate, DraftDecision, reason
from app.services.agents.runtime import AgentRuntime
from app.services.llm.errors import LLMInvalidOutputError, LLMUnavailableError

MAX_ITEMS = 8
# A draft must not promise money or goods, and must not carry links or addresses (code enforces, the model is told too).
NO_PROMISES = (
    re.compile(
        r"\b(refund\w*|compensat\w*|discount\w*|voucher\w*|coupon\w*|promis\w*|guarantee\w*|reimburs\w*|"
        r"credit\w*|complimentary|on the house)\b",
        re.I,
    ),
    re.compile(r"https?://|www\.|\S+@\S+\.\S+", re.I),
)
DRAFT_NOTE = "Draft wording for the owner to approve. Nothing is sent from this step."


def _one(
    ref: str, kind: str, facts: dict[str, Any], baseline: str, conf: Confidence = "medium"
) -> Candidate:
    return Candidate(
        ref=ref, kind=kind, facts=facts, baseline=baseline, code_confidence=conf, can_propose=False
    )


def _s1(f: dict[str, Any], agent: str) -> tuple[str, list[Candidate], str]:
    facts = {
        "product": f["product_name"],
        "counted_on_shelf": f["counted_units"],
        "ledger_quantity": f["ledger_quantity"],
        "difference": f["difference"],
        "source": f["source"],
        "caveat": f["caveat"],
    }
    base = f"The shelf shows {f['counted_units']} and the ledger {f['ledger_quantity']} of {f['product_name']}."
    task = (
        "Explain what this gap could mean and what a person should check on the shelf before changing the ledger."
        if agent == "inventory"
        else "Say whether a gap like this is worth a quality review (usage or wastage) given that you only have this one count."
    )
    return task, [_one("c1", "shelf_gap", facts, base)], ""


def _s2(f: dict[str, Any], agent: str) -> tuple[str, list[Candidate], str]:
    bookings = f["appointments"][:MAX_ITEMS]
    if agent == "scheduling":
        cands = [
            _one(
                f"a{i + 1}",
                "booking_without_stylist",
                {
                    "starts_at": b["starts_at"],
                    "stylists_free": len(b["candidate_staff_ids"]),
                    "reason": f["reason"],
                },
                f"Booking at {b['starts_at']}: {len(b['candidate_staff_ids'])} stylist(s) free.",
                "high",
            )
            for i, b in enumerate(bookings)
        ]
        return (
            "Rank these bookings by how urgently a person must arrange cover; say plainly where nobody is free.",
            cands,
            "",
        )
    uncovered = sum(1 for b in f["appointments"] if not b["candidate_staff_ids"])
    facts = {
        "affected_bookings": len(f["appointments"]),
        "bookings_without_cover": uncovered,
        "reason": f["reason"],
    }
    base = f"{len(f['appointments'])} booking(s) are affected."
    task = (
        "Write ONE short, calm draft message to the affected customers saying their stylist is unavailable and a "
        "colleague will confirm the new arrangement. Put that message in the 'draft' field; 'note' is only one sentence on why. Do not name times, prices or compensation."
    )
    return task, [_one("n1", "customer_notice", facts, base)], "draft"


def _s3(f: dict[str, Any], agent: str) -> tuple[str, list[Candidate], str]:
    facts = {"rating": f["rating"], "category": f["category"] or "not categorised"}
    base = f"A {f['rating']}-star rating opened a complaint."
    if agent == "quality":
        return (
            "Say how seriously to take this single low rating and what to look at to see whether it is part of a pattern.",
            [_one("c1", "low_rating", facts, base)],
            "",
        )
    task = (
        "Write ONE short draft follow-up to the customer: thank them, say sorry their visit fell short and that a "
        "colleague will contact them. Do not offer anything or admit fault for a cause."
    )
    return task, [_one("c1", "customer_followup", facts, base)], "draft"


def _s4(f: dict[str, Any], agent: str) -> tuple[str, list[Candidate], str]:
    facts = {
        "product": f["product_name"],
        "needed_for_coming_bookings": f["needed"],
        "on_hand": f["on_hand"],
        "shortfall": f["shortfall"],
        "unit": f["unit"],
        "bookings": f["bookings"],
        "window_days": f["window_days"],
    }
    base = f"{f['product_name']}: needs {f['needed']} {f['unit']}, {f['on_hand']} in stock."
    task = (
        "Explain how urgent the shortfall is and what a purchasing person must confirm before ordering (supplier, "
        "lead time and cost are NOT known to you)."
        if agent == "inventory"
        else "Explain which bookings are exposed and why a person should look before those days."
    )
    return task, [_one("c1", "product_shortfall", facts, base)], ""


def _s5(f: dict[str, Any], agent: str) -> tuple[str, list[Candidate], str]:
    if agent == "scheduling":
        cands = [
            _one(f"s{i + 1}", "open_slot", {"slot": s}, f"Open slot {s}.", "high")
            for i, s in enumerate(f["open_slots"][:MAX_ITEMS])
        ]
        return (
            "Rank these verified open slots by which to offer first (earlier is not always better).",
            cands,
            "",
        )
    cands = [
        _one(
            f"c{i + 1}",
            "customer_at_risk",
            {
                "days_since_last_visit": c["days_since"],
                "rule_result": c["reason"],
                "marketing_consent": c["marketing_consent"],
            },
            f"{c['days_since']} days since the last visit.",
            "medium",
        )
        for i, c in enumerate(f["customers"][:MAX_ITEMS])
    ]
    task = (
        "Rank who to contact first. For a customer with marketing_consent true write a short friendly draft inviting "
        "them back to book; leave the draft empty when consent is false. The message goes in the 'draft' field; 'note' is only one sentence on why. Do not mention prices or discounts."
    )
    return task, cands, "draft"


_BUILDERS = {"S1": _s1, "S2": _s2, "S3": _s3, "S4": _s4, "S5": _s5}


def reason_about_case(rt: AgentRuntime, role: str, case: dict[str, Any]) -> dict[str, Any]:
    """The model's ranking, explanation and drafts for this agent's part of the case."""
    task, candidates, kind = _BUILDERS[case["scenario"]](case["findings"], rt.agent_key)
    try:
        reasoned = reason(
            rt,
            role=role,
            task=task,
            context={"scenario": case["scenario"], "title": case["title"]},
            candidates=candidates,
            sensitivity="personal",  # staff and customer facts: a hosted provider never gets this by default
            decision_model=DraftDecision,
            extra_rules=(
                "The facts are computed by code and are already decided; do not re-derive or dispute them. "
                "A draft is wording only, for a person to approve; never promise, offer or claim anything was done. "
                + (
                    'When the task asks for a draft, put the wording in the "draft" field of that judgement (never in "note").'
                    if kind == "draft"
                    else "Leave the draft field empty."
                )
            ),
            forbidden=NO_PROMISES,
        )
    except (LLMUnavailableError, LLMInvalidOutputError) as exc:
        # The model is down or answered badly: the case keeps its code findings and proposal; this part says so plainly.
        return {
            "scenario": case["scenario"],
            "task": task,
            "summary": " ".join(c.baseline for c in candidates)[:400],
            "items": [
                {
                    "ref": c.ref,
                    "kind": c.kind,
                    "priority": "normal",
                    "note": c.baseline,
                    "uncertainty": "",
                    "confidence": c.code_confidence,
                    "draft": None,
                    "source": "code",
                }
                for c in candidates
            ],
            "draft_status": None,
            "reasoning": {"mode": "unavailable", "summary_source": "code", "error_code": exc.code},
        }
    by_ref = {c.ref: c for c in candidates}
    items = [
        {
            "ref": ref,
            "kind": by_ref[ref].kind,
            "priority": a.priority,
            "note": a.note,
            "uncertainty": a.uncertainty,
            "confidence": a.confidence,
            "draft": a.draft if kind == "draft" else None,
            "source": a.source,
        }
        for ref, a in sorted(reasoned.analysis.items(), key=lambda kv: reasoned.rank(kv[0], 0))
    ]
    return {
        "scenario": case["scenario"],
        "task": task,
        "summary": reasoned.summary or " ".join(c.baseline for c in candidates)[:400],
        "items": items,
        "draft_status": DRAFT_NOTE if kind == "draft" else None,
        "reasoning": reasoned.meta.model_dump(mode="json"),
    }

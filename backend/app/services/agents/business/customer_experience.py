"""Customer Experience Agent: unresolved complaints and unanswered low reviews for ONE branch, with follow-up
suggestions and message DRAFTS for a person to review.

It never sends anything, issues a refund or discount, or promises compensation (drafts contain no offer and no
commitment beyond "we are looking into it"). It shares only the minimum about a customer: an id and a first name, plus a
short, truncated subject for the authorized reader. It does not guess customer preferences.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select

from app.core.permissions import Perm
from app.models import Complaint, ComplaintCategory, Customer, Review, ReviewResponse, Service
from app.services.agents.business.case_support import CASE_TOOL_KEY, with_case
from app.services.agents.business.common import (
    AgentReport,
    Confidence,
    Freshness,
    ItemAnalysis,
    Limitation,
    Strict,
    limit_items,
    now,
    tool_or_limitation,
)
from app.services.agents.business.llm_step import (
    Candidate,
    DraftDecision,
    Reasoned,
    ToolSelection,
    attach_and_order,
    plan_tools,
    reason,
)
from app.services.agents.business.quality import OPEN_STATES
from app.services.agents.registry import (
    ActionSpec,
    AgentDefinition,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime
from app.services.review_service import LOW_RATING

KEY = "customer_experience"
MAX_ISSUES = 20


def _first_name(full_name: str | None) -> str | None:
    if not full_name or not full_name.strip():
        return None
    return full_name.strip().split()[0][:40]


# ----------------------------------------------------------------------------------------------- tools (read only)
def open_complaints(call: ToolInvocation) -> dict[str, Any]:
    rows = call.session.execute(
        select(
            Complaint.id,
            Complaint.customer_id,
            ComplaintCategory.name,
            Complaint.priority,
            Complaint.status,
            Complaint.subject,
            Complaint.submitted_at,
            Complaint.due_at,
            Customer.full_name,
        )
        .join(ComplaintCategory, ComplaintCategory.id == Complaint.category_id)
        .outerjoin(Customer, Customer.id == Complaint.customer_id)
        .where(
            Complaint.organization_id == call.organization_id,
            Complaint.branch_id == call.branch_id,
            Complaint.status.in_(OPEN_STATES),
        )
        .order_by(Complaint.submitted_at)
        .limit(100)
    ).all()
    read_at = datetime.now(UTC)
    return {
        "as_of": read_at.isoformat(),
        "complaints": [
            {
                "id": str(r[0]),
                "customer_id": str(r[1]),
                "category": r[2],
                "priority": r[3],
                "status": r[4],
                "subject": r[5][:120],
                "age_days": max(0, (read_at - r[6]).days),
                "overdue": bool(r[7] and r[7] < read_at),
                "first_name": _first_name(r[8]),
            }
            for r in rows
        ],
    }


def low_reviews(call: ToolInvocation) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=int(call.arguments.get("window_days", 30)))
    answered = select(ReviewResponse.review_id).where(
        ReviewResponse.organization_id == call.organization_id
    )
    rows = call.session.execute(
        select(
            Review.id,
            Review.customer_id,
            Review.rating,
            Review.feedback,
            Service.name,
            Customer.full_name,
            Review.id.in_(answered),
        )
        .outerjoin(Service, Service.id == Review.service_id)
        .outerjoin(Customer, Customer.id == Review.customer_id)
        .where(
            Review.organization_id == call.organization_id,
            Review.branch_id == call.branch_id,
            Review.status == "PENDING",
            Review.rating <= LOW_RATING,
            Review.created_at >= since,
        )
        .order_by(Review.created_at.desc())
        .limit(50)
    ).all()
    return {
        "reviews": [
            {
                "id": str(r[0]),
                "customer_id": str(r[1]),
                "rating": int(r[2]),
                "snippet": (r[3] or "")[:160],
                "service": r[4],
                "first_name": _first_name(r[5]),
                "has_response": bool(r[6]),
            }
            for r in rows
        ]
    }


TOOLS = (
    ToolDefinition(
        "cx.open_complaints",
        "Unresolved complaints of the run's branch with minimal customer context (read-only).",
        Perm.COMPLAINT_READ,
        open_complaints,
    ),
    ToolDefinition(
        "cx.low_reviews",
        "Recent low-rated published reviews of the run's branch (read-only).",
        Perm.REVIEW_READ,
        low_reviews,
    ),
)


# ----------------------------------------------------------------------------------------------- models
class CustomerExperienceInput(Strict):
    case_id: uuid.UUID | None = None  # set when the run belongs to a scenario case
    window_days: int = Field(default=30, ge=7, le=90)
    question: str | None = Field(default=None, max_length=300)


class Issue(Strict):
    complaint_id: str
    customer_id: str
    customer_first_name: str | None
    category: str
    subject: str
    priority: str
    status: str
    age_days: int
    overdue: bool
    follow_up: str


class Opportunity(Strict):
    kind: Literal["overdue_complaint", "urgent_complaint", "unanswered_low_review"]
    source_id: str
    customer_id: str
    evidence: str
    confidence: Confidence
    suggested_approach: str
    analysis: ItemAnalysis | None = None  # the model's validated judgement


class Draft(Strict):
    for_source_id: str
    channel: Literal["not_sent"] = "not_sent"
    status: Literal["draft_for_human_review"] = "draft_for_human_review"
    text: str
    notes: str


class CustomerExperienceOutput(AgentReport):
    agent: str = KEY
    unresolved_issues: list[Issue]
    unresolved_total: int
    service_recovery_opportunities: list[Opportunity]
    drafts: list[Draft]
    proposal_ids: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- handler
def _draft(first_name: str | None, category: str | None) -> str:
    greeting = f"Hello {first_name}," if first_name else "Hello,"
    topic = f" about {category.lower()}" if category else ""
    return (
        f"{greeting}\n\nThank you for letting us know{topic}. We are sorry that your experience was not what you "
        "expected. We take this seriously and are looking into what happened. If you would like to share anything "
        "more, please reply to this message.\n\nKind regards,\n[Your name], [Salon name]"
    )


ROLE = "Customer Experience Agent"
DEFAULT_TASK = (
    "Decide which unresolved complaints and unanswered reviews a person should follow up first, "
    "and draft a short, careful message for each."
)
TOOL_DESCRIPTIONS = {
    "cx.open_complaints": "unresolved complaints with category, priority, age and overdue status",
    "cx.low_reviews": "low-rated reviews that have no response yet",
}
# Drafts must not promise or offer anything, and must not carry links or addresses. Code enforces this; a draft that
# trips it is dropped and the fixed template is used instead.
DRAFT_FORBIDDEN = (
    re.compile(
        r"\b(refund\w*|compensat\w*|discount\w*|free|voucher\w*|coupon\w*|offer\w*|promis\w*|guarantee\w*|"
        r"reimburs\w*|credit\w*|complimentary|on the house)\b",
        re.I,
    ),
    re.compile(r"https?://|www\.|\S+@\S+\.\S+", re.I),
)


def _reason_about(
    rt: AgentRuntime,
    params: CustomerExperienceInput,
    tools: ToolSelection,
    opportunities: list[Opportunity],
    facts_of: dict[str, dict[str, Any]],
    unresolved_total: int,
) -> tuple[Reasoned, dict[int, str]]:
    refs = {f"c{i + 1}": o for i, o in enumerate(opportunities)}
    candidates = [
        Candidate(
            ref=ref,
            kind=o.kind,
            # Deliberately NO complaint subject or free text: only code-computed facts and a first name.
            facts={**facts_of.get(o.source_id, {}), "code_finding": o.evidence},
            baseline=o.evidence,
            code_confidence=o.confidence,
            can_propose=True,
        )
        for ref, o in refs.items()
    ]
    reasoned = reason(
        rt,
        role=ROLE,
        task=params.question or DEFAULT_TASK,
        context={
            "window_days": params.window_days,
            "unresolved_complaints": unresolved_total,
            "opportunities_total": len(opportunities),
        },
        candidates=candidates,
        sensitivity="customer",  # first names of customers: stays on local models unless explicitly allowed
        decision_model=DraftDecision,
        extra_rules=(
            "You are a customer-care analyst. For each item also write `draft`: a short, warm message "
            "(3-4 sentences) addressed to the customer by first name if one is given. The draft may only thank "
            "them, apologise, say a colleague is looking into it and invite a reply. It must NOT contain any "
            "refund, discount, compensation, offer, promise, guarantee, number, link or email address, and must not "
            "guess what went wrong. Sign it with '[Your name], [Salon name]'. Nothing is sent: a person reviews it."
        ),
        forbidden=DRAFT_FORBIDDEN,
        tools=tools,
    )
    return reasoned, {id(o): ref for ref, o in refs.items()}


def run(rt: AgentRuntime) -> dict[str, Any]:
    params = rt.typed_params(CustomerExperienceInput)
    limitations: list[Limitation] = [
        Limitation(
            code="drafts_only",
            message="Message drafts are never sent, and contain no offer, refund or compensation.",
        )
    ]
    tools = plan_tools(
        rt, role=ROLE, question=params.question, required=set(), optional=TOOL_DESCRIPTIONS
    )
    if not tools.selected:  # the model picked nothing: fall back to reading both
        tools.selected = set(TOOL_DESCRIPTIONS)
    complaints = (
        tool_or_limitation(rt, "cx.open_complaints", {}, limitations)
        if "cx.open_complaints" in tools.selected
        else None
    )
    reviews = (
        tool_or_limitation(rt, "cx.low_reviews", {"window_days": params.window_days}, limitations)
        if "cx.low_reviews" in tools.selected
        else None
    )
    read_at = now()
    freshness = Freshness(
        data_read_at=read_at,
        window_start=read_at - timedelta(days=params.window_days),
        window_end=read_at,
        note="Complaints are all currently unresolved ones; reviews cover the window.",
    )
    branch = str(rt.branch_id)
    if complaints is None and reviews is None:
        return CustomerExperienceOutput(
            branch_id=branch,
            summary="Neither complaints nor reviews could be read, so nothing was analysed.",
            unresolved_issues=[],
            unresolved_total=0,
            service_recovery_opportunities=[],
            drafts=[],
            limitations=limitations,
            freshness=freshness,
            status="no_data",
        ).model_dump(mode="json")

    issues: list[Issue] = []
    opportunities: list[Opportunity] = []
    drafts: list[Draft] = []
    facts_of: dict[str, dict[str, Any]] = {}
    for c in (complaints or {"complaints": []})["complaints"]:
        follow_up = (
            "Overdue: a person should contact the customer or update the case."
            if c["overdue"]
            else "Check the case is assigned and the customer has a status update."
        )
        issues.append(
            Issue(
                complaint_id=c["id"],
                customer_id=c["customer_id"],
                customer_first_name=c["first_name"],
                category=c["category"],
                subject=c["subject"],
                priority=c["priority"],
                status=c["status"],
                age_days=c["age_days"],
                overdue=c["overdue"],
                follow_up=follow_up,
            )
        )
        if c["overdue"] or c["priority"] == "urgent":
            facts_of[c["id"]] = {
                "category": c["category"],
                "priority": c["priority"],
                "age_days": c["age_days"],
                "overdue": c["overdue"],
                "customer_first_name": c["first_name"],
            }
            opportunities.append(
                Opportunity(
                    kind="overdue_complaint" if c["overdue"] else "urgent_complaint",
                    source_id=c["id"],
                    customer_id=c["customer_id"],
                    evidence=f"{c['priority']} priority, open {c['age_days']} day(s)"
                    + (", past its due date." if c["overdue"] else "."),
                    confidence="high",
                    suggested_approach="Contact the customer personally; decide any remedy as a person.",
                )
            )
            drafts.append(
                Draft(
                    for_source_id=c["id"],
                    text=_draft(c["first_name"], c["category"]),
                    notes="Review and edit before sending through your own channel. No offer or promise is included.",
                )
            )
    for r in (reviews or {"reviews": []})["reviews"]:
        if r["has_response"]:
            continue
        facts_of[r["id"]] = {
            "rating": r["rating"],
            "service": r["service"],
            "customer_first_name": r["first_name"],
        }
        opportunities.append(
            Opportunity(
                kind="unanswered_low_review",
                source_id=r["id"],
                customer_id=r["customer_id"],
                evidence=f"{r['rating']}-star review with no response"
                + (f" for {r['service']}." if r["service"] else "."),
                confidence="medium",
                suggested_approach="A person may reply to the review or reach out; reviews can be one-sided.",
            )
        )
        drafts.append(
            Draft(
                for_source_id=r["id"],
                text=_draft(r["first_name"], None),
                notes="Draft reply for a person to edit; it does not claim any preference or detail from the review.",
            )
        )
    shown_issues, _c1 = limit_items(issues, MAX_ISSUES)
    shown_opps, _c2 = limit_items(opportunities, MAX_ISSUES)
    shown_drafts, _c3 = limit_items(drafts, MAX_ISSUES)
    reasoned, item_ref = _reason_about(rt, params, tools, shown_opps, facts_of, len(issues))
    drafts_by_source = {d.for_source_id: d for d in shown_drafts}
    for o in shown_opps:
        analysis = reasoned.analysis.get(item_ref[id(o)])
        draft = drafts_by_source.get(o.source_id)
        if draft is not None and analysis is not None and analysis.draft:
            draft.text = (
                analysis.draft
            )  # model-written and already checked; otherwise the fixed template stays
            draft.notes += " Wording written by the model and checked by code (no offer, promise, link or figure)."
    proposal_ids: list[str] = []
    for o in shown_opps:
        if item_ref[id(o)] not in reasoned.proposals:
            continue  # a proposal needs the model's validated judgement that a person should act
        proposal_ids.append(
            str(
                rt.propose(
                    "cx.service_recovery_contact",
                    f"Consider contacting a customer about a {o.kind.replace('_', ' ')}"[:280],
                    {"kind": o.kind, "source_id": o.source_id, "customer_id": o.customer_id},
                    dedupe_key=f"{o.kind}:{o.source_id}",
                ).id
            )
        )
    limitations.extend(reasoned.limitations)
    return CustomerExperienceOutput(
        branch_id=branch,
        summary=reasoned.summary
        or f"{len(issues)} unresolved complaint(s); {len(opportunities)} service-recovery opportunity(ies); "
        f"{len(drafts)} draft(s) for review.",
        unresolved_issues=shown_issues,
        unresolved_total=len(issues),
        service_recovery_opportunities=attach_and_order(shown_opps, item_ref, reasoned),
        drafts=shown_drafts,
        limitations=limitations,
        freshness=freshness,
        status="partial"
        if (complaints is None or reviews is None)
        else ("ok" if issues or opportunities else "no_data"),
        proposal_ids=proposal_ids,
        reasoning=reasoned.meta,
    ).model_dump(mode="json")


AGENT = AgentDefinition(
    key=KEY,
    name="Customer Experience Agent",
    description=(
        "Finds unresolved complaints and unanswered low reviews at this branch, suggests follow-ups and prepares message "
        "drafts for a person to review. It never sends messages or offers refunds or discounts."
    ),
    version="1.0.0",
    handler=with_case(run, ROLE),
    allowed_tools=frozenset({t.key for t in TOOLS} | {CASE_TOOL_KEY}),
    data_permissions=(Perm.COMPLAINT_READ,),
    input_model=CustomerExperienceInput,
    output_model=CustomerExperienceOutput,
    proposable_actions={
        "cx.complaint_followup": ActionSpec(Perm.COMPLAINT_MANAGE, "consequential"),
        "cx.winback_offer": ActionSpec(Perm.MARKETING_SEND, "consequential"),
        "cx.service_recovery_contact": ActionSpec(Perm.COMPLAINT_MANAGE, "consequential"),
    },
)

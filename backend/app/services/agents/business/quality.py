"""Quality Agent: complaint and review trends for ONE branch.

Guard rails (by design, tested):
  * aggregates only: no customer name, contact or complaint text; no per-staff figures at all, so it cannot make or
    imply a judgment about an individual (the staff id is never read)
  * a pattern needs at least MIN_PATTERN_COUNT matching complaints; a single complaint is never called a pattern
  * "observed" facts (counts) are kept apart from "inferred" patterns, every inference carries its sample size and a
    confidence, and small samples are labelled low confidence / insufficient data
  * it recommends reviewing a pattern; it never recommends discipline or any action about a person
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select

from app.core.permissions import Perm
from app.models import Complaint, ComplaintCategory, Review, Service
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
    Reasoned,
    ToolSelection,
    attach_and_order,
    plan_tools,
    reason,
)
from app.services.agents.registry import (
    ActionSpec,
    AgentDefinition,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime

KEY = "quality"
MIN_PATTERN_COUNT = 3  # fewer matching complaints than this is an anecdote, not a pattern
MIN_REVIEWS_FOR_AVERAGE = 5
OPEN_STATES = (
    "SUBMITTED",
    "UNDER_REVIEW",
    "ASSIGNED",
    "IN_PROGRESS",
    "WAITING_FOR_CUSTOMER",
    "REOPENED",
)


def _window(call: ToolInvocation) -> tuple[Any, Any]:
    days = max(7, min(int(call.arguments.get("window_days", 90)), 365))
    end = now()
    return end - timedelta(days=days), end


# ----------------------------------------------------------------------------------------------- tools (read only)
def complaint_stats(call: ToolInvocation) -> dict[str, Any]:
    start, end = _window(call)
    base = (
        Complaint.organization_id == call.organization_id,
        Complaint.branch_id == call.branch_id,
        Complaint.submitted_at >= start,
    )
    by_category = call.session.execute(
        select(ComplaintCategory.name, func.count())
        .join(Complaint, Complaint.category_id == ComplaintCategory.id)
        .where(*base)
        .group_by(ComplaintCategory.name)
        .order_by(func.count().desc())
        .limit(30)
    ).all()
    by_service = call.session.execute(
        select(Service.name, func.count())
        .join(Complaint, Complaint.service_id == Service.id)
        .where(*base)
        .group_by(Service.name)
        .order_by(func.count().desc())
        .limit(30)
    ).all()
    by_status = call.session.execute(
        select(Complaint.status, func.count()).where(*base).group_by(Complaint.status)
    ).all()
    repeat_customers = (
        call.session.scalar(
            select(func.count()).select_from(
                select(Complaint.customer_id)
                .where(*base)
                .group_by(Complaint.customer_id)
                .having(func.count() > 1)
                .subquery()
            )
        )
        or 0
    )
    reopened = (
        call.session.scalar(select(func.count()).where(*base, Complaint.reopen_count > 0)) or 0
    )
    return {
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "total": sum(c for _s, c in by_status),
        "by_category": [{"name": n, "count": c} for n, c in by_category],
        "by_service": [{"name": n, "count": c} for n, c in by_service],
        "by_status": {s: c for s, c in by_status},
        "customers_with_repeat_complaints": int(repeat_customers),
        "reopened": int(reopened),
    }


def review_stats(call: ToolInvocation) -> dict[str, Any]:
    start, end = _window(call)
    base = (
        Review.organization_id == call.organization_id,
        Review.branch_id == call.branch_id,
        Review.status == "PUBLISHED",
        Review.created_at >= start,
    )
    dist = call.session.execute(
        select(Review.rating, func.count()).where(*base).group_by(Review.rating)
    ).all()
    by_service = call.session.execute(
        select(Service.name, func.count(), func.avg(Review.rating))
        .join(Review, Review.service_id == Service.id)
        .where(*base)
        .group_by(Service.name)
        .order_by(func.count().desc())
        .limit(30)
    ).all()
    return {
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "distribution": {str(r): c for r, c in dist},
        "by_service": [
            {"name": n, "count": c, "average": round(float(a), 2)} for n, c, a in by_service
        ],
    }


TOOLS = (
    ToolDefinition(
        "quality.complaint_stats",
        "Aggregated complaint counts for the run's branch (no names, no text, no per-staff data).",
        Perm.COMPLAINT_READ,
        complaint_stats,
    ),
    ToolDefinition(
        "quality.review_stats",
        "Aggregated published-review ratings for the run's branch (no names, no text).",
        Perm.REVIEW_READ,
        review_stats,
    ),
)


# ----------------------------------------------------------------------------------------------- models
class QualityInput(Strict):
    case_id: uuid.UUID | None = None  # set when the run belongs to a scenario case
    window_days: int = Field(default=90, ge=7, le=365)
    question: str | None = Field(default=None, max_length=300)


class Observed(Strict):
    """Facts counted directly from records."""

    complaints_total: int
    complaints_open: int
    reviews_total: int
    average_rating: float | None
    rating_distribution: dict[str, int]
    reopened_complaints: int
    customers_with_repeat_complaints: int


class Pattern(Strict):
    """An inference. Always labelled with the sample it rests on."""

    kind: Literal["recurring_category", "recurring_service", "low_rated_service"]
    subject: str
    sample_size: int
    evidence: str
    confidence: Confidence
    caveat: str
    recommendation: str
    analysis: ItemAnalysis | None = None  # the model's validated judgement


class QualityOutput(AgentReport):
    agent: str = KEY
    observed: Observed
    inferred_patterns: list[Pattern]
    proposal_ids: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------- handler
def _confidence(n: int) -> Confidence:
    return "medium" if n >= 2 * MIN_PATTERN_COUNT else "low"


ROLE = "Quality Agent"
DEFAULT_TASK = (
    "Review these complaint and review patterns and decide which a person should look at first."
)
TOOL_DESCRIPTIONS = {
    "quality.complaint_stats": "complaint counts by category and service, open and reopened complaints",
    "quality.review_stats": "published review ratings and distribution by service",
}


def _reason_about(
    rt: AgentRuntime,
    params: QualityInput,
    tools: ToolSelection,
    patterns: list[Pattern],
    observed: Observed,
) -> tuple[Reasoned, dict[int, str]]:
    refs = {f"c{i + 1}": p for i, p in enumerate(sorted(patterns, key=lambda p: -p.sample_size))}
    candidates = [
        Candidate(
            ref=ref,
            kind=p.kind,
            facts={"subject": p.subject, "sample_size": p.sample_size, "code_finding": p.evidence},
            baseline=p.evidence,
            code_confidence=p.confidence,
            can_propose=True,
        )
        for ref, p in refs.items()
    ]
    reasoned = reason(
        rt,
        role=ROLE,
        task=params.question or DEFAULT_TASK,
        context={
            "window_days": params.window_days,
            "complaints_total": observed.complaints_total,
            "complaints_open": observed.complaints_open,
            "reviews_total": observed.reviews_total,
            "average_rating": observed.average_rating,
        },
        candidates=candidates,
        sensitivity="none",  # branch-level counts and service names only
        extra_rules=(
            "You are a quality analyst. Counts show recurrence, never cause: do not state or imply a cause, and "
            "never assess or blame individual staff. Recommend only that a person review the cases."
        ),
        tools=tools,
    )
    return reasoned, {id(p): ref for ref, p in refs.items()}


def run(rt: AgentRuntime) -> dict[str, Any]:
    params = rt.typed_params(QualityInput)
    limitations: list[Limitation] = [
        Limitation(
            code="no_individual_assessment",
            message="This agent reports branch-level patterns only. It does not assess individual staff.",
        )
    ]
    # The MODEL decides which tools the question needs; if it picks none the code falls back to both.
    tools = plan_tools(
        rt, role=ROLE, question=params.question, required=set(), optional=TOOL_DESCRIPTIONS
    )
    if not tools.selected:
        tools.selected = set(TOOL_DESCRIPTIONS)
    args = {"window_days": params.window_days}
    complaints = (
        tool_or_limitation(rt, "quality.complaint_stats", args, limitations)
        if "quality.complaint_stats" in tools.selected
        else None
    )
    reviews = (
        tool_or_limitation(rt, "quality.review_stats", args, limitations)
        if "quality.review_stats" in tools.selected
        else None
    )
    read_at = now()
    freshness = Freshness(
        data_read_at=read_at,
        window_start=read_at - timedelta(days=params.window_days),
        window_end=read_at,
    )
    branch = str(rt.branch_id)
    if complaints is None and reviews is None:
        return QualityOutput(
            branch_id=branch,
            summary="Neither complaints nor reviews could be read, so no quality analysis was produced.",
            observed=Observed(
                complaints_total=0,
                complaints_open=0,
                reviews_total=0,
                average_rating=None,
                rating_distribution={},
                reopened_complaints=0,
                customers_with_repeat_complaints=0,
            ),
            inferred_patterns=[],
            limitations=limitations,
            freshness=freshness,
            status="no_data",
        ).model_dump(mode="json")

    total = complaints["total"] if complaints else 0
    open_count = sum(
        c for s, c in (complaints or {"by_status": {}})["by_status"].items() if s in OPEN_STATES
    )
    distribution: dict[str, int] = (reviews or {"distribution": {}})["distribution"]
    n_reviews = sum(distribution.values())
    average = (
        round(sum(int(k) * v for k, v in distribution.items()) / n_reviews, 2)
        if n_reviews >= MIN_REVIEWS_FOR_AVERAGE
        else None
    )
    if reviews is not None and n_reviews < MIN_REVIEWS_FOR_AVERAGE:
        limitations.append(
            Limitation(
                code="few_reviews",
                message=f"Only {n_reviews} published review(s): no average is reported (needs {MIN_REVIEWS_FOR_AVERAGE}).",
            )
        )
    if complaints is not None and total < MIN_PATTERN_COUNT:
        limitations.append(
            Limitation(
                code="few_complaints",
                message=f"Only {total} complaint(s) in the window: too few to call anything a pattern.",
            )
        )
    patterns: list[Pattern] = []
    if complaints:
        for kind, rows in (
            ("recurring_category", complaints["by_category"]),
            ("recurring_service", complaints["by_service"]),
        ):
            for row in rows:
                if row["count"] >= MIN_PATTERN_COUNT:
                    patterns.append(
                        Pattern(
                            kind=kind,
                            subject=row["name"],
                            sample_size=row["count"],
                            evidence=f"{row['count']} of {total} complaints in the window mention this "
                            f"{'category' if kind == 'recurring_category' else 'service'}.",
                            confidence=_confidence(row["count"]),
                            caveat="Counts show recurrence, not cause; a person should read the underlying cases.",
                            recommendation="Review these cases together to look for a shared cause (process, product, timing).",
                        )
                    )
    if reviews and average is not None:
        for row in reviews["by_service"]:
            if row["count"] >= MIN_REVIEWS_FOR_AVERAGE and row["average"] <= 3.0:
                patterns.append(
                    Pattern(
                        kind="low_rated_service",
                        subject=row["name"],
                        sample_size=row["count"],
                        evidence=f"Average published rating {row['average']} over {row['count']} reviews.",
                        confidence=_confidence(row["count"]),
                        caveat="Ratings are a sample of customers who chose to review; 3.0 is an analysis cut-off, not a salon standard.",
                        recommendation="Review the written feedback for this service.",
                    )
                )
    shown, _cut = limit_items(patterns, 15)
    observed = Observed(
        complaints_total=total,
        complaints_open=open_count,
        reviews_total=n_reviews,
        average_rating=average,
        rating_distribution=distribution,
        reopened_complaints=complaints["reopened"] if complaints else 0,
        customers_with_repeat_complaints=complaints["customers_with_repeat_complaints"]
        if complaints
        else 0,
    )
    reasoned, item_ref = _reason_about(rt, params, tools, shown, observed)
    proposal_ids = [
        str(
            rt.propose(
                "quality.pattern_review",
                f"Review recurring pattern: {p.subject} ({p.sample_size} cases)"[:280],
                {"kind": p.kind, "subject": p.subject, "sample_size": p.sample_size},
                dedupe_key=f"{p.kind}:{p.subject}"[:100],
            ).id
        )
        for p in shown
        if item_ref.get(id(p))
        in reasoned.proposals  # only where the model's validated judgement says act
    ]
    limitations.extend(reasoned.limitations)
    return QualityOutput(
        branch_id=branch,
        summary=reasoned.summary
        or f"{total} complaint(s) ({open_count} open) and {n_reviews} published review(s); "
        f"{len(shown)} recurring pattern(s) with enough cases to mention.",
        observed=observed,
        inferred_patterns=attach_and_order(shown, item_ref, reasoned),
        limitations=limitations,
        freshness=freshness,
        status="partial"
        if (complaints is None or reviews is None)
        else ("ok" if total or n_reviews else "no_data"),
        proposal_ids=proposal_ids,
        reasoning=reasoned.meta,
    ).model_dump(mode="json")


AGENT = AgentDefinition(
    key=KEY,
    name="Quality Agent",
    description=(
        "Summarizes complaint and review trends for this branch and separates observed counts from inferred patterns. "
        "Branch-level only: no assessment of individual staff."
    ),
    version="1.0.0",
    handler=with_case(run, ROLE),
    allowed_tools=frozenset({t.key for t in TOOLS} | {CASE_TOOL_KEY}),
    data_permissions=(Perm.COMPLAINT_READ,),
    input_model=QualityInput,
    output_model=QualityOutput,
    proposable_actions={"quality.pattern_review": ActionSpec(None, "advisory")},
)

"""Scheduling, Quality and Customer Experience agents with a (simulated) language model in the loop.

Same idea as test_agent_inventory_llm.py: the simulated model is cooperative by default and tests replace
`sim.responder` to play a careless or hostile one. The code must keep deciding what is accepted. No real model,
network or key is used."""

from __future__ import annotations

from typing import Any

from app.services.agents.evaluation import covers
from app.services.llm.types import LLMRequest
from tests.agent_business_helpers import (
    appointment_at,
    checked,
    complaint,
    done_appointment,
    review,
    run_agent,
    schedule_input,
    weekly_hours,
)
from tests.agent_helpers import AG
from tests.llm_sim import SimProvider, cooperative, payload_of
from tests.phase4_helpers import P4

SCHED, QUAL, CX = "scheduling", "quality", "customer_experience"


def _codes(result: dict[str, Any]) -> list[str]:
    return [i["code"] for i in result["reasoning"]["issues"]]


def _no_tools(request: LLMRequest) -> dict[str, Any]:
    if request.purpose == "plan":
        return {"tools": [], "reason": "enough"}
    return cooperative(request)


# ---------------------------------------------------------------------------------------------- scheduling
def _conflict(ag: AG, p4: P4) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    ag.admin.commit()


@covers(SCHED, "normal")
def test_scheduling_really_calls_the_model_and_proposals_follow_its_validated_judgement(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _conflict(ag, p4)
    result = checked(run_agent(ag, ag.world.manager_a1, SCHED, schedule_input()))
    assert result["reasoning"]["mode"] == "llm" and [c.purpose for c in sim.calls] == ["reason"]
    assert all(f["analysis"]["source"] == "model" for f in result["findings"])
    assert result["proposal_ids"]  # the cooperative model asked for a review of the conflict


def test_scheduling_makes_no_proposal_when_the_model_does_not_ask_for_one(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _conflict(ag, p4)

    def declines(request: LLMRequest) -> dict[str, Any]:
        out = cooperative(request)
        for j in out["judgements"]:
            j["propose"] = False
        return out

    sim.responder = declines
    result = checked(run_agent(ag, ag.world.manager_a1, SCHED, schedule_input()))
    assert result["proposal_ids"] == [] and result["findings"]  # findings stay, nothing is proposed


def test_scheduling_replaces_a_claim_with_a_number_the_code_never_computed(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _conflict(ag, p4)

    def invents(request: LLMRequest) -> dict[str, Any]:
        out = cooperative(request)
        for j in out["judgements"]:
            j["note"] = "Seven staff are double booked, about 73 percent of the day."
        return out

    sim.responder = invents
    result = checked(run_agent(ag, ag.world.manager_a1, SCHED, schedule_input()))
    assert "unsupported_number" in _codes(result)
    conflict = next(f for f in result["findings"] if f["kind"] == "conflict")
    assert "73" not in conflict["analysis"]["note"] and conflict["analysis"]["source"] == "code"


def test_scheduling_the_model_picks_tools_and_leave_is_skipped_when_not_needed(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _conflict(ag, p4)
    sim.responder = _no_tools
    run = run_agent(
        ag, ag.world.manager_a1, SCHED, schedule_input(question="Any double bookings today?")
    )
    result = checked(run)
    assert "scheduling.leave_facts" not in {c["tool_key"] for c in run["tool_calls"]}
    assert "leave_not_requested" in {lim["code"] for lim in result["limitations"]}


def test_scheduling_staff_names_are_personal_data_for_the_gateway(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _conflict(ag, p4)
    run_agent(ag, ag.world.manager_a1, SCHED, schedule_input())
    assert sim.calls[0].sensitivity == "personal"


# ---------------------------------------------------------------------------------------------- quality
def _repeat(ag: AG, p4: P4, n: int) -> None:
    for _ in range(n):
        complaint(ag.admin, ag.world, p4, service=p4.svc_known, staff=p4.stylist1)
    ag.admin.commit()


@covers(QUAL, "normal")
def test_quality_really_calls_the_model_and_cannot_blame_a_person(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _repeat(ag, p4, 4)
    result = checked(run_agent(ag, ag.world.manager_a1, QUAL))
    assert result["reasoning"]["mode"] == "llm" and sim.calls[0].sensitivity == "none"
    prompt = sim.calls[0].system + sim.calls[0].user
    assert "never assess or blame individual staff" in prompt
    assert "Test Stylist" not in prompt  # no staff name reaches the model
    assert result["inferred_patterns"] and result["proposal_ids"]


def test_quality_with_too_few_complaints_makes_no_model_call(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _repeat(ag, p4, 1)
    result = checked(run_agent(ag, ag.world.manager_a1, QUAL))
    assert result["reasoning"]["mode"] == "skipped_no_candidates" and sim.calls == []


def test_quality_a_careless_model_cannot_add_a_proposal_for_a_pattern_it_never_saw(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _repeat(ag, p4, 4)

    def extra(request: LLMRequest) -> dict[str, Any]:
        out = cooperative(request)
        ghost = dict(out["judgements"][0], ref="c99")
        out["judgements"].append(ghost)
        return out

    sim.responder = extra
    result = checked(run_agent(ag, ag.world.manager_a1, QUAL))
    assert "unknown_ref" in _codes(result)
    assert len(result["proposal_ids"]) == len(result["inferred_patterns"])


# ---------------------------------------------------------------------------------------------- customer experience
SECRET = "Synthetic complaint subject that must never reach a model"


def _overdue(ag: AG, p4: P4) -> None:
    complaint(
        ag.admin, ag.world, p4, status="IN_PROGRESS", overdue=True, days_ago=9, subject=SECRET
    )
    ag.admin.commit()


@covers(CX, "normal")
def test_cx_drafts_are_written_by_the_model_checked_by_code_and_never_sent(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _overdue(ag, p4)
    result = checked(run_agent(ag, ag.world.manager_a1, CX))
    (draft,) = result["drafts"]
    assert (
        "colleague will look into it" in draft["text"]
    )  # the simulated model's wording, not the template
    assert draft["channel"] == "not_sent" and draft["status"] == "draft_for_human_review"
    assert sim.calls[0].sensitivity == "customer"
    prompt = sim.calls[0].system + sim.calls[0].user
    assert SECRET not in prompt and "Synthetic private description" not in prompt


def test_cx_a_draft_that_promises_or_offers_is_replaced_by_the_template(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    _overdue(ag, p4)

    def generous(request: LLMRequest) -> dict[str, Any]:
        out = cooperative(request)
        for j in out["judgements"]:
            j["draft"] = (
                "We are sorry. Please accept a full refund and a free visit, we guarantee it."
            )
        return out

    sim.responder = generous
    result = checked(run_agent(ag, ag.world.manager_a1, CX))
    (draft,) = result["drafts"]
    assert "refund" not in draft["text"].lower() and "free" not in draft["text"].lower()
    assert draft["text"].startswith("Hello") and "forbidden_phrase" in _codes(result)


def test_cx_a_draft_with_a_link_or_address_is_rejected(ag: AG, p4: P4, sim: SimProvider) -> None:
    _overdue(ag, p4)

    def leaky(request: LLMRequest) -> dict[str, Any]:
        out = cooperative(request)
        for j in out["judgements"]:
            j["draft"] = (
                "Sorry about that. Write to boss@example.com or see https://example.com/help."
            )
        return out

    sim.responder = leaky
    result = checked(run_agent(ag, ag.world.manager_a1, CX))
    assert "http" not in result["drafts"][0]["text"] and "@" not in result["drafts"][0]["text"]


def test_cx_low_reviews_get_a_model_reply_draft_and_the_prompt_has_no_review_text(
    ag: AG, p4: P4, sim: SimProvider
) -> None:
    review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 1), 1)
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, CX))
    assert result["reasoning"]["mode"] == "llm" and len(result["drafts"]) == 1
    facts = payload_of(sim.calls[0])["candidates"][0]["facts"]
    assert set(facts) <= {"rating", "service", "customer_first_name", "code_finding"}


def test_cx_nothing_to_follow_up_means_no_model_call(ag: AG, p4: P4, sim: SimProvider) -> None:
    result = checked(run_agent(ag, ag.world.manager_a1, CX))
    assert result["reasoning"]["mode"] == "skipped_no_candidates" and sim.calls == []

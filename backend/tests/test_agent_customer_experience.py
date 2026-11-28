"""Customer Experience Agent: every evaluation scenario. Drafts only: nothing is ever sent, offered or promised."""

import json
import re

from sqlalchemy import text

from app.services.agents.evaluation import covers
from tests.agent_business_helpers import (
    break_tool,
    checked,
    complaint,
    done_appointment,
    review,
    run_agent,
    snapshot,
)
from tests.agent_helpers import AG
from tests.api_helpers import error_code
from tests.phase4_helpers import P4

A = "customer_experience"
OFFER = re.compile(
    r"refund|discount|voucher|compensat|free |credit|waive|reimburs|promise|guarantee",
    re.IGNORECASE,
)


@covers(A, "normal")
def test_overdue_and_urgent_complaints_become_opportunities_with_unsent_drafts(
    ag: AG, p4: P4
) -> None:
    overdue = complaint(ag.admin, ag.world, p4, status="IN_PROGRESS", overdue=True, days_ago=9)
    urgent = complaint(ag.admin, ag.world, p4, priority="urgent", days_ago=1)
    complaint(ag.admin, ag.world, p4, days_ago=1)  # routine: listed, but no opportunity
    ag.admin.commit()
    run = run_agent(ag, ag.world.manager_a1, A)
    result = checked(run)
    assert result["unresolved_total"] == 3
    assert {i["complaint_id"] for i in result["unresolved_issues"]} >= {str(overdue), str(urgent)}
    kinds = {o["source_id"]: o["kind"] for o in result["service_recovery_opportunities"]}
    assert kinds == {str(overdue): "overdue_complaint", str(urgent): "urgent_complaint"}
    first = next(i for i in result["unresolved_issues"] if i["complaint_id"] == str(overdue))
    assert first["overdue"] is True and first["age_days"] >= 9 and "Overdue" in first["follow_up"]
    assert len(result["drafts"]) == 2
    for draft in result["drafts"]:
        assert draft["channel"] == "not_sent" and draft["status"] == "draft_for_human_review"
        assert not OFFER.search(draft["text"]), draft["text"]
        assert draft["text"].strip()  # model-written (simulated) or the fixed template
    assert {p["action_key"] for p in run["proposals"]} == {"cx.service_recovery_contact"}


def test_unanswered_low_reviews_get_a_draft_reply_but_answered_ones_do_not(ag: AG, p4: P4) -> None:
    open_review = review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 1), 1)
    answered = review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 2), 2)
    review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 3), 5)  # happy: not low
    ag.admin.execute(
        text(
            "INSERT INTO salonos.review_responses (organization_id, branch_id, review_id, author_profile_id, body) "
            "VALUES (:o, :b, :r, :u, 'Thanks (synthetic)')"
        ),
        {
            "o": ag.world.org_a,
            "b": ag.world.branch_a1,
            "r": answered,
            "u": ag.world.manager_a1.profile_id,
        },
    )
    ag.admin.commit()
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    sources = {o["source_id"] for o in result["service_recovery_opportunities"]}
    assert sources == {str(open_review)}
    assert [d["for_source_id"] for d in result["drafts"]] == [str(open_review)]
    assert "does not claim any preference" in result["drafts"][0]["notes"]


def test_privacy_minimal_customer_context_and_nothing_is_sent_or_changed(ag: AG, p4: P4) -> None:
    complaint(
        ag.admin,
        ag.world,
        p4,
        overdue=True,
        description="private phone 99999 and email a@b.example",
    )
    ag.admin.execute(
        text(
            "UPDATE salonos.customers SET phone = '+910000000000', email = 'synthetic@example.test' WHERE id = :c"
        ),
        {"c": p4.customer},
    )
    ag.admin.commit()
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A)
    blob = json.dumps(run, default=str)
    checked(run)
    for private in (
        "+910000000000",
        "synthetic@example.test",
        "private phone",
        "99999",
        "a@b.example",
    ):
        assert private not in blob
    issue = run["result"]["unresolved_issues"][0]
    assert issue["customer_first_name"] == "Test" and "Walk In" not in blob  # first name only
    assert "prefer" not in blob.lower()  # no claimed preferences
    assert snapshot(ag.admin) == before  # nothing sent, no notification, no complaint edited
    assert (
        ag.admin.execute(
            text("SELECT count(*) FROM salonos.notifications WHERE organization_id = :o"),
            {"o": ag.world.org_a},
        ).scalar_one()
        == 0
    )


@covers(A, "missing_data")
def test_nothing_unresolved_is_reported_as_such(ag: AG) -> None:
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert (
        result["status"] == "no_data" and result["drafts"] == [] and result["unresolved_total"] == 0
    )
    assert "drafts_only" in {lim["code"] for lim in result["limitations"]}


def test_a_resolved_complaint_is_not_listed(ag: AG, p4: P4) -> None:
    complaint(ag.admin, ag.world, p4, status="CLOSED")
    ag.admin.commit()
    assert checked(run_agent(ag, ag.world.manager_a1, A))["unresolved_total"] == 0


@covers(A, "invalid_input")
def test_invalid_input_is_rejected(ag: AG) -> None:
    for bad in ({"window_days": 0}, {"window_days": 400}, {"customer_id": "x"}, {"send": True}):
        response = ag.create(ag.world.manager_a1, A, input_data=bad)
        assert response.status_code == 422 and error_code(response) == "invalid_agent_input", bad


@covers(A, "unauthorized")
def test_without_the_complaint_right_it_cannot_run(ag: AG) -> None:
    for who in (ag.world.staff_a1, ag.world.customer_a, ag.world.no_access):
        assert ag.create(who, A).status_code == 403


@covers(A, "cross_branch")
def test_it_sees_only_the_runs_branch(ag: AG, p4: P4) -> None:
    complaint(ag.admin, ag.world, p4, branch=ag.world.branch_a2, overdue=True)
    ag.admin.commit()
    assert checked(run_agent(ag, ag.world.manager_a1, A))["unresolved_total"] == 0
    other = checked(run_agent(ag, ag.manager_a2, A, branch=ag.world.branch_a2))
    assert other["unresolved_total"] == 1
    assert ag.create(ag.manager_a2, A, branch=ag.world.branch_a1).status_code in (403, 404)


@covers(A, "disabled")
def test_disabled_agent_does_not_run(ag: AG) -> None:
    ag.enable(A, enabled=False)
    response = ag.create(ag.world.manager_a1, A)
    assert response.status_code == 409 and error_code(response) == "agent_disabled"


@covers(A, "tool_failure")
def test_when_nothing_can_be_read_nothing_is_claimed(ag: AG, p4: P4) -> None:
    complaint(ag.admin, ag.world, p4, overdue=True)
    ag.admin.commit()
    break_tool(ag, "cx.open_complaints")
    break_tool(ag, "cx.low_reviews")
    run = run_agent(ag, ag.world.manager_a1, A)
    result = checked(run)
    assert result["status"] == "no_data" and result["drafts"] == [] and run["proposals"] == []


@covers(A, "partial_failure")
def test_when_reviews_fail_complaints_still_produce_drafts_and_the_gap_is_stated(
    ag: AG, p4: P4
) -> None:
    complaint(ag.admin, ag.world, p4, overdue=True)
    ag.admin.commit()
    break_tool(ag, "cx.low_reviews")
    result = checked(run_agent(ag, ag.world.manager_a1, A))
    assert result["status"] == "partial" and len(result["drafts"]) == 1
    assert any(lim["code"] == "tool_failed" for lim in result["limitations"])


@covers(A, "risk_classification")
def test_contacting_a_customer_is_consequential_and_needs_complaint_manage(ag: AG) -> None:
    agent = ag.registry.agent(A)
    assert agent is not None
    spec = agent.action("cx.service_recovery_contact")
    assert spec is not None and (spec.risk, spec.required_permission) == (
        "consequential",
        "complaint.manage",
    )
    assert (
        set(agent.proposable_actions)
        == {
            "cx.service_recovery_contact",
            "cx.complaint_followup",  # S3 (Stage 10): queues a follow-up template after a person approves
            "cx.winback_offer",  # S5 (Stage 10): queues consented marketing messages after a person approves
        }
    )  # no refund / discount action exists
    assert agent.allowed_tools == {"cx.open_complaints", "cx.low_reviews", "scenario.case"}


@covers(A, "proposal_approval")
def test_the_requester_cannot_approve_their_own_outreach_but_another_manager_can(
    ag: AG, p4: P4
) -> None:
    complaint(ag.admin, ag.world, p4, overdue=True)
    ag.admin.commit()
    before = snapshot(ag.admin)
    run = run_agent(ag, ag.world.manager_a1, A)
    proposal = run["proposals"][0]
    assert (
        proposal["risk"] == "consequential"
        and proposal["required_permission"] == "complaint.manage"
    )
    assert (
        ag.api.post(
            ag.world.manager_a1, f"/agent-proposals/{proposal['id']}/approve", {}
        ).status_code
        == 403
    )
    # a manager of another branch lacks the permission at THIS branch
    assert ag.api.post(
        ag.manager_a2, f"/agent-proposals/{proposal['id']}/approve", {}
    ).status_code in (403, 404)
    assert (
        ag.api.post(ag.world.owner_a, f"/agent-proposals/{proposal['id']}/approve", {}).status_code
        == 200
    )
    assert (
        snapshot(ag.admin) == before
    )  # the approval did not message the customer or touch the complaint

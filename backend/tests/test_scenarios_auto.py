"""Final build, Phase 3: an event opens a case and the worker RUNS it with no person pressing start; approvals stay manual."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.services.notification_provider import FakeProvider
from app.services.notification_worker import run_cycle
from app.services.scenarios import detectors
from app.services.scenarios.cases import dispatch_events
from tests.agent_business_helpers import complaint, done_appointment, review
from tests.agent_helpers import AG
from tests.phase4_helpers import P4


def _a_low_rating_complaint(ag: AG, p4: P4) -> Any:
    """S3 facts: a 2-star review with the complaint the system opened for it (as the review flow does)."""
    appt = done_appointment(ag.admin, ag.world, p4, 11)
    rid = review(ag.admin, ag.world, p4, appt, 2, text_="Slow service")
    cid = complaint(ag.admin, ag.world, p4, status="SUBMITTED", description="Slow", subject="Slow")
    ag.admin.execute(text("SET LOCAL session_replication_role = replica"))
    ag.admin.execute(
        text(
            "UPDATE salonos.complaints SET submitted_via = 'system', review_id = :r WHERE id = :c"
        ),
        {"r": rid, "c": cid},
    )
    ag.admin.execute(text("SET LOCAL session_replication_role = origin"))
    ag.admin.commit()
    return cid


def _drain_events(ag: AG) -> None:
    """The shared test database may hold events from other tests; a worker call handles a bounded batch, so keep going until none waits."""
    detectors.detect_all(ag.database, datetime.now(UTC))
    for _ in range(300):
        dispatch_events(ag.database, datetime.now(UTC))
        waiting = ag.admin.execute(
            text(
                "SELECT count(*) FROM salonos.business_events WHERE status = 'pending' AND attempts = 0"
            )
        ).scalar_one()
        ag.admin.rollback()
        if waiting == 0:
            return
    raise AssertionError("events kept arriving")


def _cycle(ag: AG) -> Any:
    _drain_events(ag)
    settings = Settings(_env_file=None, environment="test")
    return run_cycle(
        ag.database, settings, FakeProvider(), now=datetime.now(UTC), registry=ag.registry
    )


def _case(ag: AG, complaint_id: Any) -> Any:
    row = ag.admin.execute(
        text(
            "SELECT id, status, started_by FROM salonos.scenario_cases WHERE organization_id = :o AND scenario = 'S3' "
            "AND findings ->> 'complaint_id' = :c ORDER BY detected_at DESC LIMIT 1"
        ),
        {"o": ag.world.org_a, "c": str(complaint_id)},
    ).first()
    ag.admin.rollback()
    return row


def test_one_worker_cycle_opens_and_runs_the_case_and_leaves_proposals_waiting(
    ag: AG, p4: P4
) -> None:
    cid = _a_low_rating_complaint(ag, p4)
    report = _cycle(ag)
    assert not report.errors
    case = _case(ag, cid)
    assert case is not None
    case_id, status, started_by = case
    assert status == "ready"  # opened, started and run in one cycle; nobody pressed start
    assert (
        started_by == ag.world.manager_a1.profile_id
    )  # the branch's Manager is the requester, never a system identity
    audit = ag.admin.execute(
        text(
            "SELECT actor_user_id FROM salonos.audit_logs WHERE action = 'scenario.auto_started' AND resource_id = cast(:c AS varchar)"
        ),
        {"c": str(case_id)},
    ).all()
    ag.admin.rollback()
    assert len(audit) == 1 and audit[0][0] == ag.world.manager_a1.profile_id
    # proposals exist and every one is still waiting for a person: the worker approved and executed nothing
    states = ag.admin.execute(
        text(
            "SELECT p.status, EXISTS (SELECT 1 FROM salonos.agent_proposal_executions e WHERE e.proposal_id = p.id) FROM salonos.agent_proposals p "
            "JOIN salonos.agent_runs r ON r.id = p.run_id OR r.id = (SELECT parent_run_id FROM salonos.agent_runs x WHERE x.id = p.run_id) "
            "JOIN salonos.scenario_steps s ON s.run_id = r.id WHERE s.case_id = :c"
        ),
        {"c": case_id},
    ).all()
    ag.admin.rollback()
    assert states, "the case produced no proposal"
    assert {s[0].lower() for s in states} == {"pending"} and not any(s[1] for s in states)
    # a second cycle does not start or run it again
    again = _cycle(ag)
    assert again.cases_auto_started == 0
    assert _case(ag, cid)[1] == "ready"


def test_the_kill_switch_and_a_disabled_orchestrator_stop_the_automatic_start(
    ag: AG, p4: P4, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = _a_low_rating_complaint(ag, p4)
    monkeypatch.setattr("app.services.agents.availability.kill_switch_on", lambda: True)
    _cycle(ag)
    assert _case(ag, cid)[1] == "open"  # the kill switch overrides everything
    monkeypatch.undo()
    ag.admin.execute(
        text(
            "UPDATE salonos.agent_organization_settings SET enabled = false WHERE organization_id = :o AND agent_key = 'orchestrator'"
        ),
        {"o": ag.world.org_a},
    )
    ag.admin.commit()
    _cycle(ag)
    assert _case(ag, cid)[1] == "open"  # the owner has not opted the Orchestrator in


def test_a_branch_without_an_active_manager_leaves_the_case_for_a_person(ag: AG, p4: P4) -> None:
    cid = _a_low_rating_complaint(ag, p4)
    ag.admin.execute(
        text(
            "UPDATE salonos.memberships SET status = 'suspended' WHERE user_id = :p AND branch_id = :b"
        ),
        {"p": ag.world.manager_a1.profile_id, "b": ag.world.branch_a1},
    )
    ag.admin.commit()
    _cycle(ag)
    assert (
        _case(ag, cid)[1] == "open"
    )  # nobody to run it as: it waits, it is not run as a system identity

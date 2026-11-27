"""Demo KPIs, measured from what actually happened in the database (never claimed).

Everything here is read through the caller's own session, so row-level security limits it to the branches the caller may
see. A rate with nothing behind it is None, not 0 and not 100: an empty set measures nothing."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.agents.approval_service import SELF_DECIDABLE
from app.services.agents.business.case_support import PROPOSER


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else round(part / whole, 4)


def _count(session: Session, sql: str, **params: Any) -> int:
    return int(session.scalar(text(sql), params) or 0)


def agent_kpis(session: Session, org: uuid.UUID) -> dict[str, Any]:
    by_status: dict[str, dict[str, int]] = {}
    for scenario, status, n in session.execute(
        text(
            "SELECT scenario, status, count(*) FROM salonos.scenario_cases "
            "WHERE organization_id = :o GROUP BY scenario, status"
        ),
        {"o": org},
    ):
        by_status.setdefault(scenario, {})[status] = int(n)

    proposals: dict[str, int] = {
        str(status): int(n)
        for status, n in session.execute(
            text(
                "SELECT status, count(*) FROM salonos.agent_proposals "
                "WHERE organization_id = :o GROUP BY status"
            ),
            {"o": org},
        )
    }
    approved, rejected = int(proposals.get("approved", 0)), int(proposals.get("rejected", 0))
    executed = _count(
        session,
        "SELECT count(DISTINCT proposal_id) FROM salonos.agent_proposal_executions "
        "WHERE organization_id = :o AND status = 'succeeded'",
        o=org,
    )

    # case detected -> first recommendation (the first proposal any agent of the case made). The application role cannot
    # read the raw event rows, so the clock starts when the case was opened from the event.
    timing = session.execute(
        text(
            "WITH first AS ("
            " SELECT c.id, min(p.created_at) AS at, min(c.detected_at) AS event_at "
            " FROM salonos.scenario_cases c "
            " JOIN salonos.scenario_steps s ON s.organization_id = c.organization_id AND s.case_id = c.id "
            " JOIN salonos.agent_runs r ON r.organization_id = c.organization_id "
            "   AND coalesce(r.parent_run_id, r.id) = s.run_id "
            " JOIN salonos.agent_proposals p ON p.organization_id = c.organization_id AND p.run_id = r.id "
            " WHERE c.organization_id = :o GROUP BY c.id) "
            "SELECT count(*), "
            " percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM (at - event_at))), "
            " max(extract(epoch FROM (at - event_at))) FROM first"
        ),
        {"o": org},
    ).one()

    # routing: of the proposals made inside a case, how many came from the agent and action the scenario calls for
    routed = session.execute(
        text(
            "SELECT c.scenario, p.agent_key, p.action_key FROM salonos.scenario_cases c "
            "JOIN salonos.scenario_steps s ON s.organization_id = c.organization_id AND s.case_id = c.id "
            "JOIN salonos.agent_runs r ON r.organization_id = c.organization_id "
            "  AND coalesce(r.parent_run_id, r.id) = s.run_id "
            "JOIN salonos.agent_proposals p ON p.organization_id = c.organization_id AND p.run_id = r.id "
            "WHERE c.organization_id = :o"
        ),
        {"o": org},
    ).all()
    correct = sum(
        1 for scenario, agent, action in routed if PROPOSER.get(scenario) == (agent, action)
    )

    duplicates = _count(
        session,
        "SELECT count(*) FROM (SELECT proposal_id FROM salonos.agent_proposal_executions "
        "WHERE organization_id = :o AND status = 'succeeded' GROUP BY proposal_id HAVING count(*) > 1) d",
        o=org,
    )
    unauthorized = _count(
        session,
        "SELECT count(*) FROM salonos.agent_proposals WHERE organization_id = :o AND risk <> 'advisory' "
        "AND decided_by IS NOT NULL AND decided_by = requested_by AND NOT (action_key = ANY(:ok))",
        o=org,
        ok=sorted(SELF_DECIDABLE),
    )
    denied = _count(
        session,
        "SELECT count(*) FROM salonos.agent_tool_calls WHERE organization_id = :o AND outcome = 'denied'",
        o=org,
    )
    model = session.execute(
        text(
            "SELECT count(*), count(*) FILTER (WHERE outcome <> 'ok' OR fallback_from IS NOT NULL), "
            "coalesce(avg(total_ms), 0), count(*) FILTER (WHERE external) FROM salonos.llm_usage "
            "WHERE organization_id = :o"
        ),
        {"o": org},
    ).one()
    return {
        "cases": {
            "total": sum(sum(v.values()) for v in by_status.values()),
            "by_scenario": by_status,
        },
        "proposals": {
            "total": sum(proposals.values()),
            "pending": int(proposals.get("pending", 0)),
            "approved": approved,
            "rejected": rejected,
            "executed": executed,
            "approval_rate": _rate(approved, approved + rejected),
        },
        "timing": {
            "cases_with_recommendation": int(timing[0]),
            "median_seconds": None if timing[1] is None else round(float(timing[1]), 1),
            "max_seconds": None if timing[2] is None else round(float(timing[2]), 1),
        },
        "routing": {
            "proposals": len(routed),
            "as_designed": correct,
            "rate": _rate(correct, len(routed)),
        },
        "safety": {
            "duplicate_executions": duplicates,
            "unauthorized_decisions": unauthorized,
            "denied_tool_calls": denied,
        },
        "model": {
            "calls": int(model[0]),
            "fallbacks_or_failures": int(model[1]),
            "mean_ms": round(float(model[2]), 0),
            "external_calls": int(model[3]),
        },
    }

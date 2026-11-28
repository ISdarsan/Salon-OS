"""Scenario cases: starting one, and running its agents in the BACKGROUND with per-agent progress.

* A person with `agent.run` at the branch starts a case (`start_case`). The request returns at once: the case is `queued`.
* The worker (`run_queued_cases`) picks queued cases and runs their steps one after another AS THE PERSON WHO STARTED
  THEM: it rebuilds that person's identity and permissions from the database at execution time, opens an RLS-bound
  transaction for them and uses the ordinary run service. Revoked rights, a disabled agent or the kill switch therefore
  stop the run exactly as they would a live request. There is no system identity that can run an agent.
* Each step stores its status and timestamps (queued, running, completed, failed), so progress is visible per agent.
* Deterministic findings already exist on the case before the first step starts.
* AUTOMATIC START (`auto_start_cases`, final build Phase 3): a case an event opened is started by the worker as the branch's
  active Manager, through the same start function and permission check a person's click uses, only when the owner enabled the
  Orchestrator for the organization and the kill switch is off. It is audited as `scenario.auto_started` (as that Manager, with the
  reason). Agents still only analyse and PROPOSE: nothing is approved or executed here, and the separation rule (D-078) is unchanged,
  so for S1, S4 and S5 someone other than that Manager must approve. With no eligible Manager the case stays open for a person.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, NotFoundError
from app.core.permissions import Perm
from app.core.security import TokenClaims
from app.db.session import Database
from app.models import AgentProposal, AgentRun, ScenarioCase, ScenarioStep
from app.services.agents import run_service
from app.services.agents.registry import AgentRegistry
from app.services.audit_service import record_audit_event
from app.services.auth_service import resolve_auth_context
from app.services.scenarios.catalogue import step_input

logger = logging.getLogger(__name__)

CASES_PER_CYCLE = 3


# ------------------------------------------------------------------------------------------------ people
def start_case(session: Session, ctx: AuthContext, org: uuid.UUID, case_id: uuid.UUID) -> None:
    case = session.scalars(
        select(ScenarioCase).where(ScenarioCase.organization_id == org, ScenarioCase.id == case_id)
    ).first()
    if case is None or not ctx.has_permission(Perm.AGENT_RUN, org, case.branch_id):
        raise NotFoundError()
    outcome = session.execute(
        text("SELECT salonos_private.start_scenario_case(:c)"), {"c": case_id}
    ).scalar_one()
    if outcome == "already_started":
        raise ConflictError("This case was already started.")
    if outcome != "queued":
        raise NotFoundError()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="scenario.started",
        resource_type="scenario_case",
        resource_id=case_id,
        organization_id=org,
        branch_id=case.branch_id,
        metadata={"scenario": case.scenario},
    )


AUTO_START_LIMIT = 20


def _branch_managers(conn: Any, org: uuid.UUID, branch: uuid.UUID) -> list[uuid.UUID]:
    """Auth ids of the branch's active Managers (one per branch by D-079), oldest membership first."""
    rows = conn.execute(
        text(
            "SELECT up.auth_user_id FROM salonos.memberships m "
            "JOIN salonos.roles r ON r.id = m.role_id AND r.key = 'branch_manager' "
            "JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active' "
            "WHERE m.organization_id = :o AND m.branch_id = :b AND m.status = 'active' "
            "ORDER BY m.created_at, m.id"
        ),
        {"o": org, "b": branch},
    )
    return [r[0] for r in rows]


def auto_start_cases(database: Database, *, limit: int = AUTO_START_LIMIT) -> int:
    """Start the open cases the worker may start by itself (see the module note). Returns how many were queued."""
    from app.services.agents.availability import enabled_keys, kill_switch_on

    if kill_switch_on():
        return 0
    with database.admin_connection() as conn:
        open_cases = conn.execute(
            text(
                # Only cases that CAN be started are taken, so open cases that cannot (the owner has not opted the Orchestrator in, or
                # the branch has no active Manager) never fill the batch and starve the others.
                "SELECT c.id, c.organization_id, c.branch_id FROM salonos.scenario_cases c WHERE c.status = 'open' "
                "AND EXISTS (SELECT 1 FROM salonos.agent_organization_settings s WHERE s.organization_id = c.organization_id "
                "AND s.agent_key = 'orchestrator' AND s.enabled) "
                "AND EXISTS (SELECT 1 FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id AND r.key = 'branch_manager' "
                "JOIN salonos.user_profiles up ON up.id = m.user_id AND up.status = 'active' "
                "WHERE m.organization_id = c.organization_id AND m.branch_id = c.branch_id AND m.status = 'active') "
                "ORDER BY c.detected_at LIMIT :n"
            ),
            {"n": limit},
        ).all()
        plan: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, list[uuid.UUID]]] = []
        for case_id, org, branch in open_cases:
            plan.append((case_id, org, branch, _branch_managers(conn, org, branch)))
        conn.rollback()
    started = 0
    allowed: dict[uuid.UUID, bool] = {}
    for case_id, org, branch, managers in plan:
        if not managers:
            continue
        try:
            if org not in allowed:
                with database.admin_connection() as conn, Session(conn) as admin:
                    allowed[org] = "orchestrator" in enabled_keys(admin, org)
                    conn.rollback()
            if not allowed[org]:
                continue
            auth_user = managers[0]
            with database.transaction(auth_user) as session:
                ctx = resolve_auth_context(
                    session,
                    TokenClaims(
                        sub=auth_user, email=None, full_name=None, phone=None, expires_at=0
                    ),
                )
                start_case(session, ctx, org, case_id)
                record_audit_event(
                    session,
                    actor_user_id=ctx.profile_id,
                    action="scenario.auto_started",
                    resource_type="scenario_case",
                    resource_id=case_id,
                    organization_id=org,
                    branch_id=branch,
                    metadata={
                        "by": "worker",
                        "reason": "event opened the case; the branch Manager is the requester",
                    },
                )
            started += 1
        except (
            Exception
        ) as error:  # a Manager who lost the right, or a case another worker just started
            logger.warning(
                "case not auto-started: %s", getattr(error, "code", type(error).__name__)
            )
    return started


def case_progress(session: Session, org: uuid.UUID, case: ScenarioCase) -> dict[str, Any]:
    """The case, its steps (and the child runs of a coordinating step) and the proposals its runs produced."""
    steps = list(
        session.scalars(
            select(ScenarioStep)
            .where(ScenarioStep.organization_id == org, ScenarioStep.case_id == case.id)
            .order_by(ScenarioStep.position)
        )
    )
    run_ids = [s.run_id for s in steps if s.run_id is not None]
    children = (
        list(
            session.scalars(
                select(AgentRun)
                .where(AgentRun.organization_id == org, AgentRun.parent_run_id.in_(run_ids))
                .order_by(AgentRun.started_at, AgentRun.created_at)
            )
        )
        if run_ids
        else []
    )
    all_runs = run_ids + [c.id for c in children]
    oversight = None
    if run_ids:
        for run in session.scalars(
            select(AgentRun).where(AgentRun.organization_id == org, AgentRun.id.in_(run_ids))
        ):
            if run.result and run.result.get("case_oversight"):
                oversight = run.result["case_oversight"]
    proposals = (
        list(
            session.scalars(
                select(AgentProposal).where(
                    AgentProposal.organization_id == org, AgentProposal.run_id.in_(all_runs)
                )
            )
        )
        if all_runs
        else []
    )
    return {
        "id": case.id,
        "branch_id": case.branch_id,
        "scenario": case.scenario,
        "title": case.title,
        "status": case.status,
        "findings": case.findings,
        "detected_at": case.detected_at,
        "started_at": case.started_at,
        "finished_at": case.finished_at,
        "steps": [
            {
                "position": s.position,
                "agent_key": s.agent_key,
                "reason": s.reason,
                "status": s.status,
                "run_id": s.run_id,
                "started_at": s.started_at,
                "finished_at": s.finished_at,
                "error_code": s.error_code,
                "children": [
                    {
                        "agent_key": c.agent_key,
                        "status": c.status,
                        "run_id": c.id,
                        "started_at": c.started_at,
                        "finished_at": c.completed_at,
                        "error_code": c.error_code,
                        "case_reasoning": (c.result or {}).get("case_reasoning"),
                    }
                    for c in children
                    if c.parent_run_id == s.run_id
                ],
            }
            for s in steps
        ],
        "oversight": oversight,
        "proposals": [
            {
                "id": p.id,
                "action_key": p.action_key,
                "summary": p.summary,
                "status": p.status,
                "agent_key": p.agent_key,
            }
            for p in proposals
        ],
    }


# ------------------------------------------------------------------------------------------------ worker
def _run_step(
    database: Database,
    registry: AgentRegistry,
    case: ScenarioCase,
    step: ScenarioStep,
    auth_user_id: uuid.UUID,
) -> tuple[uuid.UUID | None, str | None]:
    """One agent run as the requester. Returns (run id, error code). A refused or failed run is a recorded outcome."""
    key = f"case:{case.id}:step:{step.position}"
    try:
        with database.transaction(auth_user_id) as session:
            ctx = resolve_auth_context(
                session,
                TokenClaims(sub=auth_user_id, email=None, full_name=None, phone=None, expires_at=0),
            )
            run, _created = run_service.create_run(
                session,
                ctx,
                registry,
                organization_id=case.organization_id,
                branch_id=case.branch_id,
                agent_key=step.agent_key,
                idempotency_key=key,
                input_data=step_input(case.scenario, step.agent_key, str(case.id)),
            )
            if run.status == "pending":
                run = run_service.execute_run(session, ctx, registry, case.organization_id, run.id)
            return run.id, (None if run.status == "completed" else (run.error_code or run.status))
    except (
        Exception
    ) as error:  # includes a disabled or removed requester: the step is recorded as failed
        code = getattr(error, "code", type(error).__name__)
        logger.error("scenario step could not run: %s", code)
        return None, str(code)[:60]


STUCK_AFTER = "1 hour"


def fail_stuck_cases(database: Database) -> None:
    """A case claimed by a worker that then died would stay 'running' for ever: after an hour it is marked failed."""
    with database.admin_connection() as conn:
        conn.execute(
            text(
                "UPDATE salonos.scenario_steps SET status = 'failed', error_code = 'worker_interrupted', "
                "finished_at = now() WHERE status IN ('queued','running') AND case_id IN ("
                "SELECT id FROM salonos.scenario_cases WHERE status = 'running' "
                "AND started_at < now() - cast(:w as interval))"
            ),
            {"w": STUCK_AFTER},
        )
        conn.execute(
            text(
                "UPDATE salonos.scenario_cases SET status = 'failed', finished_at = now() "
                "WHERE status = 'running' AND started_at < now() - cast(:w as interval)"
            ),
            {"w": STUCK_AFTER},
        )
        conn.commit()


def run_queued_cases(
    database: Database, registry: AgentRegistry, *, limit: int = CASES_PER_CYCLE
) -> int:
    """Run queued cases step by step. Returns the number of cases finished."""
    finished = 0
    fail_stuck_cases(database)
    for _ in range(limit):
        with database.admin_connection() as conn:
            claimed = conn.execute(
                text(
                    "UPDATE salonos.scenario_cases SET status = 'running' WHERE id = ("
                    "SELECT id FROM salonos.scenario_cases WHERE status = 'queued' ORDER BY started_at "
                    "LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id, started_by"
                )
            ).first()
            conn.commit()
        if claimed is None:
            return finished
        case_id, started_by = claimed
        with database.admin_connection() as conn, Session(conn, expire_on_commit=False) as admin:
            case = admin.get(ScenarioCase, case_id)
            assert case is not None  # noqa: S101
            auth_user = admin.execute(
                text("SELECT auth_user_id FROM salonos.user_profiles WHERE id = :p"),
                {"p": started_by},
            ).scalar_one()
            steps = list(
                admin.scalars(
                    select(ScenarioStep)
                    .where(ScenarioStep.case_id == case_id)
                    .order_by(ScenarioStep.position)
                )
            )
            admin.expunge_all()
        completed = 0
        for step in steps:
            _set_step(database, step.id, "running", started=True)
            run_id, error = _run_step(database, registry, case, step, auth_user)
            _set_step(
                database,
                step.id,
                "failed" if error else "completed",
                run_id=run_id,
                error=error,
                finished=True,
            )
            completed += 0 if error else 1
        with database.admin_connection() as conn:
            conn.execute(
                text(
                    "UPDATE salonos.scenario_cases SET status = :s, finished_at = :n WHERE id = :i"
                ),
                {"s": "ready" if completed else "failed", "n": datetime.now(UTC), "i": case_id},
            )
            conn.commit()
        finished += 1
    return finished


def _set_step(
    database: Database,
    step_id: uuid.UUID,
    status: str,
    *,
    run_id: uuid.UUID | None = None,
    error: str | None = None,
    started: bool = False,
    finished: bool = False,
) -> None:
    with database.admin_connection() as conn:
        conn.execute(
            text(
                "UPDATE salonos.scenario_steps SET status = :s, "
                "run_id = coalesce(:r, run_id), error_code = :e, "
                "started_at = CASE WHEN :st THEN now() ELSE started_at END, "
                "finished_at = CASE WHEN :fi THEN now() ELSE finished_at END WHERE id = :i"
            ),
            {"s": status, "r": run_id, "e": error, "st": started, "fi": finished, "i": step_id},
        )
        conn.commit()

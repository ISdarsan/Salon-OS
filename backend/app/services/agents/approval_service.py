"""Human approval of agent proposals.

Approving or rejecting RECORDS a decision. It executes nothing: no code in this milestone turns an approved proposal
into a business action, and a future executor must be a separate, explicitly verified flow.

Rules (each also enforced by row-level security or a constraint, so a missed check here still fails closed):
  * only a human with `agent.approve` AT THE PROPOSAL'S BRANCH may decide (the agent is not a user and has no grants);
  * if the proposal names a required permission, the approver must hold it at that branch too;
  * the approver must not be the person who started the run (separation of duties), EXCEPT for the two scenario actions
    in SELF_DECIDABLE (the branch Manager decides the S2 and S3 proposals of a case they started; audited, also enforced
    by the database, migration 0034);
  * a decided proposal is final.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.context import AuthContext
from app.core.permissions import Perm
from app.models import AgentProposal, AgentRun, FinanceSettings
from app.services.agents import audit
from app.services.agents.errors import (
    ProposalAlreadyDecidedError,
    ProposalDecisionError,
    ProposalNotFoundError,
    RunNotCompletedError,
)
from app.services.agents.registry import ADVISORY, normalize_risk

REORDER_ACTION = "inventory.reorder_review"


def reorder_limit_for(
    session: Session, ctx: AuthContext, organization_id: uuid.UUID
) -> Decimal | None:
    """The order value this person may approve for a reorder. None = no ceiling (the Admin). A non-Admin gets the limit the
    Admin set; when none is set, only the Admin approves (the business has not decided an amount)."""
    if ctx.has_permission(Perm.FINANCE_CONFIGURE, organization_id, None):
        return None
    row = session.get(FinanceSettings, organization_id)
    if row is None or row.reorder_manager_limit is None:
        raise ProposalDecisionError(
            "No reorder limit has been set: only the Admin can approve a reorder."
        )
    return Decimal(row.reorder_manager_limit)


# Mirrors the constraint and policy of migration 0034. Everything else keeps the separation rule.
SELF_DECIDABLE = frozenset({"scheduling.reassign_booking", "cx.complaint_followup"})


def get_proposal(
    session: Session, organization_id: uuid.UUID, proposal_id: uuid.UUID
) -> AgentProposal:
    proposal = session.get(AgentProposal, proposal_id)
    if proposal is None or proposal.organization_id != organization_id:
        raise ProposalNotFoundError()
    return proposal


def list_proposals(
    session: Session,
    organization_id: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[AgentProposal], int]:
    base = select(AgentProposal).where(AgentProposal.organization_id == organization_id)
    if branch_id is not None:
        base = base.where(AgentProposal.branch_id == branch_id)
    if status is not None:
        base = base.where(AgentProposal.status == status)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.scalars(
        base.order_by(AgentProposal.created_at.desc(), AgentProposal.id).limit(limit).offset(offset)
    )
    return list(rows), total


def decide_proposal(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    proposal_id: uuid.UUID,
    *,
    approve: bool,
    note: str | None,
) -> AgentProposal:
    proposal = get_proposal(session, organization_id, proposal_id)
    if proposal.status != "pending":
        raise ProposalAlreadyDecidedError()
    run = session.get(AgentRun, proposal.run_id)
    if run is None or run.status != "completed":
        # a failed, cancelled, pending or running run never makes an actionable proposal
        raise RunNotCompletedError()
    risk = normalize_risk(proposal.risk)  # fail closed: anything unknown is consequential
    self_decision = proposal.requested_by == ctx.profile_id
    if self_decision and risk != ADVISORY and proposal.action_key not in SELF_DECIDABLE:
        raise ProposalDecisionError(
            "A consequential proposal must be decided by someone other than the person who started the run."
        )
    if not ctx.has_permission(Perm.AGENT_APPROVE, proposal.organization_id, proposal.branch_id):
        raise ProposalDecisionError()
    if proposal.action_key == REORDER_ACTION and approve:
        reorder_limit_for(
            session, ctx, proposal.organization_id
        )  # raises for a non-Admin when no limit is set
    if proposal.required_permission is not None and not ctx.has_permission(
        proposal.required_permission, proposal.organization_id, proposal.branch_id
    ):
        raise ProposalDecisionError("You do not hold the permission this action needs.")

    proposal.status = "approved" if approve else "rejected"
    proposal.decided_by = ctx.profile_id
    proposal.decided_at = datetime.now(UTC)
    proposal.decision_note = (note or "").strip()[:500] or None
    try:
        session.flush()
    except StaleDataError as exc:  # row-level security matched no row: the caller may not decide it
        raise ProposalDecisionError() from exc
    if run is not None:
        audit.record(
            session,
            ctx,
            audit.AgentAction.PROPOSAL_APPROVED if approve else audit.AgentAction.PROPOSAL_REJECTED,
            run,
            {
                "proposal_id": str(proposal.id),
                "action": proposal.action_key,
                "risk": risk,
                "self_decided": self_decision,
                "executed": False,
            },
            resource_type="agent_proposal",
            resource_id=proposal.id,
        )
    return proposal

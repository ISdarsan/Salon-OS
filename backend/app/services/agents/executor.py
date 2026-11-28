"""Executor for APPROVED agent proposals.

This is NOT a generic tool runner. It is a small, code-defined table of executors, one per proposable action, and each
executor only calls an existing deterministic business service (which applies its own permission, RLS, validation and
idempotency rules). The language model is never involved: by the time anything runs, a human has approved the exact
proposal and a human supplies any missing parameter (the agent never invents a quantity or a supplier).

Every execution re-checks, at execution time and as the CALLER:
  * the proposal exists in this organization and is `approved` (a rejected or pending one never runs);
  * the approval has not expired (`AGENT_APPROVAL_TTL_HOURS` after the decision);
  * the agent still proposes this action and an executor is registered for it;
  * the caller holds `agent.approve` and the action's own permission at the proposal's branch;
  * nothing was executed successfully before (one success per proposal, enforced by a partial unique index).
Proposal content is immutable in the database (trigger), so the executed payload is exactly the approved payload; its
sha256 is stored with every attempt.

A failed attempt rolls back its business effect (savepoint), is recorded as `failed`, and may be retried. A retry after a
success is refused, and the business service is called with a key derived from the proposal id, so even a lost response
cannot create a second purchase order.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import AuthContext
from app.core.errors import AppError
from app.core.permissions import Perm
from app.models import AgentProposal, AgentProposalExecution, StockLevel
from app.schemas.inventory import (
    Cost,
    EntryLine,
    Note,
    PoLineIn,
    PurchaseOrderCreate,
    Qty,
    StockEntry,
    Unit,
)
from app.schemas.scheduling import AssignBody
from app.services import appointment_service, inventory_service
from app.services.agents import approval_service as approvals
from app.services.agents.errors import (
    InvalidAgentInputError,
    ProposalAlreadyExecutedError,
    ProposalDecisionError,
    ProposalExpiredError,
    ProposalNotApprovedError,
    ProposalNotExecutableError,
)
from app.services.agents.registry import AgentRegistry
from app.services.audit_service import record_audit_event

EXECUTED = "agent.proposal.executed"
EXECUTION_FAILED = "agent.proposal.execution_failed"


# ----------------------------------------------------------------------------------------------- the executor table
@dataclass(frozen=True)
class Executor:
    """What it takes to carry out one action: the human-supplied parameters and the deterministic service call."""

    params_model: type[BaseModel]
    run: Callable[[Session, AuthContext, AgentProposal, Any], tuple[str, uuid.UUID]]


class ReorderParams(BaseModel):
    """What a person adds to an `inventory.reorder_review` proposal. The product comes from the proposal itself,
    so an attempt to name another product (or any unknown field) is an error, not silently ignored."""

    model_config = ConfigDict(extra="forbid")

    supplier_id: uuid.UUID
    quantity: Qty
    unit: Unit
    unit_cost: Cost | None = None
    note: Note | None = None


def _draft_purchase_order(
    session: Session, ctx: AuthContext, proposal: AgentProposal, params: ReorderParams
) -> tuple[str, uuid.UUID]:
    """Creates a DRAFT purchase order for the one product named in the approved proposal. It is never placed or
    received here: stock and money are untouched until people place and receive the order through the normal flow."""
    product = (proposal.payload or {}).get("product_id")
    try:
        product_id = uuid.UUID(str(product))
    except ValueError:
        raise ProposalNotExecutableError() from None
    limit = approvals.reorder_limit_for(session, ctx, proposal.organization_id)
    if (
        limit is not None
    ):  # not the Admin: the order value must be known and within the Admin's limit
        value = (
            None
            if params.unit_cost is None
            else Decimal(params.quantity) * Decimal(params.unit_cost)
        )
        if value is None or value > limit:
            raise ProposalDecisionError(
                "This order is above the reorder limit (or has no unit cost): the Admin must approve it."
            )
    body = PurchaseOrderCreate(
        supplier_id=params.supplier_id,
        place=False,
        notes=params.note,
        lines=[
            PoLineIn(
                product_id=product_id,
                quantity=params.quantity,
                unit=params.unit,
                unit_cost=params.unit_cost,
                note=f"From agent proposal {proposal.id}",
            )
        ],
    )
    # the key is derived from the proposal: a retry of the same execution can never create a second order
    order, _created = inventory_service.create_po(
        session,
        ctx,
        proposal.organization_id,
        proposal.branch_id,
        body,
        f"agent-proposal-{proposal.id}",
    )
    return "purchase_order", order.id


class NoParams(BaseModel):
    """Actions whose every detail comes from the approved proposal: a person adds nothing."""

    model_config = ConfigDict(extra="forbid")


def _payload_uuid(proposal: AgentProposal, key: str) -> uuid.UUID:
    try:
        return uuid.UUID(str((proposal.payload or {}).get(key)))
    except ValueError:
        raise ProposalNotExecutableError() from None


class ShelfRecountParams(BaseModel):
    """S1: a person has looked at the shelf. `adjust` needs the count they verified; `recount` asks for another count."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["adjust", "recount"]
    verified_quantity: Qty | None = None
    # How many units the person really SAW on the shelf. It is the verdict on the vision count (not on total stock).
    shelf_count_seen: Annotated[int, Field(ge=0, le=100_000)] | None = None
    note: Note | None = None


def _shelf_recount(
    session: Session, ctx: AuthContext, proposal: AgentProposal, params: ShelfRecountParams
) -> tuple[str, uuid.UUID]:
    """A shelf count is evidence, not stock: stock changes only by the count a person verified, through the normal
    adjustment service, once (the key comes from the proposal)."""
    product_id = _payload_uuid(proposal, "product_id")
    if params.shelf_count_seen is not None:
        verdict = session.execute(
            text("SELECT salonos_private.record_shelf_verdict(:o, :n)"),
            {"o": _payload_uuid(proposal, "observation_id"), "n": params.shelf_count_seen},
        ).scalar_one()
        if verdict != "recorded":
            raise ProposalNotExecutableError()  # the count was already judged (or not yours to judge)
    if params.decision == "recount":
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="inventory.recount_requested",
            resource_type="agent_proposal",
            resource_id=proposal.id,
            organization_id=proposal.organization_id,
            branch_id=proposal.branch_id,
            metadata={"product_id": str(product_id)},
        )
        return "recount_request", proposal.id
    if params.verified_quantity is None:
        raise ProposalNotExecutableError()
    facts = inventory_service.product_facts(session, proposal.organization_id, product_id)
    current = session.scalar(
        select(StockLevel.quantity).where(
            StockLevel.organization_id == proposal.organization_id,
            StockLevel.branch_id == proposal.branch_id,
            StockLevel.product_id == product_id,
        )
    ) or Decimal(0)
    delta = Decimal(params.verified_quantity) - current
    if delta == 0:
        return "no_adjustment_needed", proposal.id
    movements, _created = inventory_service.record_entry(
        session,
        ctx,
        proposal.organization_id,
        proposal.branch_id,
        StockEntry(
            movement_type="adjustment",
            direction="increase" if delta > 0 else "decrease",
            reason=f"Shelf count verified by a person (agent proposal {proposal.id})",
            lines=[EntryLine(product_id=product_id, quantity=abs(delta), unit=facts.base_unit)],
        ),
        f"agent-proposal-{proposal.id}",
    )
    return "stock_movement", movements[0].id


class ReassignParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staff_id: uuid.UUID


def _reassign_booking(
    session: Session, ctx: AuthContext, proposal: AgentProposal, params: ReassignParams
) -> tuple[str, uuid.UUID]:
    """S2: only a stylist the proposal named as available can be chosen; the normal assignment service re-checks the
    schedule, then the customer's transactional message is queued (once)."""
    appointment_id = _payload_uuid(proposal, "appointment_id")
    candidates = {str(c) for c in (proposal.payload or {}).get("candidate_staff_ids", [])}
    if str(params.staff_id) not in candidates:
        raise ProposalNotExecutableError()
    before = session.execute(
        text("SELECT staff_id, status FROM salonos.appointments WHERE id = :a"),
        {"a": appointment_id},
    ).one_or_none()
    if before is None or before[1] not in ("PENDING", "CONFIRMED"):
        raise ProposalNotExecutableError()  # cancelled, done or gone: nothing to reassign
    appointment_service.assign(
        session,
        ctx,
        proposal.organization_id,
        appointment_id,
        AssignBody(staff_id=params.staff_id),
    )
    if before[0] != params.staff_id:  # tell the customer only when the stylist really changed
        outcome = session.execute(
            text("SELECT salonos_private.queue_booking_staff_change(:a, :p)"),
            {"a": appointment_id, "p": proposal.id},
        ).scalar_one()
        if outcome == "no_approved_proposal":
            raise ProposalNotExecutableError()
    return "appointment", appointment_id


def _complaint_followup(
    session: Session, ctx: AuthContext, proposal: AgentProposal, params: NoParams
) -> tuple[str, uuid.UUID]:
    """S3: queues the follow-up message template for the customer of the opened complaint (no wording is invented here)."""
    complaint_id = _payload_uuid(proposal, "complaint_id")
    outcome = session.execute(
        text("SELECT salonos_private.queue_complaint_followup(:c, :p)"),
        {"c": complaint_id, "p": proposal.id},
    ).scalar_one()
    if outcome not in ("queued",):
        raise ProposalNotExecutableError()
    return "complaint_followup", complaint_id


def _winback_offer(
    session: Session, ctx: AuthContext, proposal: AgentProposal, params: NoParams
) -> tuple[str, uuid.UUID]:
    """S5: one marketing message per customer, each checked for consent by the database when queued and again when sent."""
    payload = proposal.payload or {}
    slots = [str(x) for x in payload.get("slots", [])][:6]
    queued = 0
    for raw in payload.get("customer_ids", [])[:200]:
        outcome = session.execute(
            text(
                "SELECT o_outcome FROM salonos_private.enqueue_notification("
                ":o, 'winback_offer', 'marketing', 'winback_offer', cast(:c as uuid), NULL, "
                "jsonb_build_object('slots', cast(:s as jsonb)), :k, NULL, NULL)"
            ),
            {
                "o": proposal.organization_id,
                "c": str(raw),
                "s": json.dumps(slots),
                "k": f"winback_offer:{proposal.id}:{raw}",
            },
        ).scalar_one()
        queued += 1 if outcome == "queued" else 0
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="marketing.offer_queued",
        resource_type="agent_proposal",
        resource_id=proposal.id,
        organization_id=proposal.organization_id,
        branch_id=proposal.branch_id,
        metadata={"queued": queued, "customers": len(payload.get("customer_ids", []))},
    )
    return "marketing_batch", proposal.id


EXECUTORS: dict[str, Executor] = {
    "inventory.reorder_review": Executor(ReorderParams, _draft_purchase_order),
    "inventory.shelf_recount": Executor(ShelfRecountParams, _shelf_recount),
    "scheduling.reassign_booking": Executor(ReassignParams, _reassign_booking),
    "cx.complaint_followup": Executor(NoParams, _complaint_followup),
    "cx.winback_offer": Executor(NoParams, _winback_offer),
}


# ----------------------------------------------------------------------------------------------- the flow
def payload_hash(proposal: AgentProposal) -> str:
    canonical = json.dumps(
        {
            "action": proposal.action_key,
            "branch": str(proposal.branch_id),
            "payload": proposal.payload,
        },
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _check_executable(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    proposal: AgentProposal,
    registry: AgentRegistry,
    now: datetime,
) -> Executor:
    if proposal.status != "approved" or proposal.decided_at is None:
        raise ProposalNotApprovedError()
    ttl = timedelta(hours=get_settings().agent_approval_ttl_hours)
    if now > proposal.decided_at + ttl:
        raise ProposalExpiredError()
    agent = registry.agent(proposal.agent_key)
    spec = None if agent is None else agent.action(proposal.action_key)
    executor = EXECUTORS.get(proposal.action_key)
    if spec is None or executor is None:
        raise ProposalNotExecutableError()
    # re-checked now, as the caller, at the proposal's own branch
    if not ctx.has_permission(Perm.AGENT_APPROVE, organization_id, proposal.branch_id):
        raise ProposalDecisionError()
    needed = proposal.required_permission or spec.required_permission
    if needed is not None and not ctx.has_permission(needed, organization_id, proposal.branch_id):
        raise ProposalDecisionError("You do not hold the permission this action needs.")
    return executor


def _succeeded(session: Session, proposal_id: uuid.UUID) -> AgentProposalExecution | None:
    return session.scalars(
        select(AgentProposalExecution).where(
            AgentProposalExecution.proposal_id == proposal_id,
            AgentProposalExecution.status == "succeeded",
        )
    ).first()


def execute_proposal(
    session: Session,
    ctx: AuthContext,
    organization_id: uuid.UUID,
    proposal_id: uuid.UUID,
    raw_params: dict[str, Any],
    registry: AgentRegistry,
    *,
    now: datetime | None = None,
) -> AgentProposalExecution:
    proposal = approvals.get_proposal(session, organization_id, proposal_id)
    executor = _check_executable(
        session, ctx, organization_id, proposal, registry, now or datetime.now(UTC)
    )
    try:
        params = executor.params_model.model_validate(raw_params)
    except ValidationError:
        raise InvalidAgentInputError() from None

    # one execution of one proposal at a time (released at commit); the partial unique index is the final backstop
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"agent-proposal-exec:{proposal.id}"},
    )
    if _succeeded(session, proposal.id) is not None:
        raise ProposalAlreadyExecutedError()
    attempt = (
        session.scalar(
            select(func.count())
            .select_from(AgentProposalExecution)
            .where(AgentProposalExecution.proposal_id == proposal.id)
        )
        or 0
    ) + 1

    result_type: str | None = None
    result_id: uuid.UUID | None = None
    error_code: str | None = None
    try:
        with session.begin_nested():  # the business effect is all-or-nothing
            result_type, result_id = executor.run(session, ctx, proposal, params)
    except AppError as exc:
        error_code = str(getattr(exc, "code", "execution_error"))[:60]
    except SQLAlchemyError:
        error_code = "execution_database_error"

    row = AgentProposalExecution(
        organization_id=organization_id,
        branch_id=proposal.branch_id,
        proposal_id=proposal.id,
        action_key=proposal.action_key,
        attempt=attempt,
        status="failed" if error_code else "succeeded",
        payload_hash=payload_hash(proposal),
        executed_by=ctx.profile_id,
        result_type=None if error_code else result_type,
        result_id=None if error_code else result_id,
        error_code=error_code,
    )
    session.add(row)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=EXECUTION_FAILED if error_code else EXECUTED,
        resource_type="agent_proposal",
        resource_id=proposal.id,
        organization_id=organization_id,
        branch_id=proposal.branch_id,
        metadata={
            "action": proposal.action_key,
            "attempt": attempt,
            "payload_hash": row.payload_hash,
            "result_type": row.result_type,
            "result_id": None if row.result_id is None else str(row.result_id),
            "error_code": error_code,
        },
    )
    return row


def executions_of(
    session: Session, organization_id: uuid.UUID, proposal_id: uuid.UUID
) -> list[AgentProposalExecution]:
    approvals.get_proposal(session, organization_id, proposal_id)
    return list(
        session.scalars(
            select(AgentProposalExecution)
            .where(AgentProposalExecution.proposal_id == proposal_id)
            .order_by(AgentProposalExecution.attempt)
        )
    )

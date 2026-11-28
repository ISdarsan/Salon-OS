# Approved-proposal executor

Status: implemented locally (migration 0019, `services/agents/executor.py`, two endpoints) and covered by `tests/test_agent_executor.py`;
the full backend suite passed with it (1660 passed; `TEST_RESULTS_2026-11-26.md`).

## Why it exists and what it is not

Phase 12 agents can only *propose*; approval records a decision and executes nothing (workflows E and I stop there).
The executor closes that gap for one action without giving the model, or anything generic, the ability to write.
It is **not** a generic tool runner: a code-defined table maps an action key to one executor, and an executor may only
call an existing deterministic business service as the human caller.

## Lifecycle

```
agent run (completed) ──propose──▶ proposal: pending
                                     │ human with agent.approve at the branch, not the requester
                          ┌──────────┴──────────┐
                       rejected               approved ──(TTL: AGENT_APPROVAL_TTL_HOURS, default 72)──▶ expired (no row; refused)
                       (final)                   │ human with agent.approve + the action's permission supplies parameters
                                                 ▼
                                     execution attempt ─▶ failed (recorded, effect rolled back, retry allowed)
                                                       └▶ succeeded (at most one, final)
```

Proposal status stays `pending/approved/rejected` (the database freezes a decided proposal). Execution state lives in
`agent_proposal_executions`, an append-only table of attempts.

## Controls (each one is checked at execution time, as the caller)

| Control | Where enforced |
|---|---|
| Proposal exists in the caller's organization | service (`get_proposal`) + RLS |
| Proposal is `approved` | service; RLS insert policy checks `p.status = 'approved'` |
| Approval not expired | service, `decided_at + AGENT_APPROVAL_TTL_HOURS` |
| Agent still declares the action; an executor is registered | service (registry + `EXECUTORS`) |
| Caller holds `agent.approve` at the proposal's branch | service + RLS insert policy |
| Caller holds the action's own permission (`inventory.purchase.create`) | service + the purchasing service's own check |
| Payload integrity | proposal content is immutable in the DB (trigger); sha256 of (action, branch, payload) stored with every attempt |
| Human-supplied parameters valid | pydantic model per action, `extra` unknown fields rejected by the endpoint schema |
| Single execution | advisory lock per proposal during the attempt; partial unique index `one succeeded per proposal` |
| Business effect all-or-nothing | savepoint around the service call; failure rolls it back, the attempt row is still written |
| No duplicate purchase order on retry | the purchasing service is called with key `agent-proposal-<proposal id>` (its own idempotency), plus the unique index |
| Audit | `agent.proposal.executed` / `agent.proposal.execution_failed` with attempt, hash, result id, error code; attempt table is append-only |
| Visibility | attempts readable with `agent.read` or `agent.approve` at the branch |
| The model | never in the path. It has no write tool, and registered agent tools stay read-only |

Cancellation and rejection: a rejected proposal is final and can never run. A pending proposal that nobody wants simply
stays pending; there is no auto-execution and no timer that executes anything. Approval revocation is not supported
(decisions are final by design); the TTL is the bound on how long an approval can be used.

## The one registered executor

`inventory.reorder_review` → **draft purchase order**. The agent proposes a review with *no quantity* (it never invents
one) and no supplier. The human supplies `supplier_id`, `quantity`, `unit` and optional `unit_cost`/`note`; the product comes
from the approved proposal. The result is a **draft** order: it is not placed, nothing is received, no stock or money
moves. Placing and receiving remain separate, permissioned, audited steps. So an approved agent proposal cannot, on its
own, cause a financial or inventory effect.

Other proposable actions (scheduling, quality, customer experience, refunds) deliberately have **no** executor; they
return `agent_proposal_not_executable`. Each needs its own design and a business decision (for example refund limits
are an unresolved owner decision).

## Failure handling and retry

* Validation failures (missing/invalid parameters) are `422` and record nothing.
* A business failure (unknown supplier, inactive supplier, unusable product, database error) is recorded as `failed` with a
  short error code, answered with `422` and the attempt body, and may be retried with corrected parameters.
* A retry after a success is `409 agent_proposal_already_executed`; the original result is in `/executions`.

## Known limits

* One action is executable. This is intentional; adding another is a code change with its own tests.
* Approval cannot be revoked after the decision (only expire).
* Execution is synchronous; there is no background queue (see the LangGraph evaluation: revisit when one exists).

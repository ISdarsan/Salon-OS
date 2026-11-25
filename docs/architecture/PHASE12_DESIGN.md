# Phase 12 — AI Agents & Orchestration: Agent Runtime Foundation (milestone 1)

> **Correction (language-model milestone, 2026-11-25).** Earlier sections of this document and of the Phase 12 reports
> called the Inventory, Scheduling, Quality, Customer Experience and Orchestrator agents "AI agents". At that point they
> were **deterministic Python analysers: no language model was involved.** That was not an AI product and should not have
> been described as one. The agents now make real language-model calls through a provider-independent gateway; what the
> model does, what code still decides and how every answer is checked is in `PHASE12_LLM_DESIGN.md`. Everything below about
> permissions, tools, proposals, approval, audit, the kill switch and idempotency is unchanged and still enforced in code.

Status: implemented and verified locally (not committed, not pushed, no hosted migration). Date: 2026-11-24.

This milestone builds only the **shared foundation** future agents will use. It creates **no business agents** and no
consequential action: the one registered agent (`runtime_probe`) only reads the name of the branch it runs in. The Phase 11
shelf detector is **not** connected.

## 1. Design decisions (and why)

| Decision | Reason |
|---|---|
| **The registry lives in code** (`app/services/agents/registry.py`), not in a table. | "No arbitrary unregistered agent may execute" is strongest when the set of agents is reviewed code. A row in a table could be inserted by anyone with database access. Registration validates names, versions and that every allowlisted tool exists, so a typo fails at start-up. |
| **An agent runs as the human who started it**, inside that person's RLS-bound request transaction. | An agent can never hold more authority than its requester. There is no service account, no second authorization system, no frontend-supplied claim. The existing `AuthContext` (resolved from verified memberships) and PostgreSQL row-level security apply unchanged. |
| **Only read-only tools can be registered** (`ToolDefinition.read_only` must be true). | Consequential effects can only be *proposed*. Nothing executes an approved proposal in this milestone. |
| **Runs execute synchronously** inside `POST …/execute`. | No queue, worker or new infrastructure is needed for the foundation (the brief says no new infrastructure without a clear reason). A queue can be added later behind the same `execute_run` function. |
| **Lifecycle enforced twice**: Python transition table **and** a database trigger. | A bug in either place cannot create an impossible state. |
| **Approver ≠ requester** (database CHECK, RLS policy and service rule). | Separation of duties. Documented consequence: in a one-person salon the owner cannot approve a proposal from a run they started themselves. Relax only by an explicit owner decision (see §9). |
| **No per-organization enable/disable table yet.** `enabled` is a registry flag. | Smallest complete slice. A per-organization override is listed in §9. |
| **No UI.** | Not required for the foundation; therefore no frontend change and no frontend test. |

Conflict with the brief: none that required deviating. "Safe retries without duplicating consequential actions" is met by
making the *only* consequential record (a proposal) idempotent per run, rather than by making agents transactional.

## 2. Architecture

```
HTTP (verified JWT) ─> get_auth_context (AuthContext from DB memberships) ─> route guard (agent.* permission)
        └─> run_service / approval_service (re-check exact branch grant) ─> AgentRuntime
                  call_tool():  registered? → on THIS agent's allowlist? → requester holds the tool's permission at the run's branch?
                                → run inside a savepoint → append to agent_tool_calls
                  propose():    action declared by the agent? → idempotent insert into agent_proposals (status pending)
        └─> audit_logs (existing append-only writer, redacted) ; PostgreSQL RLS underneath every table
```

Code: `app/services/agents/{registry,tools,runtime,run_service,approval_service,audit,errors}.py`,
`app/models/agent.py`, `app/schemas/agent.py`, `app/api/v1/endpoints/agents.py`, migration `0016_agent_runtime`.

### Run lifecycle

```
pending ──► running ──► completed
   │           ├──────► failed ──► pending   (retry; at most 3 executions per run)
   └► cancelled ◄┘
```
`completed` and `cancelled` are final. Each run stores `started_at`, `completed_at`, `duration_ms`, `error_code`, a short
safe `error_message`, `attempt`, redacted `input` and `result`. A failing agent is a **recorded outcome** (HTTP 200 with
`status: failed`), not an HTTP error; the raw exception is logged server-side only and never returned.

### Safe retries
* Creating a run is idempotent per (organization, requester, `Idempotency-Key`): the same key and same request returns the
  same run (`200` + `Idempotent-Replay: true`); the same key with a different request is `409 idempotency_conflict`.
* A retry re-executes the **same run row**. A proposal's dedupe key contains the run id, so retrying can never create a
  second copy (proved by `test_retry_of_a_failed_run_…`).
* Tool calls are numbered per attempt, so the trail shows exactly what each attempt did.

### Tool permission framework
A tool call succeeds only if **all** hold: the tool is registered; it is on the agent's `allowed_tools`; the requester holds
the tool's `required_permission` at the run's branch. Every attempt (succeeded / denied / failed) is appended to
`agent_tool_calls`; denials are also audited. Each tool runs in a savepoint, so a failing (or hostile) tool cannot poison
the request transaction.

### Tenant and branch isolation
Every run is bound to one organization **and** one branch (composite foreign key). The organization comes from the verified
path, the branch is checked against it (foreign branch → 404), the caller's grants come from `AuthContext`, and RLS on all
three tables filters rows a third time. Request bodies reject unknown fields (`extra="forbid"`), and `X-Organization-Id` /
`X-Branch-Id` headers are not consulted.

### Human approval
An agent can only call `propose(action_key, summary, payload)` for actions its definition declares (`proposable_actions`,
each optionally naming a permission the approver must also hold). Decisions need `agent.approve` **at the proposal's
branch**, a human who is not the requester, and a still-pending proposal. Approving or rejecting **records a decision only**
(`executed: false` in the audit event). Agents are not users and hold no grants, so an agent cannot approve anything.

### Audit
Events (`agent.run.created|started|completed|failed|cancelled|retried`, `agent.tool.denied`,
`agent.proposal.created|approved|rejected`) go through the existing `record_audit_event` (redacted, append-only table) with
actor, organization, branch, agent key/version, run id, status, attempt and error *codes*. Tool arguments/results, run input
and results are passed through `app.core.redaction` and capped at 4 KB. `agent_tool_calls` is append-only for the
application role (SELECT, INSERT only) and by trigger for everyone (UPDATE/DELETE/TRUNCATE refused); `audit_logs` was already
append-only. A hostile tool that tries to rewrite either is stopped by the database (tested).

## 3. Data model (migration `0016_agent_runtime`, additive)

| Table | Purpose | Key constraints |
|---|---|---|
| `agent_runs` | One row per run | FK (org, branch); `UNIQUE(org, requested_by, idempotency_key)`; CHECKs on status, attempt 0–5, timing consistency, failed⇒error_code; trigger `agent_run_guard` (transitions, frozen identity, attempt never decreases) |
| `agent_tool_calls` | Append-only call trail | FK (org, branch, run); `UNIQUE(run, attempt, seq)`; outcome ∈ succeeded/denied/failed; immutable triggers |
| `agent_proposals` | Proposed actions | FK (org, branch, run); `UNIQUE(org, dedupe_key)`; `decided_by ≠ requested_by`; status/decision consistency; trigger `agent_proposal_guard` (content frozen, only pending→decided) |

Row-level security (forced) on all three; app role grants: `agent_runs` SELECT/INSERT + UPDATE of the lifecycle columns only;
`agent_tool_calls` SELECT/INSERT; `agent_proposals` SELECT/INSERT + UPDATE of the decision columns only. No DELETE anywhere.
`downgrade` refuses while runs exist.

## 4. Permissions (new: `agent.read`, `agent.run`, `agent.approve`)

| Role | read | run | approve |
|---|---|---|---|
| Owner (org-wide) | ✔ | ✔ | ✔ |
| Branch manager (own branch) | ✔ | ✔ | ✔ |
| Accountant, Receptionist, Staff, Customer, delegation/add-on roles | – | – | – |

Nothing else changed; the golden role bundle and access matrix were regenerated and reviewed (only these additions).
Granting agent access to other roles is an owner decision (§9). Visibility: `agent.read` at the branch, or being the
requester of the run/proposal.

## 5. API (all under `/api/v1/organizations/{organization_id}`)

| Method & path | Guard | Notes |
|---|---|---|
| `GET /agents` | agent.read or agent.run (any scope) | Registry metadata: key, name, description, version, enabled, allowed tools, proposable actions |
| `POST /branches/{branch_id}/agent-runs` | agent.run at the branch | Body `{agent_key, input}`; header `Idempotency-Key`; `201` new / `200` replay; `404 agent_not_found`, `409 agent_disabled` |
| `GET /agent-runs`, `GET /agent-runs/{id}` | agent.read or agent.run (RLS narrows) | List filters: `branch_id`, `status`, paging. Detail includes tool calls and proposals |
| `POST /agent-runs/{id}/execute` | requester | `409 invalid_run_transition` unless pending |
| `POST /agent-runs/{id}/cancel` | requester, or agent.approve at the branch | pending/running only |
| `POST /agent-runs/{id}/retry` | requester | failed only; `409 retry_limit_reached` after 3 executions |
| `GET /agent-proposals` | agent.read or agent.run (RLS narrows) | filters `branch_id`, `status` |
| `POST /agent-proposals/{id}/approve` · `/reject` | agent.approve at the branch, not the requester | Body `{note?}`; records a decision only |

All ten routes are classified in `tests/authz/route_registry.json` (enforced by `test_authz_registry`).

## 6. Adding an agent later (checklist)
1. Register any new **read-only** tool (it names the permission it needs). 2. Register the agent with an explicit
`allowed_tools` and `proposable_actions`. 3. Add a test that it cannot use a tool off its list. 4. Any consequential effect
must be a proposal; an *executor* for approved proposals is a separate, separately reviewed flow that does not exist yet.

## 7. Tests

New files: `test_agent_registry.py`, `test_agent_lifecycle.py`, `test_agent_authz.py`, `test_agent_approvals.py`,
`test_agent_audit.py` (+ `agent_helpers.py`). Coverage: registry validation; every valid and invalid transition (code and
database); idempotent create; failure without leaking internals; retry without duplicate proposals and the retry limit;
role/branch/organization isolation including RLS-level inserts; allowlist, unknown tool and missing-permission denials;
approval permissions, separation of duties, finality, approver-permission requirement, no execution of approvals;
audit events, redaction of secrets, append-only trail, a hostile tool unable to rewrite audit data.
Results are recorded in §8.

## 8. Verification results
Run on 2026-11-24 against an isolated local PostgreSQL (embedded, throw-away database; no hosted database touched).

| Check | Result |
|---|---|
| Full backend suite (`pytest`, `REQUIRE_DB_TESTS=1`) | **1,395 passed, 0 failed** (12 m 26 s). Before this milestone: 1,340-ish existing tests; Phase 12 adds the agent test files, including a migration test |
| `ruff check app tests` | clean |
| `mypy` (strict) on `app` and `tests` | no issues (261 files) |
| Route/permission goldens (`test_authz_registry`) | pass; the regenerated bundle and matrix differ only by the agent additions (owner and branch manager) |
| Schema/model comparison, RLS-on-every-table, SQL verifier | pass after updating their table/permission counts (88 to 91 tables, 103 to 106 owner permissions, +3 permissions in the Phase 7 migration count) |
| Frontend | **not touched, so not re-run** (no UI was introduced) |

Regressions found and fixed during the work: (1) a tool that failed with a database error aborted the request transaction, so the run could not be recorded as failed; each tool call now runs in its own savepoint (covered by `test_an_agent_tool_cannot_rewrite_the_audit_log_or_its_own_trail`). (2) Hard-coded table and permission counts in four existing tests, updated for the three new tables and permissions.

Not committed, not pushed, no hosted migration applied. `git status` shows only the Phase 12 files plus the existing `.gitignore` edit.

## 9. Open decisions / limits
* **Separation of duties** blocks a requester from approving their own run's proposals even if they are the owner. Confirm or relax.
* **Per-organization enablement** of agents (an Owner switch) is not built; `enabled` is global in the registry.
* **Other roles** (accountant, receptionist, staff) get no agent access; decide before the first business agent.
* **No executor** for approved proposals; **no queue/worker**: runs execute inline and must stay short (an agent handler that
  runs long would hold the request open).
* **No UI** (documented API only); a review screen for proposals is a later milestone.
* A database error raised by agent *code* outside a tool call is not isolated by a savepoint (agents reach the database only
  through tools, which are).

---

# Milestone 2 — Policy, business agents, orchestrator, UI, evaluation (2026-11-25)

This section supersedes the "no business agents", "no per-organization enablement" and "no UI" statements above.
Still true: agents are read-only, every consequential effect is only a *proposal*, approval records a decision and
executes nothing, the Phase 11 shelf detector is not connected, nothing is committed, pushed or deployed.

## 10. Risk policy and decision rules
Every proposable action (`ActionSpec`) declares a risk tier in code; an agent cannot choose, change or downgrade it
(stored on the proposal; a database trigger rejects later changes — "immutable"). A missing or unrecognised tier is
treated as **consequential** (fail closed).

| Tier | Meaning | Who may decide |
|---|---|---|
| ADVISORY | A recommendation that changes nothing | The requester may decide their own (audited as `self_decided`), or anyone with `agent.approve` |
| CONSEQUENTIAL | Would change business data if someone later acted | A **different** human holding `agent.approve` **and** the action's permission at the proposal's branch |

A proposal can be decided only when its run is `completed`. Approval/rejection records a decision only.

## 11. Organization enablement and kill switch (migration 0017_agent_policy)
* Table `agent_organization_settings` (forced RLS). **No row = disabled.** Only the Owner holds the new `agent.configure`
  permission (`PUT /agents/{key}/enablement`). Enable/disable is audited.
* Enablement is checked when a run is **created** and again when it is **executed**.
* Global kill switch: environment setting `AGENTS_KILL_SWITCH` (default false). When on, no agent can be created or run,
  whatever an organization has chosen; the agent list reports `kill_switch_active` and `unavailable_reason`.
* `agent_proposals_update` policy is deliberately rewritten in 0017 (adds the advisory self-decision rule); the migration
  test therefore compares policy names rather than definitions.
* 92 tables after 0017 (93 after 0018, the language-model usage table: see `PHASE12_LLM_DESIGN.md`).

## 12. Shared agent contract (`services/agents/business/common.py`)
Every business agent returns an `AgentReport`: `status` (complete/partial/failed), `summary`, `freshness`
(data read time and window), `limitations` (explicit, machine-readable codes), plus per-finding `recommendation`,
`confidence`, `evidence[]`, `uncertainty`, `proposed_next_action`, `supporting_data`. Results are bounded
(`MAX_RESULT_BYTES` = 400 000; lists truncated with a limitation). A failing tool becomes a limitation and a *partial*
result rather than a silent gap (`tool_or_limitation`). Agents reach data only through registered read-only tools on their
own allowlist, checked against the requester's permission at the run's branch.

## 13. The agents
| Agent | Tools (permission) | Proposable actions | Notes / limits |
|---|---|---|---|
| Inventory | `inventory.stock_snapshot`, `inventory.movement_summary` (inventory read) | `inventory.reorder_review` — consequential, needs `inventory.purchase.create` | Flags low stock using the existing `min_stock`; never invents a reorder quantity; states `no_supplier_lead_time` because lead times are not recorded |
| Scheduling | `scheduling.appointment_facts`, `scheduling.staff_facts`, `scheduling.leave_facts` | `scheduling.rebalance_review` — consequential (`appointment.assign`); `scheduling.capacity_note` — advisory | Findings: conflict, assignment_issue, unassigned, overload, gap, unverified; reuses the existing availability rules |
| Quality | `quality.complaint_stats`, `quality.review_stats` | `quality.pattern_review` — advisory | Aggregates only, no staff or customer identities; patterns need ≥3 cases, averages ≥5 reviews |
| Customer Experience | `cx.open_complaints`, `cx.low_reviews` | `cx.service_recovery_contact` — consequential (`complaint.manage`) | First names only; drafted messages are labelled `not_sent` / `draft_for_human_review`; nothing is ever sent |

## 14. Orchestrator
Fixed code routing (no model, no free text): goals `branch_briefing`, `stock_and_schedule_readiness`, `customer_recovery`,
`inventory_review`, `schedule_review`, `quality_review`, `customer_followup`. An unsupported goal is rejected.
One level deep (an orchestrator cannot start an orchestrator). Each sub-agent runs as its own child run (`parent_run_id`)
under the same requester, the same permission checks and the same enablement check; a disabled or failing agent is
reported as *skipped/failed* and its part is listed as a limitation. Outcome is `complete` only if every routed agent
completed; if none completes the run fails with `no_agent_completed`. Cross-agent conflicts are reported, not resolved
(`stock_and_staffing_pressure`, `follow_up_vs_workload`). The orchestrator proposes nothing itself and invokes no tool
directly.

## 15. API additions
`PUT /organizations/{org}/agents/{key}/enablement` (owner, `agent.configure`; body `{enabled}`). `GET /agents` now also
returns `enabled_for_organization`, `available`, `unavailable_reason`, `kill_switch_active`, `data_permissions`,
`orchestrates`, `input_schema`. Eleven routes in total, all in `route_registry.json`.

## 16. Frontend
Pages: `/agents` (overview, owner enable/disable, validated run form, recent history), `/agents/runs/:runId` (status,
result with evidence/uncertainty/limitations, orchestrator nesting, proposals, tool calls, retry/cancel/execute) and
`/agents/proposals` (pending proposals, approve/reject with optional note). Input is validated client-side from the JSON
schema, but the **backend stays authoritative**: the UI only hides/disables what the server would refuse and shows the
server's refusal when it happens. Each run click sends a fresh `Idempotency-Key`. Navigation entries appear only with
`agent.read`/`agent.run` (agents) and `agent.approve` (proposals). Strings in `en.agents.ts`; uses existing components.

## 17. Evaluation framework (`services/agents/evaluation.py`)
A catalogue of scenario categories per agent (normal, missing data, invalid input, unauthorized, cross-branch, disabled,
tool failure, partial failure, risk classification, proposal approval; for the orchestrator: routing, disabled handling,
permissions, conflicts, partial failures, unsupported goals, no unauthorized tool use, no automatic consequential action).
`covers()` / `missing_coverage()` let a test fail if a category has no test; `invariant_violations(result)` checks every
result for: no missing evidence, risk not downgraded, drafts not sent, no consequential effect claimed as done.

## 18. Known limitations
No supplier lead-time data; reorder quantities are never suggested. No executor for approved proposals. Runs are
synchronous. Tests use synthetic data only. Agent text is English only (frontend `ml` strings not added; partial locale
allowed). Orchestrator routing is fixed, not learned. A one-person salon's owner cannot approve their own *consequential*
proposal (by design); advisory proposals are exempt.

# Phase 12 — Agent Runtime Foundation: verification review

Date: 2026-11-25. Scope: review of milestone 1 (`PHASE12_DESIGN.md`, migration `0016_agent_runtime`) before any business agent.
Nothing was committed, pushed or deployed; no hosted migration was run; no production data or credentials were touched.
The Inventory Agent was **not** started.

## 1. Verification of the required properties

| # | Property | Result | Evidence (tests in `backend/tests`) |
|---|---|---|---|
| 1 | Registry rejects unknown and disabled agents | ✔ | `test_unregistered_agent_cannot_be_started` (404 `agent_not_found`), `test_disabled_agent_cannot_be_started` (409), `test_agent_disabled_after_creation_does_not_execute`, registry unit tests (unknown tool in allowlist, duplicates, invalid keys/versions, read-only-only tools) |
| 2 | Lifecycle and retry limits | ✔ | transition table test, 8 invalid transitions in code, 3 database-trigger tests (impossible jump, frozen identity, attempt never decreases), `test_retry_limit_is_enforced` (3 executions, then 409) |
| 3 | Idempotency prevents duplicate runs and proposals | ✔ | same key returns the same run (200 + `Idempotent-Replay`), different request with same key is 409, per-person keys, `test_retry_of_a_failed_run_…` (retry leaves one proposal), `test_proposals_are_idempotent_per_run` |
| 4 | Scope from verified server-side identity | ✔ | org from the verified path, branch checked against it, grants from `AuthContext`; extra body fields rejected (422); `X-Organization-Id`/`X-Branch-Id` ignored (`test_run_scope_comes_from_the_path_and_database_not_from_headers`); RLS-level insert tests; cross-org/branch visibility tests |
| 5 | Tool allowlists and permissions checked server-side | ✔ | not-allowlisted, unknown tool, and allowlisted-but-caller-lacks-permission (`test_allowlisted_tool_still_needs_the_callers_permission_at_the_branch`) all denied, recorded and audited |
| 6 | Tool-call records and audit events cannot be altered by agent tools | ✔ | `test_an_agent_tool_cannot_rewrite_the_audit_log_or_its_own_trail` (hostile tools given the session), trail append-only for the app role and by trigger even for the table owner; runs/proposals have no DELETE |
| 7 | Approval is final and does not execute | ✔ | `test_a_decision_is_final`, `test_no_application_code_path_executes_an_approved_proposal` (business-table row counts unchanged), audit event `executed: false`, DB refuses editing a decided proposal or its content |
| 8 | Migration additive and compatible | ✔ | see §4 |
| 9 | Golden changes only intended additions | ✔ | semantic comparison against `HEAD` (below) |

Golden comparison (JSON compared with the committed version, not a text diff): **role bundles** — `owner` and `branch_manager` gain exactly
`agent.read`, `agent.run`, `agent.approve`; nothing removed, no scope flag changed. **Role matrix** — 10 rows added, all agent routes, all
`YY----` (owner and manager only); no existing row changed. **Route registry** — 10 entries added, all agent routes; no existing entry changed
(the single "deleted" line in the text diff is the closing bracket gaining a comma).

## 2. Findings and defects

| ID | Severity | Finding | Status |
|---|---|---|---|
| D-1 | **Defect (concurrency)** | Two simultaneous `execute` requests for the same pending run both read it as `pending` (no lock); the database trigger allows `running → running`, so the agent could run twice (or the second request failed with an unclassified error). Reproduced by `test_two_simultaneous_executions_of_one_run_run_the_agent_once` before the fix. | **Fixed**: `get_run(..., lock=True)` takes `SELECT … FOR UPDATE` in execute, cancel and retry; the second request waits, then is refused with `409 invalid_run_transition`. Test now passes. |
| D-2 | Defect (minor, privacy) | A proposal's free-text `summary` was stored without redaction (only `payload` was). A token pasted into a summary would persist. | **Fixed**: summary goes through the redactor (`test_a_secret_pasted_into_a_proposal_summary_is_redacted`). |
| O-1 | Design observation | A proposal made by a run that later **failed or was cancelled** can still be approved. Approval executes nothing today, but once an executor exists a half-finished run's proposal must not be actionable. | Not changed (policy). Recommended in §3: decidable only while its run is `completed`. |
| O-2 | Design observation | `enabled` is a global flag in code; there is no per-organization switch. | Not changed. Design in §5. |
| O-3 | Observation | The agent-run trigger permits an UPDATE that leaves a *non-final* status unchanged (`running → running`). Harmless now that updates are serialized by the row lock; no change. | Noted |
| E-1 | Environment (pre-existing, not caused by Phase 12) | Running `npm test` from a shell whose working directory is spelled `d:\…` (lower-case drive letter) makes **all 19 Vitest files fail** ("Vitest failed to find the runner", 0 tests). From `D:\…` all 307 pass. | Not a code defect; use the upper-case drive letter (or note it in `LOCAL_SETUP.md`). |

No other defects found. The review did not find any path by which an agent, a request body or a header can widen organization, branch,
role or tool access.

## 3. Separation of duties — recommended policy (NOT yet applied)

**Current behaviour:** the person who started a run can never decide its proposals (service rule, RLS update policy and the CHECK
`decided_by <> requested_by`). Safe, but a one-person salon owner cannot approve anything.

**Recommendation: classify every proposal by risk, declared in code and fail-closed.**

| Tier | Examples | Who may decide |
|---|---|---|
| `advisory` (low risk): approving only *acknowledges* a recommendation and changes nothing by itself (e.g. "consider reordering product X", a report insight) | stock reorder suggestion, anomaly notice | A holder of `agent.approve` at the branch **including the requester** (a one-person owner). Recorded as `self_decided: true` in the audit event and shown as such. |
| `consequential`: anything an executor could later turn into a ledger/financial change | stock adjustment, refund, payroll or advance change, price override | A **different** human holding `agent.approve` **and** the action's own permission at that branch. **Never the requester**, never an agent. |

Rules that make this safe:
1. The tier is a property of the **action definition in code** (`proposable_actions[action] = ActionSpec(required_permission, risk)`), copied onto the
   proposal row at creation. Neither the agent at run time, a request body nor a header can set or lower it. Unknown or missing tier ⇒ `consequential`.
2. A new `risk` column on `agent_proposals` (`CHECK risk IN ('advisory','consequential')`), and the existing self-decision CHECK becomes
   `risk = 'advisory' OR decided_by <> requested_by`; the RLS update policy and `decide_proposal` get the same condition.
3. If no second eligible human exists (one-person salon), a `consequential` proposal simply stays pending. It does **not** weaken the control: the
   owner performs the action through the normal application screens (which have their own permissions, audit and limits) and may then mark the
   proposal "handled elsewhere". Approving a proposal must never be the *only* authorization of a consequential change.
3b. Optional later: a per-organization setting that lets an owner require a second person for advisory items too (default off).
4. Decisions are only allowed while the originating run is `completed` (closes O-1).
5. When an executor is built, it must re-check the approver's permission and the proposal's tier at execution time and be idempotent per proposal.

**Tests that this change will touch (to be updated together with the policy, none changed yet):**
`test_requester_cannot_approve_or_reject_their_own_proposal` (becomes: refused for `consequential`, allowed and flagged for `advisory`),
`test_database_stops_a_self_approval_written_directly` (CHECK name and condition), `test_database_refuses_changing_a_decided_proposal_or_its_content`
(unchanged), `test_proposal_that_names_a_permission_needs_it_from_the_approver`, `test_proposals_are_idempotent_per_run`, the `proposer` /
`flaky` / `undeclared_proposal` helper agents in `agent_helpers.py` (action specs gain a tier), `test_agent_migration` (new column, constraint),
`test_authz_registry` (no route change expected), plus new tests: advisory self-decision allowed and audited as `self_decided`; consequential
self-decision refused at service, RLS and CHECK level; tier cannot be set from a request; a missing tier defaults to consequential; a proposal of a
failed or cancelled run cannot be decided.

## 4. Migration verification (isolated local PostgreSQL only)

* Fresh database upgraded to `head` by the test fixture on every database test run (all 1,395+ tests exercise `0016`).
* `test_agent_migration`: upgrade `0015 → 0016` leaves every earlier table, policy, trigger and role bundle intact, adds exactly 3 tables
  (88 → 91) and exactly the 6 owner/manager permission grants; forced RLS on all three tables; the application role has SELECT/INSERT only on the trail,
  no DELETE/TRUNCATE anywhere, UPDATE on lifecycle/decision columns only; downgrade is clean while empty and **refuses** once a run exists.
* `test_schema_constraints` (models equal the migrated schema), `test_rls_isolation` and `test_verify_sql` (`sql/verify_rls.sql`, now 91 tables) pass.
* Existing counts updated for the intended additions only (tables 88 → 91, owner permissions 103 → 106, Phase 7 migration permission total +3).

## 5. Per-organization enable/disable — missing control and recommended implementation

**Gap:** `AgentDefinition.enabled` is global. In a multi-tenant rollout every organization would get every registered agent as soon as it ships, and an
owner could not switch one off.

**Recommended implementation (migration `0017`, before any multi-tenant rollout):**
* Table `agent_organization_settings(organization_id, agent_key, enabled boolean NOT NULL DEFAULT false, updated_by, created_at, updated_at)`, PK
  `(organization_id, agent_key)`, forced RLS. **Opt-in: no row means disabled** (except the harmless `runtime_probe`, which stays admin/test only).
* New permission `agent.configure`, **owner, organization-wide only** (branch managers cannot enable agents). Select: `agent.read` anywhere in the org.
* Effective availability = `registry.enabled AND organization setting enabled`, evaluated in `create_run` **and again in `execute_run`** (so disabling takes
  effect for pending runs) and shown in `GET /agents` as `enabled_for_organization`; pending runs of a disabled agent may only be cancelled.
* Audit events `agent.enabled` / `agent.disabled` (actor, org, agent, version). A global kill switch (environment flag or registry `enabled=False`) overrides all.
* Optional second stage: per-branch enablement (`branch_id` nullable in the same table).
* Tests: opt-in default, owner-only configure (manager/accountant/staff refused), cross-tenant isolation of settings, disabled agent refused at create and at
  execute, disabling mid-flight, audit events, golden regeneration for the new permission and routes, migration additive/reversible test.

## 6. Verification results (run 2026-11-25)

| Check | Result |
|---|---|
| Frontend `typecheck` (`tsc -b`) | passes |
| Frontend `lint` (`oxlint`) | passes, **2 pre-existing warnings** (`badge.tsx`, `button.tsx` fast-refresh export rule); not from Phase 12 |
| Frontend `test` (Vitest) | **307 passed / 19 files** when run from `D:\…`; fails to start (0 tests) from a lower-case `d:\…` shell (E-1) |
| Frontend production `build` | passes (one pre-existing large-chunk size warning, 1.39 MB main bundle) |
| Backend `ruff check`, strict `mypy` | clean |
| Backend agent + authorization + schema + RLS + migration tests (176 + new) | all pass after the two fixes |
| Full backend suite | 1,395 passed before the two fixes; **1,397 passed, 0 failed** after the fixes (two new tests: the race and the summary redaction) |

## 7. Readiness to begin the Inventory Agent

**Ready to begin design and implementation, with conditions.** The foundation is sound and both defects found are fixed. Before the Inventory Agent
*executes anything real*:
1. Approve the §3 policy (risk tiers) and apply it, so inventory reorder **recommendations** can be advisory while stock **adjustments** stay consequential.
2. Implement §5 (per-organization opt-in) before any organization other than the pilot can see the agent.
3. The Inventory Agent must be read-only plus proposals: it may use only read tools (inventory read, reports) and must not use the Phase 11 detector.
4. No executor for approved proposals until separately designed and reviewed.

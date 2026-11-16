# Proposed System Architecture

Legend: **[CONFIRMED]** client-stated · **[PROPOSED]** recommendation · **[ASSUMPTION]** · **[OPEN]**.
Everything below is a **design proposal**. No tables, migrations or code exist. Entity names are *conceptual* to explain the isolation design.

---

## 1. Context

```
 Customer PWA   Staff PWA   Manager/Accountant Web   Owner Web
        \            |             |                    /
         +-----------+------ HTTPS (JWT) --------------+
                              |
                     FastAPI (modular monolith)  <-- single audited access path
                     | auth/identity  | domain modules | AI orchestration API
                     |
        +------------+-----------------------------+------------------+
        |                                          |                  |
  Supabase PostgreSQL (RLS)                  Supabase Storage    Job queue/workers
  Supabase Auth (identity only)              (private buckets)   - reminders, reports
                                                                  - CV inference (YOLO)
                                                                  - LangGraph agents -> Gemini API
```
**[PROPOSED]** All client traffic goes through FastAPI. Supabase Auth issues identities/JWTs; **authorisation data lives in our tables**.

## 2. Multi-tenant model

### 2.1 Hierarchy
```
Organization (tenant: a salon business / owner)
 └─ Branch (Adoor, Attingal, Varkala/…)
     └─ branch-scoped data (bookings, stock, staff assignments, invoices, expenses…)
Organization-scoped data: customers, service catalogue (+ branch overrides), product master, staff identities, memberships/roles
```
- **Tenant = Organization.** Even if there is only one owner now (Q-GEN-4), modelling `organization_id` from day one is cheap and prevents a painful retrofit. **[PROPOSED]**
- **Branch = authorisation and operational boundary** inside a tenant.
- Every business row carries `organization_id`; branch-scoped rows also carry `branch_id`. Foreign keys include the tenant (composite keys or checks) so a row cannot reference a different tenant's parent.

### 2.2 Scope of each data class
| Data | Scope | Notes |
|---|---|---|
| Organisation settings, branches | Org | Owner only edits |
| Users/memberships | Org + branch grants | Membership = (user, org, role, branch set or "all") |
| Customers | Org (shared profile) **[ASSUMPTION Q-CUS-1]** with `home_branch`; visits are branch-scoped | Staff sees only customers with visits in their branch **[OPEN]** |
| Service catalogue, prices | Org default + per-branch override | Q-BR-3 |
| Product master | Org | Stock is per branch |
| Bookings, invoices, payments, expenses | Branch | |
| Stock movements / balances | Branch | |
| Staff, attendance, leave, payroll | Org identity; branch-scoped records | Cross-branch staff possible |
| Complaints, reviews | Branch | |
| AI recommendations | Branch (Orchestrator may also produce org-level) | |
| Audit log | Org + branch | Append-only |

### 2.3 Roles → access
Owner: org-wide. Manager/Accountant/Staff: via membership rows listing permitted branches. Customer: own rows only (matched by `customer.auth_user_id`). See `USER_ROLES_AND_PERMISSIONS.md`.

## 3. Authentication and authorisation

1. **Authentication:** Supabase Auth (email/phone-OTP; staff may use email+password+optional MFA; owner/accountant **MFA required** **[PROPOSED]**). Short-lived access tokens, refresh tokens.
2. **Identity linking:** `auth.users.id` ↔ our `app_user` (staff/owner/manager/accountant) or `customer` record. A person who is both has both links.
3. **Authorisation (RBAC + branch scope):** permission checks resolve from the memberships table: `(org, role, branch_scope)` → permission set. Roles are **bundles of fine-grained permissions** (e.g. `inventory.adjust`, `payroll.approve`) so rules can change without code churn.
4. **Per-request context:** API middleware validates the JWT, loads memberships, sets *active branch context* (header or path) and verifies that the user holds the branch; "All branches" mode only for roles that permit it.
5. **Approvals/thresholds:** a generic *approval request* mechanism (stock write-off, refund, payroll finalisation, AI recommendations) with approver role and amount thresholds (Q-ROLE-3).
6. **Sensitive operations** require recent authentication/MFA (payroll finalisation, role changes, data export).

## 4. Database-level isolation (RLS)

**[PROPOSED] defence in depth: app-level checks + Postgres RLS.**

- **DB roles:** `migrator` (DDL), `app_user` (normal API runtime; **no BYPASSRLS**), `service_worker` (limited, audited, for jobs). The FastAPI service **never** uses Supabase's `service_role` key for normal requests.
- **Per-request identity:** at transaction start the API runs `SET LOCAL ROLE app_user` and sets transaction-local settings, e.g. `app.user_id`, `app.org_id`, `app.branch_ids` (array) / `app.is_org_admin` — or passes verified JWT claims — using `SET LOCAL`/`set_config(..., true)` so values cannot leak across pooled connections.
- **Policy pattern:** every tenant table has `ENABLE` + `FORCE ROW LEVEL SECURITY`; policies reference stable SQL helper functions, e.g. `is_org_member(org_id)`, `can_access_branch(org_id, branch_id)`, `has_permission('inventory.adjust', branch_id)`. Separate `SELECT` / `INSERT` / `UPDATE` / `DELETE` policies with `WITH CHECK` so users cannot write rows into another branch.
- **Customer policies:** a customer can read/write only rows where `customer_id` = their own customer id.
- **Defaults:** deny-by-default; no table without policies; CI test iterates over all tenant tables and fails if RLS is disabled or `org_id` is missing.
- **Ledger immutability:** stock movements, payments, payroll postings, audit log — `INSERT` only for runtime roles; no `UPDATE/DELETE` (corrections are new reversing rows). Triggers enforce.
- **Isolation tests (mandatory):** automated tests with two orgs × two branches × each role that attempt reads/writes across boundaries and expect zero rows/denials; run in CI on every migration.
- **Views:** security-invoker views (Postgres 15+) so RLS applies through views; reporting aggregates built on these.

## 5. Core domain design principles

### 5.1 Inventory as an append-only ledger
- `stock_movement` rows (type: receipt, consumption, adjustment, transfer-in/out, wastage, stock-take correction) with quantity in the product's base unit (ml/g/piece/kit), branch, product, optional batch/expiry, cause reference (booking line / stock-take / purchase), actor, timestamp.
- **Balance = sum of movements** (maintained via trigger or materialised view with a reconciliation check). The example 600 ml − 150 ml = 450 ml is a −150 ml consumption movement against a 600 ml receipt.
- **Opened-container model (decision pending Q-INV-1):** option A — aggregate quantity per product per branch; option B — track containers (unit instances) with remaining quantity. Recommendation: **start with A plus optional "opened bottle" tracking for expensive items**, since the Excel records are aggregate, but design the schema so B can be introduced without rewrites.
- **Mapping engine:** at the defined trigger (Q-MAP-5) a completed service line yields *expected consumption* from the mapping; staff may *confirm or override with actual*; difference recorded as **variance** feeding the Inventory Agent. Mapping is versioned and branch-overridable.
- **Unit safety:** each product has a base unit and allowed conversions; the system refuses unit-mismatched entries.
- **Negative stock:** configurable; recommended to allow but **flag** (the current sheets already hold negatives, so hard-blocking would stop operations).

### 5.2 Retail CV reconciliation
`capture` → `detection` (model version, confidence) → `reconciliation` (expected from ledger vs. detected per SKU) → **discrepancy** record → human verify (accept count / recount / ignore) → *only then* an adjustment movement is created (with approval rules). Model output never writes stock directly.

### 5.3 Billing & payroll
- Invoices immutable after issue; credit/debit notes for changes; sequential numbering per branch/financial year (legal requirement to confirm).
- Payroll: monthly **payroll run** → payslip lines derived from attendance, salary components, incentives, advances/deductions ledger; approval and **lock**; reversals instead of edits. Each advance/deduction is a ledger entry with reason, approver, linked payroll line.

### 5.4 Scheduling
Availability computed from staff skills, rosters, leave, existing bookings, durations and resources; booking state machine (requested → confirmed → checked-in → in-service → completed/cancelled/no-show); double-booking prevented by database constraints (e.g. exclusion constraints on staff + time range), not only code.

### 5.5 Audit and traceability
Generic audit log (who, what, before/after, when, IP/device, branch) for finance, stock, roles, approvals; append-only; accessible to owner.

### 5.6 Time and money
UTC storage, branch timezone for display/day boundaries (the stock sheets show unlabeled month rollovers — avoid ambiguity); currency INR; tax computed per line with stored rate snapshots.

## 6. AI architecture

```
Triggers (schedule/events) -> Orchestrator (LangGraph)
   |-> Inventory Agent  --tools--> read_stock, read_mapping, read_sales, draft_reorder
   |-> Scheduling Agent --tools--> read_bookings, read_staff_avail, propose_slot_changes
   |-> Quality Agent    --tools--> read_service_outcomes, read_variance, read_complaints
   |-> CX Agent         --tools--> read_reviews, read_complaints, retrieve_policy, draft_reply
   '-> Orchestrator merges, dedupes, resolves conflicts, ranks -> Recommendation(s)
Recommendation -> approval inbox (role-based) -> human approves/rejects -> action executed via normal backend service (with audit)
```
- **Agents are read-mostly:** they create *recommendations/drafts*; execution goes through the same permissioned, audited service layer as a human action.
- **Per-branch scoping:** an agent run is bound to an org/branch context; DB role and RLS apply.
- **Logging:** every run stored (inputs summary, tool calls, outputs, model, tokens, latency, approver decision).
- **Evaluation:** fixed scenario set (the capstone PDF suggests ≥5 cross-agent scenarios) to regression-test.
- **Grounding:** numbers from SQL/rules; LLM for language and classification; RAG over the salon's own policy documents for the CX Agent.
- **Conflict examples for the Orchestrator:** Scheduling wants to move a colour service earlier, Inventory reports insufficient colour stock; Quality flags a redo while Scheduling is over-booked.

## 7. Computer-vision pipeline
Image capture (PWA camera upload) → Storage (private) → job queue → worker (OpenCV preprocessing + detector + SKU classifier) → detections stored → reconciliation → verification UI. Separate worker container; GPU optional; model registry/versioning; per-SKU metrics; feedback loop from human-verified labels. No face detection/recognition; frames with people are discarded or masked.

## 8. Non-functional design

| Concern | Approach |
|---|---|
| Security | OWASP ASVS L2 target; MFA for privileged roles; secrets in env/manager; rate limiting; input validation (Pydantic); signed URLs; dependency scanning |
| Privacy | Consent records; data minimisation; retention policy; export/delete workflow; PII redaction before LLM; sensitive notes (skin/allergy) access-restricted; DPDP alignment (legal review) |
| Reliability | Idempotent writes; retries; backups + PITR + restore drills; health checks |
| Performance | Indexes on (org, branch, time); pagination; read models for reports; cache availability queries |
| Scalability | Stateless API; horizontal scale; workers scale independently; partition large ledgers by time later if needed |
| Observability | Structured logs with request/org/branch ids; metrics; error tracking; agent-run tracing |
| Maintainability | Modular monolith; ADRs; typed API contracts; migrations in CI; test pyramid |
| Offline tolerance | PWA retry queue for usage entry/attendance (stretch) |
| Environments | local (Docker) → staging → production; separate Supabase projects; seed/test data never in prod |

## 9. Architecture decision log (initial)

| ID | Decision | Status |
|---|---|---|
| ADR-001 | Tenant = Organization; Branch = authorisation boundary | **[PROPOSED]** |
| ADR-002 | All client access via FastAPI; no direct client→DB | **[PROPOSED]** |
| ADR-003 | RLS enforced with per-request restricted role (no service-role in request path) | **[PROPOSED]** |
| ADR-004 | Authorisation data in own tables, not JWT metadata | **[PROPOSED]** |
| ADR-005 | Inventory/payments/payroll/audit are append-only ledgers | **[PROPOSED]** |
| ADR-006 | AI agents recommend; humans approve consequential actions | **[PROPOSED]**; echoed by capstone guidance |
| ADR-007 | CV never writes stock directly; human verification first | **[CONFIRMED]** |
| ADR-008 | Alembic owns the schema | **[PROPOSED]** |
| ADR-009 | CV detector licence decision deferred to CV phase | **[OPEN]** |

## 10. Open architectural dependencies on the owner
Q-GEN-4 (multi-org), Q-CUS-1 (shared customer profile), Q-INV-1 (container tracking), Q-MAP-5 (decrement trigger), Q-BR-3 (branch pricing), Q-ROLE-3 (approval thresholds), Q-HOST-1 (region), Q-CV-3 (licence), Q-LEG-1 (DPDP).

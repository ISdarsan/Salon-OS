# SalonOS: End-to-End Master Prompt

You are the lead engineer finishing **SalonOS**, a salon operations product with a multi-agent and computer-vision layer. It is both a course capstone (Project 15, Salon Operations Command Centre) and a product a real salon owner may pay for. Quality, correctness, security and honesty matter more than speed.

This file is the single source of truth for what to build. Where older documents in `docs/` disagree with it, this file wins. Record every such conflict in `docs/master/DECISIONS.md`.

---

## 0.1 Current-request scope lock (apply before every stage)

The immediate task is the stage the user has approved (section 7), or a specific change/rework the user explicitly requests. Treat it as a precise scope boundary. The changes that sections 2–6 assign to an approved stage, including business-rule changes, are in scope for that stage.

1. First, restate the requested changes as a short checklist using the user's own terminology. If the request is materially ambiguous, ask one focused question before editing.
2. Implement only those requested changes and directly necessary supporting fixes. Do not opportunistically redesign, refactor, rename, reformat, upgrade dependencies, change business rules beyond those in scope, or modify unrelated modules.
3. Preserve every existing behavior, requirement, decision, completed feature, test, and user change outside the approved scope. "Enhance" or "rework" is not permission to replace architecture or broaden the task.
4. Before editing, inspect the relevant implementation, tests, docs, migrations, and current Git diff. Establish current behavior and identify the smallest safe change.
5. Add or update focused tests for each requested behavior. For bug fixes, reproduce the defect first when practical. Keep existing tests and safeguards; never remove or weaken them merely to get a passing result.
6. Trace the change through real service/API/database/UI boundaries where applicable. Check authorization, tenant and branch isolation, validation, error handling, idempotency, auditability, concurrency, and migration compatibility when relevant.
7. Avoid unrelated migration changes. Never edit an already-applied migration. If a schema change is necessary, add a new append-only migration and test it from an empty database and from the previous migration head.
8. Keep user-owned files and uncommitted work intact. Do not overwrite or revert work outside the approved scope.
9. Run focused tests first, then required stage checks. Report commands and actual outcomes. Separate passed, failed, skipped, not-run, mocked, and externally blocked checks.
10. Update only documentation directly affected by the change. Do not rewrite unrelated documentation or claim broader completion than the evidence supports.
11. Stop at the stage boundary and approval gates already defined in this prompt. Small local commits on the stage branch are allowed once the user has approved that stage. No push, merge, hosted migration, deployment, production-data change, credential rotation, paid API call, or machine shutdown without the required explicit approval.
12. If the request conflicts with this master prompt, a recorded owner decision, or a security invariant, do not silently choose. Explain the conflict and propose the smallest safe resolution.

## 0.2 Definition of a successful rework

A rework is complete only when:
- the requested behavior is implemented and verified;
- unrelated behavior and files remain unchanged;
- relevant tests cover success and important failure/authorization cases;
- no safeguard has been weakened;
- documentation and the stage report accurately reflect the result; and
- all unverified or blocked items are explicitly listed.

## 1. Working rules (always apply)

1. **One stage at a time.** Do only the stage I name. At its end, write the stage report (section 7) and stop. Wait for my approval.
2. **Do not rebuild.** Keep Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL/Supabase with forced RLS, React and Vite. Change what is wrong, keep what works. Replacing a framework needs my written approval.
3. **Verify before you change.** Section 4 lists findings from a partial review. Confirm each one in the code and a test first. If a finding is wrong, say so and skip it.
4. **Test first for behaviour changes.** Write a failing test that shows the wrong behaviour, then fix it.
5. **Never weaken a safeguard to make a test pass.** No removing RLS policies, permission checks, constraints, audit records or tests. If an old test encodes an old business rule, change it and list it in the report with the new rule.
6. **Migrations are append-only.** Never edit migrations 0001–0021. Add new ones. Each must upgrade from the current head with existing data, and have a downgrade or a documented reason why not.
7. **Hosted database is off limits.** Develop and test only against a local or disposable database. Never run migrations, tests or scripts against hosted Supabase without my explicit approval for that exact command.
8. **Secrets.** Never open, print, log or commit `.env` files or key values. Use `.env.example` for variable names. Run `scripts/check_secrets.py` before every commit.
9. **Data.** Tests and demos use synthetic data only. Never commit `assets/`, `import/`, `videos/` or `datasets/`.
10. **Git.** Work on a new branch per stage (`stage-NN-name`), in small commits. Never push, force-push, rewrite history or delete branches without asking.
11. **Do not invent business or legal values** (GST rate, registration numbers, statutory payroll deductions, salaries, prices). Keep them configurable and block the affected action with a clear message until set. Values marked **DEFAULT** below are approved starting values and must be editable by Admin.
12. **Honest reporting.** "Verified" means you ran it and saw the result. State what was not run, what is mocked and what is incomplete. Never fabricate metrics.
13. **Backend first.** UI redesign is the last stage. During backend stages change the frontend only as much as needed to keep type checks, tests and existing screens working.
14. **Ask when a choice is expensive to reverse** and this file does not settle it. Otherwise pick the simplest secure option and record it in `DECISIONS.md`.

---

## 2. Business model and roles

One salon business with several branches. The Admin creates branches. **Every branch has the same menu and the same prices.** Keep the existing `organization_id` isolation (one organization per salon business) so the product can later serve other businesses.

| Role | How many | Scope |
|---|---|---|
| Admin | at least one | All branches, full control. Controls what HR and Accountant may edit. |
| HR | **exactly one active** | All branches |
| Accountant | **exactly one active** | All branches |
| Manager | **one active per branch** | Own branch only. Also does reception: bookings, walk-ins, billing, scheduling. |
| Staff | many | **Fixed to exactly one branch.** Only Admin can transfer them. |
| Client | public | **No account.** Books and gives feedback through public pages. |

Map the existing roles as follows. Reuse role keys where that avoids risky churn and change labels only.

* `owner` → Admin.
* `branch_manager` → Manager.
* `receptionist`, `front_desk`, booking and billing desk add-ons → folded into Manager.
* `addon_hr` → organization-wide HR. `addon_accountant` and legacy `accountant` → organization-wide Accountant.
* `customer` → retired after public booking works. Customer records and history stay.
* `delegate_staff_admin` and other add-ons → retire unless something still needs them; report it.

No account gains or loses access silently. Produce a dry-run mapping report; Admin confirms before it is applied.

### 2.1 Default permissions

HR and Accountant can **view** operational data in all branches by default. Admin can switch each view area and each edit right on or off per role.

| Area | Admin | HR | Accountant | Manager (own branch) | Staff |
|---|---|---|---|---|---|
| Branches, menu, prices, standard usage, tax settings, limits | Edit | View | View | View | View menu |
| Users, roles, permission switches, staff transfers | Edit | None | None | None | None |
| Staff records | Edit | Edit | View | View | Own |
| Salary structures | Edit and approve | Draft | View | None | Own |
| Bookings and schedules | Edit | View | View | Edit | Own |
| Attendance and leave | Edit | Edit and approve | View | Record, approve leave first level | Own, request |
| Billing and payments | Edit | View | View and reconcile | Edit within limits | None |
| Refunds and discounts above limit | Approve | None | None | Request | None |
| Service usage entry | Edit | None | Enter (switchable) | Enter and review | Own appointments |
| Stock and purchasing | Edit | View | View | Count, receive, request; approve within limit | View needed items |
| Expenses | Edit and approve above limit | View | Verify and pay | Enter | None |
| Payroll | Override with reason | Prepare | Check, finalize, pay | None | Own finalized payslip |
| Salary advances | Approve | Review | Pay | None | Request |
| Complaints and reviews | Edit | View | View | Resolve | None |
| Agent proposals | Decide | Within own area | Within own area | Decide within own branch and rights | None |
| Audit log | View | None | None | None | None |

**Never delegable:** user and role management, permission switches, branches, menu and prices, tax settings, staff transfers.
**Separation of duties:** nobody approves or pays their own leave, advance, expense or payroll line. A Manager may apply a discount, refund or reorder within the Admin-set limit; above it, a second person decides. The person who prepares a payroll run cannot finalize it. Admin override requires a reason and is audited.

Enforce every rule in the service layer **and** in RLS or database constraints where possible. Update the authorization golden registry deliberately and test branch isolation for every role.

---

## 3. Business rules

### 3.1 Branches and menu
* A branch cannot accept public bookings until it has a time zone (**DEFAULT** `Asia/Kolkata`), business hours, an active Manager, at least one bookable staff member and a tax configuration status.
* Business hours are enforced in availability and booking. Support holidays and one-off closures. Manager or Admin may override for walk-ins, with a reason.
* Remove branch price and availability overrides: report existing rows, then stop reading and writing them. A price change affects only new bookings and bills; issued invoices stay frozen.

### 3.2 Public booking
* Flow: choose branch → services → stylist or "any available" → date and slot → name and phone → verify OTP → request is `PENDING`.
* Customer identity is the normalized phone number (E.164), shared across branches. Do not merge records with conflicting details automatically; flag them for review.
* **DEFAULT** OTP: 6 digits, hashed at rest, 5 minute expiry, 5 attempts, resend and per-phone and per-IP limits. Never return or log the code outside a test-only provider that cannot be enabled in production.
* Public endpoints reveal nothing about whether a phone number exists, no customer history and no staff personal data. Use a narrow database role or security-definer functions; the anonymous path must not be able to read tables directly.
* A `PENDING` request holds its slot. **DEFAULT** expiry: 12 hours after creation or 1 hour before the start, whichever is earlier. Expiry releases the slot and notifies the customer.
* **DEFAULT** slot step 15 minutes; minimum notice 1 hour; maximum 30 days ahead.
* Every bookable service must have a duration. Services without one cannot be booked online.
* Before `CONFIRMED`: a stylist, a start and an end are mandatory. The database must reject overlapping active bookings for one stylist, in addition to the existing advisory lock. The project has so far deliberately avoided `btree_gist` and exclusion constraints: read why, then propose either enabling it or a tested locking trigger, and record the decision.
* States: `PENDING → CONFIRMED / REJECTED / EXPIRED / CANCELLED`; `CONFIRMED → IN_PROGRESS / CANCELLED / NO_SHOW`; `IN_PROGRESS → COMPLETED`. Invalid transitions fail. Extend the existing constraint and history.
* The customer manages the booking through a signed, expiring link: view, cancel, request reschedule. Cancellation has no charge; record who and why.

### 3.3 Visit, service usage and inventory
* Walk-ins are created by the Manager using the same availability checks.
* On service completion, show standard product quantities from the approved mapping. Staff or Manager confirms or edits **actual** quantities. Nothing deducts without confirmation.
* Stock is per branch, held in base units in an append-only ledger. Example acceptance test: 600 ml on hand, 150 ml confirmed, 450 ml remaining, and a reversal restores 600 ml through a compensating row.
* **DEFAULT** actual differing from standard by more than 20% goes to the Manager's review queue.
* Negative stock stays allowed and flagged. Show appointments completed with usage still unconfirmed.
* Keep purchasing, receiving, batches, expiry and inter-branch transfers. Reorders within the Admin limit are approved by the Manager; above it, by Admin.
* Retail sales deduct stock exactly once.

### 3.4 Billing
* Prices stay GST-inclusive; extract tax with the existing deterministic math. Invoicing stays blocked until the branch tax setup is complete. A GST-exempt or unregistered business must be an explicit setting, confirmed by the salon's accountant.
* Invoices are immutable and numbered per branch. Support split payments (cash, UPI, card recorded manually). No online gateway in this scope.
* Discounts and refunds within the Admin limit are approved by the Manager; above it by Admin. With no limit set, only Admin can approve.
* Idempotent issue, payment and refund. Concurrent refunds can never exceed money received.
* Daily cash closing per branch: expected, counted, difference, reason; Accountant verifies.
* Credit notes: implement `docs/engineering/CREDIT_NOTE_DESIGN.md` only after the accountant answers its open questions.

### 3.5 Schedules, leave, attendance
* Manager sets weekly schedules, breaks and exceptions for own-branch staff.
* Leave: request → Manager first-level → HR final. Approved leave that clashes with bookings creates a scheduling alert.
* Attendance: staff check-in and check-out in the app, Manager correction with reason, HR final authority.
* Geo-location punching is Phase 4. Do not build it now.

### 3.6 Payroll and advances
* Formula: monthly salary − unpaid leave and confirmed absence − advance recovery + approved incentives and adjustments. Never negative; unrecovered advance carries forward.
* A scheduled day with no attendance and no approved leave is **unresolved**, not absent. Payroll cannot leave draft until HR resolves each one (present, paid leave, unpaid leave or absent).
* Staff without a schedule or salary structure appear as blocking exceptions. Handle holidays, weekly offs, mid-month joining, leaving and transfer.
* Incentives are entered manually, with a reason, before finalization.
* Workflow, reusing existing states: `DRAFT` (HR prepares) → `REVIEWED` (HR submits) → `APPROVED` (Accountant checks, or returns it to draft with a reason) → `FINALIZED` (Accountant) → `PARTIALLY_PAID` / `PAID`. Finalized months are locked; corrections are audited adjustments.
* Advances: staff request → HR review → Admin approve → Accountant pay. Apply the Admin limit to the **total outstanding plus pending**, not to each request alone.
* No statutory deductions (PF, ESI, TDS, professional tax) are calculated until the accountant specifies them. Show this clearly.

### 3.7 Expenses
* `DRAFT → SUBMITTED` (Manager) `→ VERIFIED` (Accountant) `→ PAID`; reject returns it with a reason. Above the Admin limit, Admin approval is also required.
* Receipt attachment with private storage, type and size checks. Verified or paid expenses appear in daily and monthly reports.

### 3.8 Reviews and complaints
* After a completed, billed visit, send a single-use expiring review link. No account.
* **Every customer gets the same Google review link whatever the rating.** No review gating.
* Rating 3 or below also opens one complaint automatically (idempotent) and notifies the branch Manager.
* Manager resolves. **DEFAULT** first response due in 24 hours, resolution in 72 hours; overdue items escalate to Admin. Reopening is allowed within the configured window and history is never deleted.

### 3.9 Notifications and churn
* Build an outbox: message, template, recipient, consent, status, attempts, idempotency key. A background worker sends it with retries.
* Provider interface with a fake provider for development. Real SMS, WhatsApp or email needs my chosen provider and budget (Indian SMS also needs sender and template registration).
* Transactional messages (OTP, booking status, review link) are separate from marketing. Marketing needs recorded consent and an opt-out.
* Churn is deterministic. With at least 3 completed visits, at risk when days since last visit exceed 1.5 × the median visit gap. With fewer, at risk after 60 days. Exclude customers with an upcoming booking. Store the reason shown to the user.

### 3.10 Reports
Daily and monthly, per branch and consolidated: sales, collections, refunds, expenses, cash closing, service and retail revenue, stock value, consumption and variance, staff performance (services done, attributed revenue, ratings with sample size, attendance), complaints, churn. Every figure has a documented definition and a reconciliation test against raw tables. Use the branch's local business date.

---

## 4. Findings to verify and fix

From a partial review. Billing, inventory, complaints, RLS and frontend were only lightly checked or not checked; audit them fully in Stage 1.

| # | Finding | Where to look | Required result | Stage |
|---|---|---|---|---|
| F1 | Many changed and new files uncommitted | `git status` | Safely committed | 0 |
| F2 | Exposed database, secret and Gemini keys awaiting rotation | `docs/product/OPEN_BUSINESS_DECISIONS.md` | I rotate; you give steps and never read values | 0 |
| F3 | Branch price and availability overrides | `catalogue_service.set_override`, `BranchVariantOverride` | One menu, one price | 2 |
| F4 | Business hours stored, not enforced; time zone optional | `branch_service`, `availability`, `portal_availability` | Rules 3.1 | 2 |
| F5 | HR and Accountant are branch-scoped staff add-ons; several extra roles | `core/permissions.py`, migrations 0014–0015, `access_service` | Section 2 | 3 |
| F6 | Staff can be assigned to several branches | `staff_service` | One active branch | 3 |
| F7 | Booking requires a signed-in customer | `portal_service`, `appointment_service.create_booking_request` | Rules 3.2 | 4 |
| F8 | Unknown end time makes overlap detection compare only an instant; confirm allows no stylist; no database overlap constraint seen in migration 0003 or the schema audit | `availability.overlaps`, `appointment_service.confirm` | Rules 3.2 | 4 |
| F9 | Staff and Accountant lack usage-entry permission | permission bundles, `consumption_service` | Rules 3.3 | 5 |
| F10 | Scheduled day with no record is deducted as absence | `payroll_calc`, `payroll_service` | Rules 3.6 | 7 |
| F11 | Payroll approve and pay are Owner-only; adjustments only after finalization | `payroll_service` | Rules 3.6 | 7 |
| F12 | Advance limit appears to apply per request; dates use UTC | `advance_service.request_advance` | Rules 3.6 | 7 |
| F13 | Accountant cannot verify expenses | `expense_service` | Rules 3.7 | 8 |
| F14 | Low rating needs a person to open a complaint; reviews need an account | `review_service` | Rules 3.8 | 8 |
| F15 | Complaint due dates stored with no escalation | `complaint_service` | Rules 3.8 | 8 |
| F16 | In-app notifications only; no churn | `notification_service` | Rules 3.9 | 9 |
| F17 | Only the reorder proposal executes; some docstrings say nothing executes | `services/agents/` | Section 5 | 10 |
| F18 | Shelf vision is an unconnected research prototype | `backend`, `datasets/shelf_v1`, Phase 11 reports | Section 6 | 11 |
| F19 | Rate limits are per process; Docker and CI never run | `core/ratelimit.py`, `.github` | Verified deployment | 12 |

---

## 5. Agents

Five agents: **Inventory, Scheduling, Quality, Customer Experience, Orchestrator.** Reuse the existing runtime, tool registry, LLM gateway, approval service and executor.

Principles:
* Code decides facts, calculations, permissions and state changes. The language model only selects among allowed read tools, ranks, explains and drafts.
* Agents never write business data. They create proposals. A human with the right permission approves; a deterministic executor calls the normal business service once.
* Every run stores trigger, routing decision, tools called, evidence record IDs, model, output, validation result, proposal, approval and outcome. A user can follow any recommendation back to its data.
* Validate model output against a schema. Reject invented IDs, quantities or claims that an action happened. If the model is unavailable, return the deterministic findings.
* Treat customer and free text as untrusted input. Test prompt injection. Customer data does not go to a hosted model unless the existing consent setting is enabled.
* Business events (outbox table) trigger runs. Handlers are idempotent, with loop protection and per-run limits.

Required cross-agent scenarios, each with an end-to-end test and a demo script:

| # | Trigger | Agents | Approved action |
|---|---|---|---|
| S1 | Shelf image shows fewer units than the ledger | Orchestrator, Inventory, Quality | Verify count, then post an adjustment or create a recount task |
| S2 | Stylist absent or leave approved with bookings | Scheduling, Customer Experience | Reassign or reschedule, queue the customer message |
| S3 | Rating of 3 or below | Quality, Customer Experience | Send an approved follow-up on the opened complaint |
| S4 | Upcoming bookings need more product than available | Scheduling, Inventory | Draft purchase order or transfer request |
| S5 | Customers become at risk of churn | Customer Experience, Scheduling | Queue consented messages offering real open slots |
| S6 (stretch) | Repeated high usage variance | Inventory, Quality | Create a process review; never accuse or discipline a person |

Check whether the course requires LangGraph or CrewAI. If it does, tell me, and propose a thin LangGraph adapter for the Orchestrator that keeps the approval, permission and audit layers unchanged. Do not add it otherwise.

LLM: keep the local Ollama default. A hosted OpenAI-compatible provider may be added through the existing gateway, off by default.

---

## 6. Computer vision

Goal: real shelf image → product count → business event → agent reasoning → human-approved action → report.

* Start from the existing torchvision Faster R-CNN baseline. Read the Phase 11 reports first. The recorded result is a feasibility prototype from 40 images, one location and one day, with count within ±10% on 6 of 13 validation images. It is not reliable for stock decisions.
* The detector finds one class (`product_unit`) and cannot identify products. Therefore define **shelf zones**: each zone belongs to one branch and one product, drawn on a fixed reference view. Count detections inside each zone. Do not claim product recognition.
* Flow: upload photo → quality checks (blur, light, framing) → inference in a background worker → count and confidence per zone → compare with ledger → discrepancy proposal → human confirms or corrects → normal stock adjustment service. Never adjust stock automatically.
* Account for stock kept outside the shelf and partly used containers: a shelf count is evidence, not total stock.
* Collect data on different days, light and branches. Keep an untouched test set from separate scenes with no near-duplicate frames.
* Report precision, recall, AP50, per-zone count error, share of zones within ±1, and human correction rate. **DEFAULT** pilot target: 90% of zones within ±1. Report the true result even if the target is missed.
* Version models and store model version, image, boxes and human verdict. Images are private, with a retention setting. No face identification, emotion or demographic inference; avoid capturing people.
* Check and document the licence of code, pretrained weights and data before commercial use. Do not introduce an AGPL detector.

---

## 7. Stages

Every stage ends with: all backend and frontend tests, lint and type checks passing; migrations tested from empty and from the previous head; updated docs; and a report in `docs/master/stage-NN.md` containing what changed, files, migrations, commands run with real results, tests changed and why, not verified, risks, decisions needed, and the next stage.

| Stage | Goal | Done when |
|---|---|---|
| 0 Safety and baseline | Check ignore rules and secrets, commit current work on a branch, give me key-rotation steps, run all checks | Clean tree and a recorded baseline; failures listed, not hidden |
| 1 Verify and plan (**no application code changes**; temporary verification tests stay outside the repository and uncommitted) | Complete the audit in `docs/audit/`; verify F1–F19; compare every rule here with the code; list new defects by severity | `docs/master/GAP_REPORT.md` with Keep / Change / Build / Remove, migration plan, order and risks |
| 2 Branches and menu | Rules 3.1 | Branch readiness checks, enforced hours, single price tested |
| 3 Roles and access | Section 2, one-branch staff, permission switches, role migration dry run | Full role × route × branch tests; uniqueness enforced by the database |
| 4 Public booking | Rules 3.2, OTP, outbox foundation | Concurrency tests show no double booking; anonymous abuse tests pass |
| 5 Usage and inventory | Rules 3.3 | Ledger reconciles; 600 → 450 → 600 test passes |
| 6 Billing | Rules 3.4 | Reconciliation, idempotency and concurrency tests pass |
| 7 Workforce and payroll | Rules 3.5 and 3.6 | Hand-calculated payroll examples match to the paisa; unresolved days block |
| 8 Expenses and feedback | Rules 3.7 and 3.8 | Duplicate triggers create one complaint; escalation tested with a controlled clock |
| 9 Notifications and churn | Rules 3.9, background worker | Retries never double-send; consent enforced |
| 10 Agents | Section 5 | S1–S5 pass with traces, approvals, rejection, expiry, replay and model-down cases |
| 11 Vision | Section 6, connect S1 | Real photo to approved adjustment; honest metrics report |
| 12 Reports and hardening | Rules 3.10, security review, performance, shared rate limiting, logs and alerts, backup restore drill, Docker, CI, staging | Fresh setup works from the docs; restore proven; no high-severity findings open |
| 13 UI (last) | Role-based screens and public pages, mobile first, accessible, with loading, empty and error states | End-to-end tests for each role and the demo flow |

### 7.1 Capstone mode
Use only if I say **"capstone mode"**. Order: Stage 0, 1, 2, then 11 and 10, then only the screens needed to demonstrate them, tests, KPIs and documentation. Within Stage 10 include just the business rules each scenario depends on (S2 needs booking fixes F8; S3 needs F14; S5 needs churn from 3.9). Return to Stages 3–9 afterwards. Rubric weights: relevance 15, computer vision 20, agentic workflow 25, integration 15, KPIs 10, testing and documentation 10, presentation 5.

Demo KPIs, measured not claimed: count error, detection precision and recall, correct agent routing rate on a labelled scenario set, proposal approval rate, time from event to recommendation, duplicate or unauthorized actions (target zero).

---

## 8. Engineering standard
* Money as decimal types; timestamps in UTC; business dates in branch time.
* Transactions, row locks or constraints for anything concurrent. Idempotency keys for repeatable writes.
* Append-only audit for money, stock, payroll, permissions and agent actions.
* Consistent error codes, pagination, input limits, indexes checked on realistic data volume, no N+1 queries.
* Personal data: collect the minimum, record consent, support correction and deletion or anonymization while keeping legally required financial records.
* Production never starts with test providers, debug flags or missing required settings.

---

## 9. Start now
Reply with a short statement of your understanding, any contradiction you see in this file, and the commands you plan to run for **Stage 0**. Then wait for my approval.
---

## 10. Checkpoint mode

Added by the owner on 2026-11-26. It overrides rule 1 of section 1 ("one stage at a time") and the per-stage approval stops of section 7. Every other safeguard in this file stays in force.

**Checkpoints:** C1 = Stage 1. C2 = Stages 2-4. C3 = Stages 5-9. C4 = Stages 10-11. C5 = Stage 12. C6 = Stage 13.

1. **Inside an approved checkpoint** continue from stage to stage without asking, once that stage's "Done when" checks pass. Use one branch per stage (`stage-NN-name`), each starting from the previous stage's branch, with small local commits.
2. **Stop early only for:**
   * any hosted database action;
   * push, merge or deploy;
   * deleting data or files you did not create;
   * anything needing secrets or paid services;
   * applying a role or data migration to real data;
   * a missing business or legal value that blocks the work;
   * a conflict with this file;
   * a failure you cannot fix without weakening a safeguard.
3. **Other questions:** choose the simplest secure option, record it in `docs/master/DECISIONS.md` and list it at the checkpoint. If one item is blocked, finish the unrelated work first, then ask all questions together.
4. **Progress file:** maintain `docs/master/PROGRESS.md` (done, in progress, next, blockers) so a new session can resume when the owner says "continue".
5. **At each checkpoint:** a separate review agent compares the diff with this file's rules; fix confirmed problems; then give the owner a report of at most one page: what works, real test results, what is not verified, exact steps for the owner to check it, and decisions needed. Then stop. The report also repeats the credential-rotation reminder (DECISIONS.md D-017).

# Implementation Roadmap

Legend: **[CONFIRMED]** · **[PROPOSED]** · **[ASSUMPTION]** · **[OPEN]**.
**Per-phase working method [CONFIRMED]** (infographic): Discuss with owner → Document (SRS, DB, APIs) → Develop (backend + frontend) → Test (functionality, roles, branches) → Demonstrate → Collect feedback & improve → **Approve & freeze**. No phase starts before the previous one is approved.

No durations are given because no team size, budget or deadline was supplied (Q-GEN-2).

---

## 0. The approved 13 phases at a glance

Numbering is fixed: **13 phases**. Earlier working labels ("Phase 0", "Phase 1B", "Phase 2A", "Phase 2B") were delivery steps *inside* phases 1 and 2 and are not separate roadmap phases.

| # | Phase | Modules | Status |
|---|---|---|---|
| 1 | Discovery, requirements and decisions | — | ✅ complete (documents approved; open items tracked by phase in `OPEN_QUESTIONS.md`) |
| 2 | Technical foundation | M01 | ✅ implemented locally; **integration acceptance pending** (hosted Supabase, GitHub CI — see `development/INTEGRATION_ACCEPTANCE.md`) |
| 3 | Catalogue, staff and service–product mapping | parts of M02/M03/M06 | ✅ implemented and tested locally (migration 0002); real data waits for the P3 business answers; hosted migration waits for credential rotation |
| 4 | Scheduling, staff portal, attendance and leave | M04, M03 | ✅ implemented and tested locally (migration 0003), awaiting approval; hosted migration waits for credential rotation; real shifts, durations and policies wait for the P4 answers |
| 5 | Customer portal | M02 | ✅ implemented and tested locally (migration 0004), awaiting approval; policy items (consent wording, retention, OTP, branding) wait for the owner (P5 list); hosted migration waits for credential rotation |
| 6 | Billing and payments | M05 | ✅ implemented and tested locally, committed (`b939078`); hosted migration and owner policy items pending (status corrected 2026-11-22, see `development/PROJECT_STATUS_PHASES_1_10.md`) |
| 7 | Consumable and retail inventory | M06 | ✅ implemented and tested locally, committed (`b0d00b8`); hosted migration and owner policy items pending (status corrected 2026-11-22) |
| 8 | Expenses and payroll | M08 | ✅ implemented and tested locally, committed (`d58f4bb`); hosted migration and owner policy items pending (status corrected 2026-11-22) |
| 9 | Complaints and reviews | M09 | ✅ implemented locally, accepted by the owner, committed (`9af66e7`) |
| 10 | Reports and staff performance | M10 | ✅ implemented locally and committed (`aea88ae`); owner live acceptance partly deferred (items 1-2 passed, 3-7 viewed, rest deferred) |
| 11 | Retail computer vision | M07 | ⏳ |
| 12 | AI agents and orchestration | M11 | ⏳ |
| 13 | Churn prediction and production readiness | M12 | ⏳ |

Phases 3, 4, 5 and 6 are implemented locally (Phases 3-5 are approved and pushed; **Phase 6 is implemented locally, awaiting review: not approved, not committed, not pushed**). Nothing from Phases 7–13 was pulled in (no payroll, inventory consumption, CV, AI agents, churn, external messaging or location enforcement). Phase 6 is approved, committed and pushed (b939078). **Phase 7 — Inventory is implemented locally, awaiting review: not approved, not committed, not pushed.** Next, after approval: **Phase 8 — Expenses & payroll**.

## 1. Client module order vs. proposed order

Client plan: M01 Foundation → M02 Customer Portal → M03 Staff Portal → M04 Scheduling → M05 Billing → M06 Inventory → M07 Retail CV → M08 Expenses & Payroll → M09 Complaints & Reviews → M10 Reports → M11 AI Agents → M12 Churn & Deployment.

**[PROPOSED] adjustments, for the owner's approval:**
1. **Catalogue and staff before the customer portal.** A customer portal with nothing to book (no catalogue, availability or staff) can't be demoed meaningfully. Build *catalogue + staff + scheduling* first, then expose it to customers.
2. **Billing and consumable inventory close together.** The infographic's flow (service → usage entry → billing → automatic inventory update) ties them; doing Billing before Inventory is fine, but the consumption trigger (Q-MAP-5) must be designed with Billing.
3. **Data cleansing and import** (service catalogue, mapping, opening stock) becomes an explicit task, not an afterthought, because the assets show negative stock, mixed units and inconsistencies.
4. **Security tests (RLS isolation) are part of every phase's "done".**
5. **AI agents after real data exists** (≥ several weeks of bookings/usage). Churn model after months of history.
6. Deployment/hardening is continuous; M12 keeps a final production-readiness gate.

## 2. Phases

### Phase 1 — Discovery, requirements and decisions ✅ complete
Outputs: the requirement, architecture and decision documents in `docs/`.
Decisions and prerequisites that were gathered *within* this phase (formerly labelled "Phase 1B"):
- Business decisions are tracked by the phase that needs them (`requirements/OPEN_QUESTIONS.md`); technical decisions T-01…T-18 are in `requirements/OWNER_DECISIONS.md`.
- Still to collect before Phase 3 can be designed: final branch list, franchise restrictions, price scope, menu corrections, remaining menu pages, service durations, mapping authority (P3-01…P3-08).
- Hosting region and budget, and the legal check of customer-data handling, are needed before real data (Phase 5 / go-live), not before Phase 3.

### Phase 2 — Technical foundation (M01) ✅ implemented locally · acceptance pending
- Repo, CI, Docker, environments, config/secrets, lint/type/test baseline, Alembic.
- Orgs, branches, users, memberships, roles/permissions, branch switcher/context, audit log base, RLS framework + **isolation test suite**, MFA for privileged roles, app shell with role-based navigation and chosen brand tokens, i18n setup.
- **Delivered as two internal steps** (foundation scaffolding, then database/auth/RLS/shell). These were working labels only.
- **Exit criteria:** owner can create branches/users; manager sees only their branch; cross-tenant/branch tests pass; no table without RLS.

**Known Phase 2 carry-overs (need your decision on where they go; none is started):**
- *Membership management UI/API* (owner grants roles without the CLI) — proposed to ship with **Phase 3 staff management**, since staff records are where access is granted.
- *MFA enforcement for Owner/Accountant* and *rate limiting / CSP / WAF* — proposed as hardening in **Phase 13**, or earlier if you prefer.
- *Browser end-to-end tests* — proposed from **Phase 4** onward, when there are real workflows to test.

### Phase 3 — Catalogue, staff & service–product mapping (parts of M02/M03/M06 foundation) ✅ implemented locally — see `PHASE3_DESIGN.md`
- Service catalogue (categories, variants by length, Regular/Member prices, durations), import from menus after cleansing.
- Staff profiles, skills, branch assignment.
- Product master (consumable + retail), units/conversions, **service–product mapping with branch overrides** (from `PDT MAPPING`, `ADOOR`, `ATTINGAL`, `VARKALA`).
- **Exit:** owner reviews/approves the imported catalogue and mapping line by line.

### Phase 4 — Scheduling & appointments (M04) + Staff portal (M03) + attendance/leave (part of M03) ✅ implemented locally — see `PHASE4_DESIGN.md`
- Availability engine, booking lifecycle, walk-ins, approval workflow, rosters, attendance, leave requests/approval, staff "my day" view; notifications (first channel).
- **Delivered:** appointment lifecycle with confirm/reject, calendar (day/week/month), availability engine (unknown values reported, never invented), walk-ins, staff schedules/breaks/overrides, attendance with audited corrections (location **not** collected), leave with approval, in-app notifications, a receptionist role, staff my-day/punch/leave pages and a customer request page. **Not delivered by design:** GPS/geofence enforcement, external reminders, resources (chairs/rooms), billing.
- **Exit:** a full day at a branch can be run on the system in a pilot (needs the owner's schedules, durations, time zone and policies — the P4 list).

### Phase 5 — Customer portal (M02) ✅ implemented locally — see `PHASE5_DESIGN.md`
- Registration/login, browse services/staff, book/reschedule/cancel, history; consent capture; customer data rights.
- **Delivered:** sign-up into a salon (off until enabled), reviewed account linking, profile, service/branch/stylist browsing (published data only), customer availability on the shared engine (verified-only, manual review otherwise), booking requests that stay PENDING, upcoming/history, withdraw and change requests, consent records, privacy requests and data download, mobile-first portal, staff portal-administration page. **Not delivered by design:** OTP login, consent wording, retention/deletion policy, minors' handling, sensitive notes, customer import, app/WhatsApp, branding.
- **Exit:** a real customer can book end-to-end on mobile (needs the owner's schedules, durations, time zone, slot length and consent texts; browser end-to-end tests are still missing).

### Phase 6 — Billing & payments (M05) ✅ implemented locally, awaiting review — see `PHASE6_DESIGN.md`
- Invoices (Regular/Member pricing, tax per Q-BILL-1), payments, refunds, daily cash-up, invoice PDFs, customer invoice history, membership basics.
- **Built and tested:** POS, invoices (immutable, numbered, PDF), cash/UPI/card and split payments, discounts, refunds, cancellation, lifetime membership (₹100), customer invoice history, daily collection and cash count, branch-scoped accountant access, audit, idempotency. 'No browser end-to-end tests exist.'
- **Exit (not yet met):** accountant reconciles a day's takings; numbering/tax approved. **Blocked on the owner for:** GST rates and registration numbers (no branch can issue an invoice until set), the meaning of 'NA', discount/refund limits, numbering format, credit policy (P6-03…P6-18).

### Phase 7 — Consumable & retail inventory (M06) ✅ implemented locally, awaiting review — see `PHASE7_DESIGN.md`
- Stock ledger, receipts, usage entry (mapping-prefilled), variance, stock-take, expiry, transfers, alerts, reorder drafts, retail SKU stock & sales via billing; opening-stock import (cleansed).
- **Built and tested:** append-only stock ledger with trigger-maintained branch aggregates, explicit units, negative-stock flags, batches/expiry, suppliers, purchase orders and goods receipts (partial), branch transfers with in-transit, human-confirmed service usage from approved mappings (fixed / length / kit / group / range / actual) with reversal and duplicate protection, retail posting under an owner-configured rule, safe stock-sheet import with preview and all-or-nothing approval, dashboard/reports, 15 screens. No full-stack browser tests.
- **Exit (not yet met):** the "600 ml − 150 ml = 450 ml" scenario and a complete day's usage reconcile with physical counts at one branch. **Blocked on the owner for:** P7-01 (usage trigger), P7-02 (trusted opening figures and cut-off date), P7-03…P7-15.

### Phase 8 — Expenses & payroll (M08)
- Expense vouchers & approvals, petty cash, salary structures, advances, deductions, incentives, monthly payroll runs, payslips, locking.
- **Exit:** a dry-run payroll for a past month matches the owner's manual result.

### Phase 9 — Complaints & reviews (M09) ✅ implemented locally, awaiting review — see `PHASE9_DESIGN.md`
- Complaint workflow/SLA, evidence, resolution & compensation approvals, review collection with **fair routing** (Q-CX-1), feedback analysis (rule-based).
- **Exit:** owner approves policy and flows.

### Phase 10 — Reports & staff performance (M10) ✅ implemented locally, awaiting review — see `PHASE10_DESIGN.md`
- Branch and consolidated dashboards, KPI definitions agreed with owner, exports, scheduled reports, staff performance/incentive reports.
- **Exit:** owner's monthly review is possible from the platform.

### Phase 11 — Retail computer vision (M07)
- Data collection, dataset labelling, licence decision (Q-CV-3), detector + SKU identification, capture UI, reconciliation & verification queue, accuracy dashboard.
- Pilot with phone photos at one branch before fixed cameras.
- **Exit:** measured precision/recall on real shelves meets the target agreed in Q-CV-2.

### Phase 12 — AI agents & orchestration (M11)
- Agent framework (LangGraph), tool layer with RLS-bound identities, approval inbox, run logging/evaluation set.
- Order of delivery: Inventory Agent → Scheduling Agent → CX Agent → Quality Agent (needs definition) → Orchestrator.
- **Exit:** ≥5 predefined cross-agent scenarios behave correctly with traceable decisions and human approval.

### Phase 13 — Churn prediction & production readiness (M12)
- Rule-based churn first; ML when sufficient history; win-back suggestions with consent; load/security testing, backups/restore drill, monitoring, runbooks, training, go-live checklist.
- **Exit:** production launch approval.

## 3. Dependency view

```
P2 Foundation
 ├─ P3 Catalogue/Staff/Mapping
 │   ├─ P4 Scheduling/Staff portal/Attendance ── P5 Customer portal
 │   │        └──────────────┬──────────────────────┘
 │   └─ P6 Billing ─── P7 Inventory (consumption trigger) ─── P11 Retail CV
 ├─ P8 Payroll (needs Attendance, Billing incentives)
 ├─ P9 Complaints/Reviews (needs Bookings, Billing)
 └─ P10 Reports (needs data from 4–9)
P12 Agents (needs 4, 7, 9 data) ── P13 Churn & Go-live
```

## 4. Cross-cutting work in every phase
RLS isolation tests · audit logging for new sensitive actions · input validation & security review · accessibility · i18n strings · seed/test data · docs (SRS/API/DB) · demo + feedback + freeze.

## 5. Key risks to delivery

| Risk | Mitigation |
|---|---|
| Unclear business rules (payroll, membership, mapping quantities) | Resolve per-phase P1 questions *before* design of that phase |
| Dirty source data (stock sheets, menu typos) | Explicit cleansing + owner sign-off on imports |
| Scope too big for a single developer | Strict phase gates; defer CV/AI/churn until core is in real use |
| Franchise constraints (Naturals) not known | P3-02 answered before Phase 3 design |
| Privacy/compliance gaps | Legal review, consent design, PII minimisation |
| Staff adoption (usage entry is extra work) | Prefilled mapping, 2-tap entry, mobile UX, pilot with feedback |
| AI value without data | Rules first; AI after data accumulates |

## 6. Approval requested
Please approve or amend: (1) the proposed module reordering; (2) *(superseded)* Phase 2 has **no blocking business decisions** — it proceeds on team decisions T-01–T-18 in `requirements/OWNER_DECISIONS.md`; first real business blockers are Phase 3 items in `requirements/OPEN_QUESTIONS.md`; (3) the stack decisions listed in `TECH_STACK_RECOMMENDATION.md` §5.

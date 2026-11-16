# Implementation Roadmap

Legend: **[CONFIRMED]** · **[PROPOSED]** · **[ASSUMPTION]** · **[OPEN]**.
**Per-phase working method [CONFIRMED]** (infographic): Discuss with owner → Document (SRS, DB, APIs) → Develop (backend + frontend) → Test (functionality, roles, branches) → Demonstrate → Collect feedback & improve → **Approve & freeze**. No phase starts before the previous one is approved.

No durations are given because no team size, budget or deadline was supplied (Q-GEN-2).

---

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

### Phase 0 — Discovery (this phase) ✔ delivered for review
Outputs: the 8 documents in `docs/`. **Gate: developer/owner approval; P0 questions answered.**

### Phase 1B — Decisions & prerequisites (short, before any code)
- Answer P0 questions (branches, brand, billing/GST basics, roles, review policy, language, Naturals constraints).
- Confirm brand/design direction and collect logo/brand assets (low-fidelity wireframes of key role screens for approval — *not* done in Phase 1).
- Choose hosting regions/plan; create Supabase dev project; init Git/GitHub.
- Legal check on data handling (Q-LEG-1).
- Sample real data: remaining menu pages, durations, a cleaned stock snapshot.

### Phase 2 — Foundation (M01)
- Repo, CI, Docker, environments, config/secrets, lint/type/test baseline, Alembic.
- Orgs, branches, users, memberships, roles/permissions, branch switcher/context, audit log base, RLS framework + **isolation test suite**, MFA for privileged roles, app shell with role-based navigation and chosen brand tokens, i18n setup.
- **Exit criteria:** owner can create branches/users; manager sees only their branch; cross-tenant/branch tests pass; no table without RLS.

### Phase 3 — Catalogue, staff & service–product mapping (parts of M02/M03/M06 foundation)
- Service catalogue (categories, variants by length, Regular/Member prices, durations), import from menus after cleansing.
- Staff profiles, skills, branch assignment.
- Product master (consumable + retail), units/conversions, **service–product mapping with branch overrides** (from `PDT MAPPING`, `ADOOR`, `ATTINGAL`, `VARKALA`).
- **Exit:** owner reviews/approves the imported catalogue and mapping line by line.

### Phase 4 — Scheduling & appointments (M04) + Staff portal (M03) + attendance/leave (part of M03)
- Availability engine, booking lifecycle, walk-ins, approval workflow, rosters, attendance, leave requests/approval, staff "my day" view; notifications (first channel).
- **Exit:** a full day at a branch can be run on the system in a pilot.

### Phase 5 — Customer portal (M02)
- Registration/login, browse services/staff, book/reschedule/cancel, history; consent capture; customer data rights.
- **Exit:** a real customer can book end-to-end on mobile.

### Phase 6 — Billing & payments (M05)
- Invoices (Regular/Member pricing, tax per Q-BILL-1), payments, refunds, daily cash-up, invoice PDFs, customer invoice history, membership basics.
- **Exit:** accountant reconciles a day's takings; numbering/tax approved.

### Phase 7 — Consumable & retail inventory (M06)
- Stock ledger, receipts, usage entry (mapping-prefilled), variance, stock-take, expiry, transfers, alerts, reorder drafts, retail SKU stock & sales via billing; opening-stock import (cleansed).
- **Exit:** the "600 ml − 150 ml = 450 ml" scenario and a complete day's usage reconcile with physical counts at one branch.

### Phase 8 — Expenses & payroll (M08)
- Expense vouchers & approvals, petty cash, salary structures, advances, deductions, incentives, monthly payroll runs, payslips, locking.
- **Exit:** a dry-run payroll for a past month matches the owner's manual result.

### Phase 9 — Complaints & reviews (M09)
- Complaint workflow/SLA, evidence, resolution & compensation approvals, review collection with **fair routing** (Q-CX-1), feedback analysis (rule-based).
- **Exit:** owner approves policy and flows.

### Phase 10 — Reports & staff performance (M10)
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
| Franchise constraints (Naturals) not known | Q-BIZ-1 answered in Phase 1B |
| Privacy/compliance gaps | Legal review, consent design, PII minimisation |
| Staff adoption (usage entry is extra work) | Prefilled mapping, 2-tap entry, mobile UX, pilot with feedback |
| AI value without data | Rules first; AI after data accumulates |

## 6. Approval requested
Please approve or amend: (1) the proposed module reordering; (2) *(superseded)* Phase 2 has **no blocking business decisions** — it proceeds on team decisions T-01–T-18 in `requirements/OWNER_DECISIONS.md`; first real business blockers are Phase 3 items in `requirements/OPEN_QUESTIONS.md`; (3) the stack decisions listed in `TECH_STACK_RECOMMENDATION.md` §5.

# SalonOS — project status after Phases 1 to 10

Date: 2026-11-22 · Branch `ui/premium-redesign` · HEAD `aea88ae` (Phase 10 committed locally). The Signature UI redesign (frontend only) is **implemented locally; validation passed** (section 5). Nothing was pushed, deployed or run against a hosted database; no `.env` or secret was read. Every number below comes from a run made on this date unless stated otherwise.

## 1. Honest summary

* Phases 1 to 10 are **implemented and verified locally** with automated tests on a real local PostgreSQL stack.
* **Nothing has hosted evidence.** The hosted Supabase project has never been migrated past what is recorded in `INTEGRATION_ACCEPTANCE.md`; credential rotation is postponed, migrations 0013 to 0015 were never applied hosted, and GitHub CI results are owner-reported, not verified by this work.
* **Manual owner acceptance is incomplete**: Phase 10 has two items formally passed (2026-11-21), five viewed without a formal verdict, and the rest deferred by the owner. Other phases were accepted by the owner as recorded in their reports.
* Many business and policy answers are still outstanding (section 7). No figure or policy was invented to cover them.
* Phase 11 is **not ready to implement** (see `architecture/PHASE11_KICKOFF.md`).

## 2. Phase by phase

| # | Phase | Evidence in repository | State |
|---|---|---|---|
| 1 | Discovery and decisions | `requirements/*`, `OWNER_DECISIONS.md` (T-1 to T-107) | Complete; open items tracked by phase in `OPEN_QUESTIONS.md` |
| 2 | Technical foundation | `f22bcb8`; `INTEGRATION_ACCEPTANCE.md` | Implemented locally; **hosted and CI acceptance pending** |
| 3 | Catalogue, staff, products, mapping | `cdfdf9d`, migration 0002, `PHASE3_DESIGN.md` | Implemented locally; real data waits for P3 answers |
| 4 | Scheduling, staff portal, attendance, leave | `cdfcdaa`, 0003, `PHASE4_TESTING.md` | Implemented locally; policy items P4 open |
| 5 | Customer portal | `bb8e69c`, 0004, `PHASE5_TESTING.md` | Implemented locally; consent, retention, OTP, branding open (P5) |
| 6 | Billing, payments, membership | `b939078`, `BILLING_API.md`, `PHASE6_TESTING.md` | Implemented locally; policy items P6 open |
| 7 | Inventory (consumable and retail) | `b0d00b8`, `PHASE7_DESIGN.md`, `PHASE7_TESTING.md` | Implemented locally; policy items P7 open |
| (access) | Role and access management | `9617101`, `ROLE_REWORK_*` | Implemented locally; role model is Owner, Manager, Staff plus add-ons (migration 0014) |
| 8 | Expenses and payroll | `d58f4bb`, `PHASE_8_FINAL_ACCEPTANCE_REPORT.md` | Implemented locally; P8 items open |
| 9 | Complaints and reviews | `9af66e7`, `PHASE_9_FINAL_ACCEPTANCE_REPORT.md` | Implemented locally, accepted by owner; P9-04..06 open |
| 10 | Reports and staff performance | `aea88ae`, `PHASE_10_FINAL_ACCEPTANCE_REPORT.md` | Implemented locally; owner acceptance partly deferred; HR and Accountant add-ons (0015) |

The roadmap status table was stale for Phases 6 to 10 and was corrected today. Phase 11 to 13 are not started.

## 3. Implemented features (by area)

Foundation: organisations, branches, users, roles and permissions held in data tables, branch context, forced row-level security (RLS) on every table, audit log, MFA for privileged roles, i18n. Catalogue and staff: services, products, service-to-product mapping, staff records. Scheduling: calendar, booking requests, walk-ins, staff schedules, attendance, leave. Customer portal: self-booking, appointments, history, profile, privacy and consent, feedback. Billing: invoices, payments, refunds, memberships, collections, GST. Inventory: products, stock ledger (append-only), inward and outward, adjustments, consumption, suppliers, purchasing, transfers, expiry, import, reports. Finance: expenses, categories, payroll, salaries, advances, payslips. Feedback: complaints with enforced state machine, reviews with moderation, settings. Reports: financial, appointments, customers, inventory, staff, experience, own performance, insights, CSV export. Access: users and access, add-ons (billing desk, booking desk, financial reports, HR, Accountant), legacy accounts, Manager-reports staged rollout (dry run only; **not applied**).

## 4. Architecture and stack

Backend: Python, FastAPI, SQLAlchemy 2, Alembic (migrations 0001 to 0015, head `0015_hr_accountant_addons`), PostgreSQL with forced RLS (88 tables), strict mypy. Frontend: React 19, TypeScript, Vite, Tailwind v4, shadcn-style components, Vitest, Playwright. Identity: Supabase Auth with JWKS verification in hosted mode; a local JWKS stand-in for tests. The application never uses a service-role key in request handling. The Signature design (charcoal chassis, ivory sheet, forest green, copper, Fraunces and Geist) is in `frontend/src/index.css`.

## 5. Test results (run 2026-11-22; machine time zone normal)

| Check | Result |
|---|---|
| Backend ruff check, ruff format --check | clean (244 files formatted) |
| Backend mypy strict | no issues in 243 files |
| Backend pytest (`REQUIRE_DB_TESTS=1`, embedded PostgreSQL) | **1,304 passed**, 0 skipped, 18 min 43 s |
| Frontend prettier | all files formatted |
| Frontend typecheck (`tsc -b`) | clean |
| Frontend oxlint | no errors; 2 fast-refresh warnings (`ui/button.tsx`, `ui/badge.tsx`) |
| Frontend Vitest | **307 passed** |
| Production build (`vite build`) | built |
| Secret scan (source and `dist`) | no credentials detected |
| Mocked browser tests (Playwright) | **10 passed** |
| Live browser suite (real local stack, desktop and mobile) | **107 passed** (run twice; second run after the last code change) |
| Populated route and responsive sweep (5 people, desktop, tablet, phone) | 744 route and size combinations: 0 horizontal overflow, 0 blank pages, 0 console errors. The first sweep found a real overflow in the customer portal top navigation at tablet width (8 combinations); fixed in `CustomerLayout.tsx` and re-swept clean |
| Role and branch access | backend RLS and permission tests (inside the 1,304), live access specs, Vitest role tests |

Not run: `scripts\check-all.ps1` as a single wrapper (its steps were run individually); the backend was **not changed** in this work (git shows no backend or migration modification). Earlier records said 555 backend tests (`TESTING.md`, now annotated) and 1,275 after Phase 10; 1,304 includes the HR and Accountant add-on tests.

Visual review: screenshots at desktop, tablet and phone were inspected by eye for the owner dashboard, reports, invoices (phone) and customer home (tablet). Known cosmetic point: the invoice list on a phone wraps the date column tightly. Populated-state screens were reviewed using the synthetic live-stack data and temporary mocked fixtures only; nothing was written to a real database.

## 6. Manual acceptance still required

* Phase 10 checklist items 3 to 24 and items A, B, H1 to C1 (`PHASE_10_MANUAL_ACCEPTANCE_CHECKLIST.md`); items 3 to 7 were viewed but not formally passed.
* Hosted evidence for everything: apply migrations to the hosted project after credential rotation, hosted sign-in, hosted RLS check, CI result confirmation.
* Owner walkthrough of the redesigned UI per role on the local preview (this redesign has had no owner sign-off beyond approving the direction).
* Staging and production readiness is Phase 13 work.

## 7. Unresolved owner decisions (not invented)

P3-01..P3-08 (branch list, price scope, durations, mapping authority); P4 shift, duration and leave policies; P5 consent wording, retention, OTP, branding; P6-03..P6-18 billing policy items; P7-01..P7-15 inventory policy items (including expiry window and reorder quantities); P8-01..P8-05 payroll items; P9-04 customer-facing status wording, P9-05 evidence with consent, P9-06 review moderation policy; P10-01 KPI targets, P10-03 HR scope (draft salary changes not built), P10-04 Accountant scope, P10-05 legacy Accountant migration, confirmation of P10-02 stock-cost unit; P11-01..P11-04 (retail CV); P12 questions; credential rotation, repository privacy and push approval; Manager-reports rollout (`manager-reports-apply` not run, needs explicit authorization). See `requirements/OPEN_QUESTIONS.md` for the authoritative list; this section only indexes it. Section 7A records the default assumed for each item under the owner's delegation (2026-11-23); section 7B lists what still needs the owner personally.

### 7A. Assumed decisions register (added 2026-11-23 under the owner's delegation; every row is an assumption the owner can revise)

Method: for each open item I used the existing owner decisions (`OWNER_DECISIONS.md`), the design documents and what the code already does, and adopted the most conservative default that fits Phases 1 to 10. **No business fact was invented.** Where a value is the owner's own fact (tax rate, limits, time zone, opening stock), the safe default is that the system **blocks or stays empty until the owner enters it**; those rows say "Owner value" and are repeated in section 7B. No code was changed for this register: each default is what the code already does, taken from the design documents and the "current behaviour" column of `OPEN_QUESTIONS.md`. I did not re-test each row individually; the Phase 6 to 10 reports name the tests behind the rules marked "tested".

| ID | Assumption adopted | Rationale and limitation |
|---|---|---|
| P3-01 | Branches are data; the owner creates the real branch list. None is hard-coded (T-02) | Avoids guessing Varkala versus Trivandrum. The real list must be entered |
| P3-02 | No franchise restriction is enforced; prices, products and suppliers are owner-editable | **Legal risk:** a franchise agreement may restrict pricing, products or software. Owner should check before go-live |
| P3-03 | One organisation-wide catalogue; the model supports branch-specific overrides if wanted later | Simplest, consistent with the import |
| P3-04, P3-05 | Rows with ambiguous prices (duplicate, `1200 / 350`, no price, 3533 versus 3535) are not imported; services without a confirmed duration have none, so availability is "cannot be verified" (T-33, T-47) | Never import wrong prices or invent durations |
| P3-06, P7-09, P7-10 | `PDT MAPPING` is the working source; every mapping line is a draft until a person approves it, and only approved lines are used | Human approval is the control |
| P3-07, P7-11 | A range ("15 to 20 gms"), "DEPENDS" or a missing quantity records **no** deduction and says so | No silent stock change |
| P3-08 | Designation is a label; price does not depend on stylist level | Not modelled; revisit for tiered prices |
| P4-01 | English only; strings are i18n-ready (T-07) | Malayalam is a later content task |
| P4-02 | A receptionist or authorised manager confirms bookings; customer requests are never auto-confirmed | Already decided (C-01) |
| P4-03, P5-10 | No cancellation deadline, fee or deposit is enforced; customers send requests, the salon decides | **Financial risk** of inventing fees; none charged |
| P4-04 | Only per-stylist overlap is enforced; no chair or room limit | Resource model deferred |
| P4-05 | Hair length is chosen at booking or at the chair; the biller can change the line and the change is audited | Matches the billing flow |
| P4-06 | Walk-ins need no account (T-29) | Decided |
| P4-07 | No GPS or biometric enforcement; enforcement postponed (C-06) | **Privacy and legal risk** if location is added later |
| P4-08 | Shifts, weekly off, leave types, holidays, late and overtime rules are owner configuration; none applied until set | Policy values are the owner's |
| P4-09, P5-06 | In-app notifications only; no SMS, WhatsApp or e-mail provider; web only | Avoids cost and consent issues |
| P4-10 | Responsive web for desktop, tablet and phone; no native app or offline mode | Covered by the responsive sweep |
| P4-11 | **Owner value:** branch time zone. Unset means availability "cannot be verified" (T-33, T-40) | Never guess a zone |
| P4-12 | Front-desk roles see customers organisation-wide as implemented; revisit for privacy | Current behaviour |
| P4-13 | Leave documents are references only; no upload | Data-protection risk avoided |
| P4-14 | Any overlap is blocked, including across branches | Conservative |
| P5-01, P5-09 | E-mail sign-in; self-registration off until the owner enables it; no OTP | Avoids SMS cost and open sign-up |
| P5-02 | Neutral SalonOS styling; no third-party logo or marks | **Trademark risk** avoided |
| P5-03 | Mechanism only: owner-authored consent texts, append-only decisions, requests reviewed by a person; nothing deleted automatically | **Legal risk (privacy law):** consent wording, retention and deletion need legal review before real customer data |
| P5-04 | Sensitive health notes are not collected; staff free-text notes are never shown to customers | Avoids special-category data |
| P5-05 | No customer data imported | **Owner value:** source and consent |
| P5-07 | Customers see verified slots only; otherwise they request and the salon confirms (T-47) | Never invent availability |
| P5-08 | Stylist skills and member prices are not shown to customers | Conservative |
| P5-11 | Customer e-mail is read-only in the portal; account changes are made in the identity provider | Not built |
| P6-03, P6-16 | **Owner value:** GST registration and rate per branch; a branch cannot issue invoices until a rate is set. Prices include GST (C-14). Membership fee GST is an owner setting; cards cannot be issued until set | **Tax risk:** no rate invented. One rate per branch; no CGST/SGST split |
| P6-04, P6-14 | Membership fee and lifetime validity as decided; branch validity is an owner setting and cards cannot be issued until set; revoke only | No assumption possible without the owner |
| P6-06, P7-15 | **Owner value:** discount and refund limits. Until set, a receptionist cannot approve those transactions alone; managers and owners hold the overrides | **Financial risk:** safest is "cannot" |
| P6-07 | Invoice numbering `{branch code}-{counter}`; no tips or service charge; invoices immutable, corrections by credit note | Documented |
| P6-09, P6-18, P6-21 | Packages, wallets, loyalty, customer invoice view and product-sale commissions are not built | Outside Phase 1 to 10 scope |
| P6-10, P6-11 | A line with member price "NA" or an "onwards" price is blocked until the biller confirms or types an amount with a note; the note is audited | No guessing prices |
| P6-12 | The job-card layout follows the owner's photograph (C-16); the Naturals logo is not printed | Right to use the mark unconfirmed |
| P6-13 | Part payment or credit is off by default; an owner switch enables it; no credit terms or reminders | **Financial risk** |
| P6-15 | Managers, owners and accountants cancel invoices, override prices and run the cash count; the receptionist does not | Per `PHASE6_DESIGN.md` |
| P6-17 | Petty cash and float are handled in Phase 8 expenses, not the cash count | Documented |
| P6-20 | Health fields on the job card are not recorded digitally | **Special-category data risk** avoided |
| P7-01, P7-13 | An authorised person confirms usage; nothing deducts silently on invoice or appointment. The retail deduction trigger is an owner setting; unset means manual posting | Prevents wrong stock |
| P7-02 | Opening stock needs an explicit count date and human approval; negatives and text are excluded; no stock value is seeded | **Owner value:** which figures to trust |
| P7-03 | Over-use is flagged, never blocked; empty tolerance means any excess is flagged | Visibility without blocking |
| P7-04 | Suppliers, purchase orders and receipts exist; no approval workflow or payment link; stock rises only on a confirmed receipt | Keeps stock honest |
| P7-05 | Transfers have in-transit and receipt confirmation; shortfalls stay visible; FEFO is advice; empty expiry window means no alert | **Owner value:** the window |
| P7-06, P7-07 | Kits consumed whole; stock aggregated per product and branch | Decided (T-13) |
| P7-08, P7-14 | Retail price optional (biller types it); no discounts or commission; grams or millilitres sold need a pack size or the line is reported and not posted | Never post a guess |
| P7-12 | Minimum stock is optional per branch; products without one are never reported low; no low-stock notifications | **Owner value:** thresholds and reorder quantities |
| P8-01 | Fixed monthly salary only; commission, incentive and overtime are zero today | Per the owner's brief |
| P8-02 | No PF, ESI, professional tax or TDS is computed; payroll is a management record, **not statutory compliance** | **Legal risk:** a qualified accountant must handle statutory deductions |
| P8-03 | Advances are recovered oldest first, never above the amount payable; any remainder carries forward; recovered never exceeds paid | Enforced in the database |
| P8-04 | Payroll is recorded per employee (partly paid until fully paid); the system records payments but does not move money | No payment gateway |
| P8-05 | Expense states Draft to Paid; manager limit default ₹5,000; receipts are text references; no upload | Upload is a future secured feature |
| P9-01 | No SLA timers, escalation or breach alerts; `due_at` is stored | Deferred |
| P9-02 | No complaint, refund or redo policy text is built in; resolution notes are free text | **Owner value:** policy |
| P9-03 | Review-link fields exist and are empty; nothing is sent automatically | **Owner value:** links |
| P9-04 | English customer-facing status labels as implemented | Revisit with the portal redesign |
| P9-05 | No evidence uploads | Privacy risk avoided |
| P9-06 | Moderation mechanism only: a reason is mandatory and every action is audited | **Owner value:** when to hide, flag or reject |
| P10-01 | No KPI targets exist; reports show actuals with their basis | Targets are the owner's |
| P10-02 | A goods-receipt unit cost is the price of one entered unit (D1) | Client confirmation recommended |
| P10-03 | HR is read-only for staff records and salary structures; drafting changes is not built | Needs a reviewed permission change |
| P10-04 | The Accountant cannot approve expenses, see the audit log or reconcile payroll | Segregation of duties |
| P10-05 | The legacy Accountant is not converted | Needs per-person approval |

### 7B. Needs the owner personally

1. **Enter the owner values the system waits for** (none was invented): GST registration and rate per branch; membership fee GST; whether membership is valid at all branches; branch time zones; discount and refund limits; opening stock figures and count date; minimum stock levels and the expiry alert window; customer consent texts; shifts, leave types and holidays; the real branch list.
2. **Accept or revise the assumptions above**, in particular no statutory payroll deductions (P8-02), no cancellation fees (P4-03), no franchise restrictions (P3-02), and consent and retention (P5-03).
3. **Legal and tax review before real data:** franchise agreement terms, privacy consent and retention, statutory payroll compliance.
4. **Manually review the financial report figures** (Phase 10 checklist items 3 to 24) against invoices and payments you know; automation cannot judge them for you.
5. **Manually confirm the redesigned UI** per role on the local preview.
6. **Hosted steps:** credential rotation, hosted migrations 0013 to 0015, hosted sign-in, and the Manager-reports rollout (needs explicit authorization).

## 8. Technical debt and known limitations

* The UI redesign (about 100 modified frontend files) and the two preview scripts are implemented locally and validated; `package-lock.json` carries unrelated npm "peer" flag churn and the removal of two optional `@emnapi` entries alongside the Fraunces font addition (audited, kept as is).
* Documentation numbering conflicts for the CV questions (see Phase 11 kickoff) and counts in older reports are historical; they were annotated, not rewritten.
* A known local-date versus UTC inconsistency appears at night in India (Phase 10 report section G).
* Report speed depends on RLS policy shape; a policy rewrite is a separate approved security change.
* Phone invoice table density, and a handful of oxlint fast-refresh warnings.
* CI results and hosted behaviour are unverified by this work.

## 9. Deferred features (by design)

Retail computer vision (Phase 11), AI agents (12), churn prediction and production readiness (13), OTP and GPS, external messaging providers, SLA timers, complaint evidence uploads, KPI targets, background jobs and cached report tables, stock revaluation, HR record maintenance and draft salary changes, conversion of legacy Accountants.

## 10. Preview command

`cd d:\SalonOS; .\scripts\preview-local.ps1` (optionally `-Person manager_a1`, `stylist_login` or `customer_login`, and `-Path /customer`). It starts a throw-away local stack; avoid `-Seed` unless you accept synthetic data in that throw-away database.

## 11. Customer portal follow-up and decisions recorded for review

* **Customer portal redesign is a post-Phase-10 follow-up (owner instruction, 2026-11-23).** The portal received the shared Signature styling and layout pass during the redesign and keeps all existing functions (sign-in, booking, appointments, history, feedback and complaints, profile, privacy). The owner will change its design and workflow after Phase 10; no further portal redesign or expansion is planned before then. Only functional, security and serious responsiveness fixes are in scope (one such fix: tablet navigation overflow, found by the sweep).
* **Code scan (2026-11-23):** no TODO, FIXME, NotImplementedError, placeholder text or console logging remains in `backend/app` or `frontend/src`.
* **Assumptions made in the UI work (no business rule changed):** status groupings on the walk-in board (waiting = waiting, scheduled, awaiting confirmation; done = done, closed); stock meters use minimum stock only as geometry while real figures are shown; report masthead and card styling carry no new figures.
* **Hosted and production verification: none.** Everything in section 5 is local and synthetic.

# Phase 10 coordinator briefing — Reports, Business Intelligence and Staff Performance

Written for a B.Tech CSE graduate who has to explain this part of SalonOS technically to a project coordinator. It describes
what was **actually built** (the code in this repository), not only what was planned. All sample figures marked
*synthetic* are made up for explanation. **Automated verification is complete; manual testing by the owner has not been
done yet** (see section K).

---

## A. Phase 10 overview

**The problem.** A salon owner with several branches needs to answer questions such as: *How much did we bill and how much did we
actually collect? How much do customers still owe? What did each branch cost to run? Are cancellations rising? Which staff
member did which work? Are customers happy?* Before Phase 10 the system held all the raw records (invoices, payments,
appointments, stock movements, payroll, reviews, complaints) but could only list them. People would have had to add up
numbers by hand, and different people would add them up differently.

**Why reporting matters in a multi-branch system.** Three things become hard at the same time: (1) *accuracy* — money has
several meanings (billed, collected, refunded, outstanding) and mixing them gives wrong answers; (2) *scope* — a branch manager
must see their branch and not the others, and a front-desk person must see no reports at all; (3) *explainability* — a number the
owner cannot trace to a rule is a number nobody trusts.

**What existed before.** A monthly finance dashboard (expenses, payroll, advances), a daily collection report for one branch, an
inventory overview and one CSV export (expenses). No appointment, customer, staff or profitability reporting, no charts, no
PDF reports.

**What Phase 10 adds.**

* 22 report endpoints in six families (financial, appointments, customers, inventory, staff, customer experience) plus a personal
  "My performance" report and an "Insights" engine. Every report returns the same envelope: headline figures, tables (with the chart
  that draws them), completeness notes, the branches left out and why, and the definition of every figure.
* A metric catalogue: 78 metrics, each with formula, source of truth, date rule, branch rule and limitations
  (`docs/development/PHASE_10_METRIC_CATALOGUE.md`, generated from the code).
* Eight screens (Overview, Financial, Appointments, Customers, Inventory, Staff, Experience, My performance, Insights) with
  accessible SVG charts and tables.
* CSV and PDF export of exactly what the screen shows, audited and rate-limited.
* One database migration (0013) with six permissions, one narrowly scoped function and one settings table.

---

## B. System architecture

```mermaid
flowchart LR
  subgraph Browser["Browser (React + TypeScript)"]
    P[Report pages<br/>FamilyPages, Overview, My performance, Insights]
    C[Shared components<br/>PeriodPicker, BranchFilter, MetricCard,<br/>DataTable, SVG charts, ExportButtons]
    S[reportsService.ts<br/>typed API calls]
    P --> C --> S
  end
  subgraph API["FastAPI backend"]
    R[endpoints/reports.py<br/>route guards, period + branch parameters]
    G[registry.py<br/>report -> function + permissions]
    SC[scope.py<br/>branches where the caller holds ALL permissions]
    SV[reporting/*.py<br/>financial, appointments, customers, inventory,<br/>staff, experience, insights, export]
    A[audit.py]
    R --> G --> SC --> SV
    R --> A
  end
  subgraph DB["PostgreSQL (restricted role salonos_app)"]
    RLS[Row-level security, FORCED<br/>on every source table]
    T[(invoices, payments, appointments,<br/>stock_movements, payroll, reviews, ...)]
    F["salonos_private.own_service_counts()<br/>(the only SECURITY DEFINER object)"]
    RLS --> T
  end
  S -- "HTTPS + JWT" --> R
  SV -- "SQL GROUP BY, bound parameters" --> RLS
  SV --> F
```

**Layers, in plain words**

| Layer | What it does | Where |
|---|---|---|
| Frontend | Draws screens from the server's report envelope; hides links the person cannot use (a convenience, not security) | `frontend/src/pages/reports`, `components/reports`, `services/reportsService.ts` |
| API | Validates the period (at most 24 months), checks the permission, narrows the branches, calls one service function, audits | `backend/app/api/v1/endpoints/reports.py` |
| Services | One module per family; each report is a function returning the same `ReportResult`; all numbers come from SQL `GROUP BY` | `backend/app/services/reporting/` |
| Database | Stores the facts; **row-level security (RLS)** filters every row by who is asking | migrations `0001`–`0013` |

The two security layers are independent on purpose: the service decides which branches a report *should* cover (layer 1);
PostgreSQL still refuses any row the person may not read (layer 2), even if layer 1 had a bug.

---

## C. Reporting data flow — an Owner opens the Financial report

1. **React.** The owner opens *Reports → Financial reports*. `FamilyPages.tsx` keeps three pieces of state: the period (default: this
   month), the branch ("all"), and which report of the family is active (Summary). `PeriodPicker` validates dates (end not before start,
   at most 731 days); an invalid period is never sent.
2. **Typed call.** `ReportSection` calls `reportsApi.report(org, 'financial-summary', period, branch)` →
   `GET /api/v1/organizations/{org}/reports/financial/summary?from=2026-11-01&to=2026-11-20` with the user's JWT.
3. **FastAPI route.** `reports.py` registered this route from the registry entry `financial-summary`. Its guard
   (`require_any_org_permission_of`) needs `report.financial` in the organization. `period_query` builds a `Period`
   (inclusive business dates) and rejects bad ranges with 422.
4. **Request session.** `get_session` opens a transaction as the restricted database role `salonos_app` and sets the caller's identity for
   the transaction. From now on **every query is filtered by RLS** for this person.
5. **Scope resolution.** `scope.resolve_scope(...)` loads the organization's branches and keeps those where the caller holds
   `report.financial` (an organization-wide Owner grant covers all). A `branch_id` in the URL can only *narrow* this set; naming
   a branch outside it is a 403. Branches without a time zone are removed and listed as "excluded: time zone not set".
6. **SQL aggregation.** `financial.summary` runs a handful of statements, each a `GROUP BY` over numeric columns, for example
   billed totals per branch from `invoices` joined to `branches` to read each invoice's date in **its branch's time zone**:
   `(issued_at AT TIME ZONE branch.timezone)::date BETWEEN :from AND :to`. A plain UTC range on `issued_at` is added first so
   PostgreSQL can use the index before RLS is applied.
7. **RLS.** For each row PostgreSQL evaluates the table's policy ("does this person hold `invoice.read` or `report.financial` at this
   row's branch?"). A branch manager would silently get only their branch here even if step 5 were wrong.
8. **Envelope.** The service builds metrics, tables (with chart hints), completeness notes and the definitions from the catalogue; money
   is formatted from `Decimal` to a string with two decimals. The view is written to the audit log (`report.viewed`).
9. **Rendering.** `ReportView` draws metric cards (value, basis, "Estimate" badge, change as text with an arrow), the completeness
   banner, each table as a chart plus a real `<table>`, the export buttons (only if the person holds `report.export`) and the definitions.

---

## D. Database and source-of-truth mapping

The rule: **every figure is computed from the record that is the source of truth, never from an approximation.**

| Question | Source of truth | Why not something else |
|---|---|---|
| What was sold, to whom, with which staff | `invoice_lines` (`staff_id`, `service_id`, amounts) | An appointment has no price; only invoice lines do |
| Money received or returned | `payments` ledger (`kind` payment or refund, never changed) | Invoice totals say what was *charged*, not what was *paid* |
| Tax at the time of sale | tax values stored on each invoice | Re-computing from today's GST settings would rewrite history and break the branch-specific GST model |
| Did a visit happen | `appointments.status` | An invoice can exist without an appointment (walk-in) and an appointment without an invoice |
| Who cancelled | `appointment_status_history.changed_by` | The appointment row only says it is cancelled |
| Stock on hand | `stock_levels`; usage, waste and write-offs from the `stock_movements` ledger (reversals net against their original) | Recomputing from partial lists drifts |
| Stock cost | `goods_receipt_lines.unit_cost` (weighted average of the *costed* receipts) | Movements carry no cost; where no cost exists the product is listed as uncosted, never valued at zero |
| Operating expenses | `expenses` with status APPROVED or PAID | SUBMITTED expenses are not decided yet |
| Payroll cost | `payroll_lines` of finalized runs + `payroll_adjustments` | Run-level totals leave out adjustments made after finalization (proved by a test) |
| Ratings | `reviews` (non-withdrawn, non-rejected for management) | — |
| Complaints | `complaints` (counts, times, reopens; never the text) | — |
| Attendance rate | `attendance_records` against `staff_schedules` (+ day-off overrides) | Without a schedule the "expected days" are unknown, so only counts are shown |

---

## E. Metric explanations (simple language)

All 78 are in `PHASE_10_METRIC_CATALOGUE.md`. The important ones:

**Financial**

* **Net billed ex-GST (headline revenue)** — what the salon earned from issued invoices *before* GST. Formula: sum of each invoice's taxable value.
  Dated by the invoice's issue date in the branch's local date. Limitation: uses the GST stored on each invoice, and a later cancellation removes the invoice from every period.
* **Billed incl. GST / GST** — what customers were charged, and the tax part of it. A reporting figure, **not a GST return**.
* **Refunds / Refund reversal ex-GST (estimate)** — refunds are payments going back out. The owner decided a refund *reverses revenue*, and its GST is apportioned pro rata per refund row (so it is shown as an **estimate**).
* **Collected** — payments received minus refunds, by the day the money moved. It never comes from invoice totals or appointment values.
* **Outstanding receivables** — for each issued invoice: total minus payments so far; summed where positive, as of the last day of the period; aged into 0–7, 8–30, 31–60 and 61+ days.
* **Operating expenses** — approved and paid expenses only; submitted ones are shown apart as "awaiting approval".
* **Payroll cost (accrual)** — for finalized, partially paid and paid runs: gross earnings − unpaid deduction + adjustments (adjustments belong to the run's period). Advance recovery is *not* a cost. Cash payments are shown separately by their payment date; runs settled before payment records existed are labelled **Legacy settled** and are never given a date.
* **Operating margin (management estimate)** — net revenue − direct stock cost − payroll cost − operating expenses. Always labelled an estimate, never "profit", with a mandatory panel of what it leaves out.

**Appointments:** completion, cancellation and no-show rate use only appointments with an outcome (completed, cancelled, no-show) as the denominator; past appointments still pending/confirmed are listed as data-quality exceptions. "Who cancelled" appears only where the history proves it.

**Customers:** *new* = first completed visit in the period; *returning* = completed visit with an earlier one; *retention* = share of a period's new customers who came back within 90 days (customers younger than 90 days are excluded and the period is marked incomplete); spend and average bill come from issued invoices; no names are shown.

**Inventory:** stock value is partial (only costed products); consumption, wastage, damage and expiry write-offs come from the ledger net of reversals; "below minimum" lists products at or under their branch minimum (no order quantities are invented).

**Staff:** services and revenue come from invoice lines that name the staff member (billed, ex-GST); lines without a staff member form an **Unassigned** row and are never spread; attendance counts, schedule-based rate where a schedule exists, leave days, ratings (average only from five reviews), complaints involving the person (management only). **No ranking, no score.**

**Experience:** average rating, distribution, review rate, complaints by category/priority/channel, median and 90th-percentile resolution time, reopen rate, monthly trend per branch. Never any review or complaint text.

---

## F. Financial calculation examples (all figures are SYNTHETIC)

1. **GST-inclusive price → ex-GST revenue.** A service is listed at ₹1,500.00 including 12% GST. Taxable value = 1500 ÷ 1.12 = **₹1,339.29**; GST = 1500 − 1339.29 = **₹160.71**. The headline revenue counts ₹1,339.29.
2. **Partial payment.** An invoice of ₹1,300.00 receives ₹800.00 by UPI. Billed ₹1,300.00; collected ₹800.00; **outstanding ₹500.00**. The payment is one ledger row and is counted once.
3. **Refund.** An invoice of ₹100.00 (taxable ₹89.29) is paid by card, then ₹40.00 is refunded in cash. Collected = 100 − 40 = **₹60.00**. The revenue reversal ex-GST (estimate) = 40 × 89.29 ÷ 100 = 35.716 → **₹35.72**. The invoice itself is unchanged.
4. **Outstanding.** Outstanding = total − payments = 100.00 − 100.00 = 0.00. Because a refund is treated as reversing revenue, (total − refunded) − (paid − refunded) equals total − paid, so the report agrees exactly with the billing module's own balance.
5. **Payroll cost.** A staff line: gross earnings ₹25,000.00, unpaid-leave deduction ₹1,000.00, a later adjustment +₹500.00 → cost **₹24,500.00**. If ₹4,000.00 of advance is recovered, the staff member's net payable falls to ₹20,500.00 but the *cost* does not change. (The run-level `net_total + advance_recovery_total` would give ₹24,000.00 and miss the adjustment — the reason the line-level formula is used.)
6. **Operating margin (management estimate).** Net revenue ₹100,000.00 − direct stock cost ₹5,000.00 − payroll cost ₹40,000.00 − operating expenses ₹25,000.00 = **₹30,000.00 (30%)**, shown with the panel: uncosted stock, employer-side payroll costs, no head-office overhead, GST payable and input credit, gateway fees, pending expenses and unfinalized payroll are **not** included.

---

## G. Security architecture

* **RBAC.** A person holds roles; roles carry permissions (`report.financial`, `report.operations`, `report.staff`, `report.read_own`, `report.export`, `report.insights`, `report.configure`, plus existing ones such as `expense.read`, `payroll.read`, `inventory.report`). Roles: Owner (all), Branch Manager (branch-scoped reports, export, insights, own page), Accountant (financial + inventory + export), Staff (own page), Front Desk / Receptionist (no reports), Customer (none).
* **Branch scope.** The service keeps only branches where the caller holds *every* permission of the report. A requested branch can only narrow it; a forbidden branch is 403 and reveals nothing.
* **RLS and FORCED RLS.** Row-level security lets the database itself hide rows; "forced" means even the table owner is subject to it. All report queries run as the restricted role `salonos_app`; there is no service role and no bypass.
* **SECURITY DEFINER and the staff helper.** A `SECURITY DEFINER` function runs with its owner's rights, which is dangerous if it is broad. The only one in Phase 10, `own_service_counts`, has no parameter for a staff id (it finds the *caller's own* staff row), returns four columns (branch, service, month, count — no amounts, no customer or invoice ids), has a fixed `search_path` (so nothing can hijack the objects it uses), and is executable by the application role only. It exists so staff can see *how many* services they did without ever getting access to invoice lines.
* **Cross-branch isolation.** Verified by API tests, SQL-level tests as the restricted role and the live browser suite (a manager of A1 gets 403 for A2 and sees only A1 numbers).
* **Export permissions.** An export needs the report's own permissions **and** `report.export`; it is produced from the same function as the screen, so it can never contain more.
* **Audit.** `report.viewed` for financial and staff reports, `report.exported` for every export, `report.insight_configured` for thresholds. Metadata holds ids, report key, period, branches, format and row counts — never report data, names or amounts.
* **Staff and customer privacy.** Aggregates only: no customer name or phone, no review or complaint text, no salary in staff performance. A staff member cannot see their own attributed revenue; ratings are hidden below five reviews.

---

## H. Frontend explanation

* **Navigation** (`config/navigation.ts`, `routes/routeObjects.tsx`) shows entries by permission and lazy-loads report pages (`routes/reportPages.tsx`), so charts add nothing to the main bundle. Staff see only *My performance*; Front Desk sees nothing. The server enforces access regardless.
* **Pages.** `ReportsOverviewPage` (the families you may open, with headline figures from the server), `FamilyPages.tsx` (Financial, Appointments, Customers, Inventory, Staff, Experience: period + branch + a switch between the reports of the family), `MyPerformancePage`, `InsightsPage` (insights with evidence; the Owner also edits rule thresholds).
* **Shared components.** `PeriodPicker` (quick ranges, custom dates, compare toggle, validation), `ReportBranchFilter` (only branches the server returns for that report), `MetricCard` (value, basis, **Estimate** badge, change as text and arrow, definition), `MetricInfo`, `DataTable` (real `<table>`, keyboard-sortable headers with `aria-sort`), `CompletenessBanner` (warnings start with the word "Warning"), `ExportButtons` (only with `report.export`), `ReportView`/`ReportSection` (loading, error, empty and data states).
* **Charts** (`Charts.tsx`): hand-written SVG — `BarChart`, `LineChart`, `StackedBar`, `Sparkline`. No library was added. Each chart has `role="img"` with a title and a description that contains the numbers, uses a different fill pattern, dash style and marker per series (never colour alone), writes values as text, is static (nothing animates, so reduced-motion preferences are respected), and is always shown with its data table.
* **No fake data.** Every figure on every screen comes from the API; empty periods show an honest empty state.

---

## I. CSV and PDF exports

* One **registry** (`registry.py`) lists every report with its function and permissions. The screen route and the export route both go through it, so the dataset, columns, permissions and branch scope are identical.
* **CSV:** UTF-8 with a byte-order mark (Excel opens it correctly), a commented header (title, report, period, branches, basis, notes, then the definitions), metrics, then each table. Numeric cells are written as numbers.
* **PDF:** ReportLab (already a dependency) draws metric and data tables with a definitions footer; the DejaVu font already used for invoices handles the rupee sign.
* **Formula injection.** A spreadsheet treats a cell starting with `=`, `+`, `-`, `@` (or a tab, carriage return, line feed, also after leading spaces or in full-width look-alike forms) as a formula, so a title such as `=HYPERLINK(...)` typed into an expense could run on the accountant's computer. `csv_safe` prefixes such **text** cells with an apostrophe. Numbers and dates are not text, so a legitimate negative amount stays a number. The same helper now protects the existing expense CSV (the one approved change to existing code).
* Exports are rate-limited, audited and never contain customer names, phones or salary.

---

## J. Business insights (deterministic, not "autonomous AI")

* Eight fixed rules: revenue decline, expense increase (per category), cancellation/no-show increase, rating decline, complaint increase, wastage increase, expiry-loss increase, change in services per attended day.
* Each rule compares the current period with the previous period of the same length using **the same metric functions the reports use**.
* **Off by default.** A rule is disabled until the Owner enters both a change threshold and a minimum number of records (the database refuses to enable a rule without both). There are no default thresholds.
* A rule fires only if **both** periods reach the minimum sample **and** the relative change reaches the threshold. The result shows the evidence (both values, change, sample sizes, threshold) and which report holds the numbers.
* Wording is neutral; staff-related insights say they are context, not a conclusion. Nothing is ranked, scored, notified or done automatically; no external service or model is involved. That is why it is "explainable rules", not AI.

---

## K. Testing strategy

* **Hand-calculated fixtures.** The expected numbers are worked out by hand in the test files (for example 1500 incl. 12% GST → 1339.29 + 160.71) and compared with the code's answer; the test never asks the code for its own expected value.
* **Reconciliation.** Collected, refunds, net, payment methods and outstanding are compared with the billing module's own daily collection summary.
* **Unit tests** for periods, Monday weeks, month lists, `csv_safe`, formatting, catalogue completeness.
* **Integration (API) tests** per family, including role matrices (Owner, branch-limited Manager, Accountant, Staff, Front Desk, Customer, other organization) and forged branch ids.
* **Database/RLS tests as the restricted role** for the settings table and the staff helper, plus migration round trip (upgrade, downgrade, re-upgrade) and refusal when thresholds exist.
* **Frontend tests** (Vitest + Testing Library) for navigation by permission, states, accessibility of charts and tables, sorting, period validation, branch narrowing, exports and insights.
* **Live browser suite** (real Chromium, FastAPI and PostgreSQL with RLS; only the identity provider is a local stand-in) for roles, scope, exports and insights.
* **Performance measurement** on a 30,000-invoice synthetic dataset (below).

**Executed results (real runs, 2026-11-21).** `scripts\check-all.ps1` unmodified with `REQUIRE_DB_TESTS=1`: **exit 0, "All checks passed."** Backend ruff, format
and mypy clean; backend pytest **1,249 passed** (1,130 before Phase 10; 119 new in `test_reports_*`); frontend typecheck, lint, format clean; Vitest
**283 passed** (28 new); production build clean; mocked browser tests **10 passed**; secret scans clean. The **live browser suite** on the real local stack
(real Chromium, FastAPI, PostgreSQL with forced RLS): **104 passed** (10 new, in `e2e-live/reports.spec.ts`). Performance (synthetic 30,000-invoice dataset): most
reports 0.4–4.5 s for a year as an Owner, the slowest (outstanding receivables) about 5 s; one month of invoices aggregates in 0.068 s with the UTC-range
optimisation against 1.42 s without it and 0.024 s without row-level security (the policy dominates the cost). **These are automated results. The owner's
manual testing has not been done.**

**Not done:** manual testing by the owner; any run against a hosted database; a real-data load test.

---

## L. Known limitations (actual)

* **The margin is an estimate.** Stock cost covers only costed products (a goods-receipt cost is read as price per entered unit — to be confirmed); employer-side payroll costs, shared overhead, GST payable/input credit, gateway fees and unapproved items are not included.
* **Refund GST is an estimate** (±0.01 per refund). GST figures are not a GST return.
* **Branches without a time zone are excluded** and flagged — never guessed.
* **A later cancellation changes past months** (cancelled invoices are excluded from every period); a separate report lists cancellations by cancellation date.
* **Review populations differ by design:** managers see all non-withdrawn, non-rejected reviews; staff see their own published ones. Ratings are hidden below five reviews.
* **Attendance rate** exists only for staff with a schedule. **Retention** for recent periods is incomplete.
* **Performance.** Row-level security calls a function per row, which dominates cost. Report queries are tuned (UTC range before the policy), yet outstanding receivables must read the whole invoice and payment history, so that report is the slowest (about 5 s at 30,000 invoices on the test machine). Rewriting the existing policies would be much faster but changes reviewed security and needs the owner's approval.
* **No named customer lists, no XLSX, no insights notifications** (owner decisions).
* The migration `0013` has never run on a hosted database; the whole phase is **uncommitted** and awaits the owner's review.

---

## M. Coordinator presentation preparation

### M1. Five-minute explanation script

> "Phase 10 turns the salon's raw records into trustworthy business reports. Before, we could list invoices and appointments; now the
> owner can ask *how much did we earn, collect and spend, how are the branches and staff doing, are customers happy* and get an answer
> that says how it was calculated.
>
> Three ideas make it trustworthy. **One:** every number comes from the record that is the source of truth — invoice lines for sales,
> the payment ledger for money, appointment history for visits. We never approximate. **Two:** money has distinct meanings —
> *billed, collected, refunded, outstanding* — and the system keeps them apart, so partial payments and refunds are never double
> counted. Profit-like figures are labelled *Operating margin (management estimate)* with a panel listing what is missing.
> **Three:** security is in layers. The API checks permissions and narrows the branches; PostgreSQL row-level security independently
> filters every row. A manager of one branch can never see another, a staff member sees only counts about their own work, and the front
> desk sees no reports.
>
> There are screens with accessible charts, CSV and PDF exports that always match the screen, an audit trail, and a small rule-based
> insights engine that is off until the owner sets thresholds and never acts by itself. It is covered by automated tests — including
> hand-calculated financial fixtures and database-level isolation tests. What remains is the owner's manual acceptance testing."

### M2. Ten-minute technical walkthrough

1. (1 min) Problem and decisions: owner decisions D1–D27 turned into rules (open `PHASE10_DESIGN.md` §1).
2. (2 min) Architecture diagram (section B) and the request trace (section C).
3. (2 min) Money model: show the worked examples (section F) and the reconciliation test against the billing summary.
4. (2 min) Security: scope intersection, RLS, the single `SECURITY DEFINER` function, staff privacy (section G).
5. (1 min) Frontend: permission-driven navigation, shared components, accessible charts with tables.
6. (1 min) Exports and CSV injection; audit.
7. (1 min) Tests, performance numbers, limitations and what is still open.

### M3. Suggested live demonstration sequence

1. Sign in as **Owner** → Reports overview (headline figures per family) → **Financial → Summary**: point at *Billed ex-GST*, *Collected*, *Outstanding*; open "How this is calculated"; show the chart and its table.
2. **Operating margin** tab: the exact label, the **Estimate** badge and the completeness panel.
3. Change the period (last 30 days) and tick *Compare with the previous period*.
4. **Staff performance**: alphabetical, no ranking, an **Unassigned** row, ratings hidden under five reviews.
5. Sign in as a **Branch Manager**: branch filter lists only their branch; try the other branch's id in the API → 403.
6. Sign in as **Accountant**: financial and inventory only; staff performance → "no access".
7. Sign in as **Front desk**: no reports at all. Sign in as **Staff**: only *My performance* (counts, no money).
8. Back as Owner: **Download CSV** and **PDF**; open the CSV (header block, numbers, definitions).
9. **Insights**: all rules off → set a threshold and save → show an insight with its evidence.

### M4. Twenty likely coordinator questions

1. **What is new in Phase 10?** Reports in six families, a personal report, insights, charts, CSV/PDF export, one migration.
2. **Why not just add up the appointment prices?** Appointments have no price; invoices and the payment ledger are the source of truth.
3. **What is the difference between billed and collected?** Billed = invoices issued; collected = payments received minus refunds. A customer can owe money (outstanding).
4. **How do you avoid counting a partial payment twice?** Each payment is one ledger row; totals sum rows once; a reconciliation test compares with the billing module.
5. **Why is revenue shown without GST?** GST is collected for the government; the owner decided headline revenue is net billed excluding GST, with GST-inclusive and collected figures beside it.
6. **How are refunds treated?** As reversals of revenue; GST on a refund is an estimate (pro rata), clearly labelled.
7. **What is the "Operating margin (management estimate)"?** Net revenue minus stock cost, payroll cost and operating expenses, with a panel of what is missing. It is not audited profit.
8. **Why is stock value "partial"?** Only products with a purchase cost can be valued; others are listed as uncosted, never valued at zero.
9. **How do you handle branches in different time zones?** Each invoice/appointment date is read in its branch's time zone; a branch without a zone is excluded and flagged.
10. **Who can see what?** Owner all; Manager their branches; Accountant financial/inventory; Staff only their own counts; Front desk and customers nothing.
11. **Can a manager see another branch by changing the URL?** No: the API narrows to permitted branches (403 otherwise) and the database independently filters rows.
12. **Can staff see their own revenue or salary?** No; the personal page shows counts, attendance, leave and published reviews only.
13. **Is there a leaderboard or performance score?** No; staff are listed alphabetically with context notes. This is an owner decision.
14. **How are exports kept consistent with the screen?** Both use the same registry entry and dataset function.
15. **What stops spreadsheet formula injection?** `csv_safe` prefixes dangerous text cells; numbers stay numeric.
16. **Is anything logged?** Yes: financial and staff report views and every export, with ids and counts only.
17. **Is this AI?** No. Fixed rules over the same metrics, off until the Owner sets thresholds, no notifications or actions.
18. **How fast is it?** Measured on 30,000 invoices: most reports 0.4–4.5 s for a year as an Owner; a one-month window is much faster; outstanding receivables is the slowest (~5 s) — see the performance numbers.
19. **What was not done?** Manual testing, hosted deployment, XLSX and named customer lists (out of scope by decision).
20. **What do you need from the owner?** Manual acceptance, confirmation of the stock-cost reading, and approval before any commit or push.

### M5. Five challenging technical questions

1. **"RLS calls a function per row. How can reports be fast and still secure?"** RLS cost is real (25 ms without vs 1.4 s with RLS for a month's aggregation over 30,000 invoices). Without touching policies, the reports add a plain UTC range on the indexed timestamp column; the planner applies it *before* the policy, so only rows near the period pay for it (68 ms). The remaining slow report (outstanding, which needs the whole history) is documented. A bigger win would be rewriting policies to use an uncorrelated "permitted branches" subquery, but that changes reviewed security and was not done without approval. We did not use a service role or a SECURITY DEFINER aggregate because that would bypass the very isolation being protected.
2. **"Why is a SECURITY DEFINER function acceptable here?"** It is needed because staff lack invoice read access. It is kept minimal: no staff-id parameter, own row only, four non-sensitive columns, fixed `search_path`, executable only by the application role, and tested at SQL level against every other persona and another organization.
3. **"How do you prove the payroll cost formula?"** By reading the code (`payroll_calc.calculate`, `payroll_service` totals and `add_adjustment`): run totals are set at generation and do not change when a post-finalization adjustment is added, so `net_total + advance_recovery_total` is wrong whenever an adjustment exists. A test builds a run with a half day, unpaid leave, an advance recovery and positive and negative adjustments and asserts the line-level cost, the difference from the run totals, and that a draft run adds nothing.
4. **"What happens to history if an invoice is cancelled later?"** Cancelled invoices are excluded from billed in every period (owner decision), so past months can change; a separate report lists cancellations by cancellation date, and refunds of later-cancelled invoices are shown in cash but not deducted from revenue twice.
5. **"How do you avoid timezone bugs in 'today' and month boundaries?"** Dates are business dates read per branch with `AT TIME ZONE branch.timezone`; a branch with no zone is excluded rather than guessed; a test places an invoice at 23:45 UTC that is the next local day in Kolkata and checks it lands in the right month.

### M6. Glossary

* **RBAC** role-based access control. **RLS** row-level security: the database filters rows per user. **FORCE RLS** applies RLS even to the table owner.
* **SECURITY DEFINER** a function that runs with its creator's privileges. **search_path** the schemas a function looks in; fixing it prevents hijacking.
* **Ledger** an append-only record of events (payments, stock movements). **Idempotency key** a unique token making a retried request harmless.
* **GST-inclusive / ex-GST** price including tax / the taxable value without tax. **Accrual vs cash** counted when earned vs when money moves.
* **Right-censored** not enough time has passed to know the outcome (recent retention cohorts). **Completeness panel** the list of what a figure leaves out.
* **Aggregate** a number summarizing many rows. **Envelope** the common response structure of every report. **Registry** the table mapping each report to its function and permissions.
* **Formula injection** a spreadsheet executing text that starts with `=`. **Migration** a versioned database change (Alembic).

### M7. What the developer should personally understand before presenting

* The four money concepts (billed, collected, refunded, outstanding) and why outstanding = total − payments still holds when refunds reverse revenue.
* Why payroll cost is line-level (adjustments) and why advance recovery is not a cost.
* The two security layers and why the staff helper is safe; what RLS does for a manager.
* How the period and time zone are handled (branch-local business date; excluded branches).
* How an export is generated from the same envelope, and what `csv_safe` does.
* The insight rule logic (both thresholds + minimum samples; off by default).
* The performance story (RLS per-row cost, the UTC-range optimisation, what remains slow and why).
* What is *not* done and what still needs the owner (manual testing, stock-cost reading, approval to commit).

## Finalization addendum (2026-11-21)

* **Date basis fixed.** Mapping effective dates, usage service dates and the "not in the future" check of goods receipts and manual stock movements now use the branch's local date (a branch without a time zone uses the UTC date; nothing is assumed). Before, a mapping or receipt made between 00:00 and 05:30 in India could be refused. Metric formulas are unchanged.
* **Stock cost is still an assumption:** a goods-receipt unit cost is read as the price per entered unit (2 kg at 400 = 800). Open owner decision P10-02; no history was revalued. Tests pin the current reading for g, kg, ml, l, piece and kit.
* **Receivables is about twice as fast** (one pass instead of two); the remaining cost is the row-level-security policy, which was not changed.
* Final automated results: 1,275 backend tests, 283 frontend tests, 10 mocked and 104 live browser tests, all passing in the normal time zone. Manual acceptance: `PHASE_10_MANUAL_ACCEPTANCE_CHECKLIST.md` (blank, for the owner).

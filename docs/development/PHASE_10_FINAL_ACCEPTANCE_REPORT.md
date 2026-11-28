# Phase 10 final acceptance report — reports, business intelligence, staff performance and insights

Date: 2026-11-21 · Branch `main`, HEAD `9af66e7` (Phase 9) · Phase 10 is **uncommitted** (nothing was staged, committed,
amended, pushed or deployed). Nothing was run against a hosted system. No secret was read, printed or stored; `.env`
files and credentials were not touched. Migrations 0001–0012 are unchanged (`git diff HEAD -- backend/alembic/versions` shows
no modified file; the only migration change is the new file `2026_11_28_1000-0013_reports.py`).

**Overall: automated acceptance PASSED locally (all stages COMPLETE as defined below); manual acceptance by the owner is
DEFERRED (owner closed Phase 10 locally on 2026-11-22 and will revisit live acceptance later; items 1 and 2 are the only formal PASS; see `PHASE_10_COMPLETION_REPORT.md`); one owner decision (stock-cost unit, P10-02) is open. See section K for the finalization and the single final status.** Phase 11 has not been started.

Design and decisions: `docs/architecture/PHASE10_DESIGN.md` (D1–D27, Q1–Q7), discovery `PHASE_10_DISCOVERY.md`, metric catalogue
`PHASE_10_METRIC_CATALOGUE.md` (generated from the code), study material `PHASE_10_COORDINATOR_BRIEFING.md`.

## A. Stage status (honest statuses)

| Stage | Status | Evidence |
|---|---|---|
| 10.1 Foundation (periods, scope, catalogue, schemas, migration 0013, own-data helper, registry, synthetic data, RLS measurement) | **COMPLETE** | `test_reports_migration.py` (9), scope/period/catalogue tests, authz registry (29 routes), `test_reports_performance.py` (3) |
| 10.2 Financial reporting | **COMPLETE** | `test_reports_financial.py` (16) incl. reconciliation with the billing summary; `test_reports_margin.py` (7) incl. the payroll-formula proof |
| 10.3 Appointments and customers | **COMPLETE** | `test_reports_appointments.py` (11) |
| 10.4 Inventory reporting | **COMPLETE** | `test_reports_inventory.py` (6) |
| 10.5 Staff and customer experience (incl. personal page) | **COMPLETE** | `test_reports_staff.py` (18) incl. SQL-level tests of the `SECURITY DEFINER` helper |
| 10.6 Frontend screens | **COMPLETE** (automated; manual NOT TESTED) | `src/pages/reports.test.tsx` (28), live browser spec (10) |
| 10.7 CSV and PDF exports (+ the approved `expenses_csv` security fix) | **COMPLETE** | `test_reports_export.py` (36) |
| 10.8 Deterministic insights | **COMPLETE** | `test_reports_insights.py` (13) |
| 10.9 Hardening and final acceptance | **COMPLETE** with the caveats in sections G and H | full check, live suite, performance record |

## B. What was implemented

* **Backend:** package `backend/app/services/reporting/` — `periods`, `scope`, `catalogue` (78 metrics), `common` (SQL plumbing, Decimal
  formatting), `financial`, `appointments`, `customers`, `inventory`, `stockcost`, `staff`, `experience`, `insights`, `export`,
  `audit`, `registry`; `app/schemas/reports.py`; `app/api/v1/endpoints/reports.py` (29 routes); `app/models/reports.py`;
  `app/services/csv_safety.py` (shared `csv_safe`); the one change to existing service code is `expense_service.expenses_csv`
  (text cells through `csv_safe`; permission, filters, columns and output structure unchanged).
* **Database:** migration `0013_reports` — six permissions, one narrow `SECURITY DEFINER` function (`own_service_counts`), one
  settings table (`report_insight_settings`, forced RLS). 88 tables. No index added (see section F).
* **Frontend:** `components/reports/` (`PeriodPicker`, `ReportBranchFilter`, `ExportButtons`, `MetricCard`, `MetricInfo`, `DataTable`,
  `CompletenessBanner`, `ChartFigure`, hand-written SVG `BarChart`, `LineChart`, `StackedBar`, `Sparkline`, `ReportView`/`ReportSection`),
  pages `FamilyPages` (Financial, Appointments, Customers, Inventory, Staff, Experience), `ReportsOverviewPage`, `MyPerformancePage`,
  `InsightsPage`, route-level lazy loading (`routes/reportPages.tsx`), `useRpt` typed strings (`en.reports.ts`), typed service and
  types. No new dependency.
* **Report catalogue (22 report endpoints):** financial summary / payments / receivables / revenue by service / GST / cancellations /
  operating margin; appointments summary / peak times / exceptions; customers summary / retention / membership; inventory summary /
  consumption / wastage / reorder; staff performance / trends; experience summary / complaints / trends; plus `me/performance`,
  `insights`, `insights/settings` (GET, PUT), `scope/{report}`, and `{report}/export.csv|pdf`.

## C. Permissions added (6, none removed)

`report.operations`, `report.staff`, `report.read_own`, `report.export`, `report.insights`, `report.configure`. Owner: all six · Manager:
operations, staff, read_own, export, insights (read_own is included so a delegated manager can still grant Staff) · Accountant: export ·
Staff: read_own · Front desk, Receptionist, Customer: none. Existing `report.financial`, `inventory.report`, `expense.read`,
`payroll.read`, `review.read`, `complaint.read` are reused. Golden role bundles changed by **additions only**.

## D. Security verification (the 18 rules of the brief)

| Rule | Evidence |
|---|---|
| Restricted application role only; no service role, no RLS bypass; no management `SECURITY DEFINER` | every report test runs through the real API session; `test_0013_...` proves `own_service_counts` is the only definer function of the migration |
| Only the staff-own helper is `SECURITY DEFINER`: fixed `search_path`, no staff-id parameter, aggregates only | `test_own_service_counts_*` (restricted-role SQL tests against 6 other personas and another organization; catalogue test of search_path, PUBLIC and output columns) |
| Branch filters intersect the permitted scope; forbidden branch is 403 | financial/appointments/staff/inventory/insights tests; `test_a_requested_branch_list_only_narrows...` |
| Every report route is classified in the authz registry | `test_authz_registry.py` (29 entries added by hand; goldens additions only) |
| Exports need the screen permission **and** `report.export`; accountant cannot export staff/operations reports | `test_exports_need_the_report_permission_and_report_export` |
| Financial and staff views, and every export, are audited; audit metadata holds no data | `test_views_and_exports_are_audited_without_any_report_data` |
| No individual salary or payroll line in staff reports/exports; no customer names or phones; no review or complaint text | privacy tests in `test_reports_staff.py`, `test_reports_export.py`, `test_reports_appointments.py` (forbidden strings searched in every response and export) |
| Staff do not see their own attributed revenue; the personal report is own-data only | `test_my_performance_is_the_callers_own_activity_only`, `test_my_service_counts_..._carry_no_amounts`; live spec |
| No hidden access through URLs, query parameters or direct API calls | frontend guards test + API 403 tests (staff, front desk, customer, other organization) + live spec |
| Decimal/numeric only for money | `test_sql_aggregation_sources_contain_no_float_arithmetic`, string money in schemas |
| No silent defaulting of policy values; insights off until configured | `test_every_rule_is_disabled_until_the_owner_sets_thresholds`; DB CHECK |
| No unnecessary dependencies; no historical migration edited | `package.json`/`pyproject.toml` dependency lists unchanged (the only `pyproject.toml` change is a ruff per-file ignore, section G); `git diff HEAD -- backend/alembic/versions` empty |

## E. Tests executed (exact results)

All commands from `d:\SalonOS`; every number below was produced by a real run in this session.

| Check | Result |
|---|---|
| `scripts\check-all.ps1` (unmodified, `REQUIRE_DB_TESTS=1`, process zone `TZ=UTC` as in CI; see section G finding 3): secret scan, backend ruff / format / mypy, backend pytest, frontend typecheck / oxlint / prettier / Vitest / production build / mocked browser tests / build credential scan | **exit 0, "All checks passed."** (12 min 24 s) |
| Secret scan (files that would be committed) and build credential scan | clean ("No credentials detected") |
| Backend ruff lint, ruff format, mypy (strict, 236 source files) | clean |
| Backend pytest (before the finalization; see K4 for the final 1,275) | **1,249 passed**, 0 failed, 0 skipped (1,130 before Phase 10, +119 new) |
| Frontend typecheck (`tsc -b`) | clean |
| Frontend lint (oxlint) | 0 errors; 2 warnings that exist in code from earlier phases (`ui/button.tsx`, `ui/badge.tsx`); none in Phase 10 files |
| Frontend format check (prettier) | all matched files formatted |
| Frontend Vitest | **283 passed of 283** (255 before, +28 new) |
| Frontend production build | clean; the report screens are separate lazy chunks (about 30 kB in total), the main bundle is unchanged apart from the strings |
| Mocked browser tests (Playwright, stubbed API) | 10 passed of 10 |
| **Live browser suite on the real local stack** (real Chromium, FastAPI, PostgreSQL with forced RLS and the 0013 function; only the identity provider is a stand-in); desktop 74 + mobile 30 | **104 passed** (94 before, +10 new), exit 0; server process zone UTC (section G finding 3); run on the final code |
| Migration 0013 upgrade, additive proof, downgrade refusal with saved thresholds, clean downgrade, re-upgrade | pass (`test_reports_migration.py`) |
| Model / migration parity (`test_models_match_the_migration`) | pass |
| Authorization registry and role goldens | pass (29 routes added by hand; bundles and matrix changed by additions only) |

New tests: backend 119 (`test_reports_*`: financial 16, margin 7, appointments 11, inventory 6, staff 18, export 36, insights 13, migration 9, performance 3),
frontend 28, live 10. Existing tests were **adjusted only for counts, revision pins and permission-set expectations that the approved
additions legitimately change** (nothing weakened, skipped or deleted): `test_feedback_migration.py` pins revision 0012;
`test_phase7_migration.py` (+6 permissions); `test_schema_constraints.py` (Owner permissions 97 → 103); `test_rls_isolation.py` and
`verify_rls.sql` (87 → 88 tables); `test_billing_security.py` (Accountant also holds `report.export`; Staff also holds `report.read_own`
and nothing else of the billing/report family); `tests/authz/*.json` goldens (additions only).

## F. Performance (synthetic dataset; measured, not promised)

Dataset: 30,000 invoices (+ lines and payments), 30,000 appointments, 2,000 customers, 20 staff, two branches, spread over 700
days, built by `tests/test_reports_performance.py` (the rows are removed again afterwards). Test machine: a Windows laptop with the embedded
PostgreSQL used by the test-suite. Period = last 365 days.

| Report | Owner | Branch manager |
|---|---|---|
| financial summary | 4.45 s | 1.83 s |
| revenue by service | 3.00 s | 1.38 s |
| payments by method | 0.64 s | 0.31 s |
| receivables and ageing | 5.17 s | 2.43 s |
| GST | 2.10 s | 0.99 s |
| cancellations | 0.04 s | 0.04 s |
| operating margin | 1.40 s | 0.65 s |
| appointments summary | 1.25 s | 0.53 s |
| peak times / exceptions | 0.52 s / 0.02 s | 0.31 s / 0.02 s |
| customers summary / retention / membership | 3.08 s / 0.78 s / 1.51 s | 1.50 s / 0.42 s / 0.70 s |
| staff performance / trends | 2.03 s / 1.49 s | 1.02 s / 0.71 s |
| experience summary | 0.41 s | 0.21 s |

Shorter periods: 31 days — staff performance 0.33 s, appointments 0.13 s, customers 1.00 s, financial summary 3.07 s; 1 day — staff 0.12 s,
appointments 0.03 s, customers 0.81 s, financial summary 2.61 s. **Receivables and the summary's outstanding figure stay at about 2.6–5.2 s
whatever the period**, because outstanding is a point-in-time balance that must read the whole invoice and payment history.

**RLS overhead (the main finding).** One month's invoice aggregation: **0.024 s as superuser (no RLS)**, **1.42 s as the owner with RLS and the
local-date predicate only**, **0.068 s with RLS plus a plain UTC range on the indexed timestamp** (manager: 0.160 s). Row-level security calls
a helper function per row, and only leakproof plain comparisons run before it; the reports therefore add `col >= :t1 AND col < :t2` before the
exact local-date predicate. The plan then uses the existing `invoices (org, branch, issued_at)` index. **No index was added**: the
measurements showed no missing index, so migration 0013 contains none.

**Slow queries and what was not done.** The slowest reports are receivables and the financial summary (outstanding). Faster results
would need the existing row policies rewritten to use an uncorrelated "permitted branches" subquery (an estimated 20–50× gain); that changes
reviewed security and a historical migration's policies, so it was **not** done and needs the owner's approval. No cache, materialized view,
summary table or background job was added (none was justified by a defect; the measured cost is the policy, not the aggregation).

## G. Findings, deviations and defects (nothing hidden)

1. **The discovery's payroll formula was wrong** (`net_total + advance_recovery_total` omits post-finalization adjustments). Caught in Stage 10.0,
   replaced by the line-level formula and proved by a test before any code was written (`PHASE10_DESIGN.md` §2.1).
2. **Existing `expenses_csv` was vulnerable to spreadsheet formula injection.** Fixed as approved (shared `csv_safe`, text cells only; amounts and
   dates unchanged); regression tests cover `=`, `+`, `-`, `@`, leading spaces, tab, CR, LF, full-width look-alikes and a negative amount.
3. **Pre-existing defect, found by Phase 10, FIXED in the finalization (section K1).** Mapping `effective_from` used the server-local date and the usage queue used UTC; the live test `flow.spec.ts` test 4 and about 18 inventory tests failed at night in India. The earlier `TZ=UTC0` workaround is **no longer used**; all final runs use the normal machine time zone.
4. **A real UI defect found by the live run and fixed:** after saving an insight rule the reload replaced the form by a skeleton and the "Saved."
   confirmation disappeared (the same class as Phase 9). Fixed with the existing `useKept` approach; covered by a unit test and the live spec.
5. **Backend suite time:** an earlier run took 37 minutes because the 30,000-row performance dataset stayed in the shared test database; the fixture now
   deletes it.
6. **Configuration change:** `backend/pyproject.toml` gets a ruff per-file ignore `S608` for `app/services/reporting/*.py` (SQL is assembled only from module
   constants; every value is a bound parameter) — the same exemption the tests already have. The live-stack seed (`scripts/live_stack.py`) gains a staff record
   linked to the live staff login so "My performance" has something to show.
7. **Design deviations:** one extra route (`scope/{report}`, branches a report can cover); the UTC-range optimisation; margin shown only where the caller
   holds `report.financial`, `expense.read` and `payroll.read`, stock cost only where `inventory.report` is also held (`PHASE10_DESIGN.md` §12).

## H. Known limitations and open items

* **Stock cost reading (OWNER DECISION P10-02 OPEN, section K2):** a goods-receipt `unit_cost` is read as the price **per entered unit** (line cost = quantity × cost).
  Stock without a costed receipt (opening stock, adjustments) is uncosted and listed as such, never valued at zero.
* The margin is an **estimate** (uncosted stock, employer-side payroll costs, shared overhead, GST payable and input credit, gateway fees, unapproved expenses
  and unfinalized payroll are not included); refund GST is an estimate; GST figures are not a GST return.
* Cancelled invoices disappear from every historical period (owner decision); a separate report lists them by cancellation date.
* Branches without a time zone are excluded and flagged; attendance rate needs a schedule; recent retention periods are incomplete; staff rating averages are
  hidden below five reviews; management and staff see different review populations (labelled).
* P10-01 (targets) and P7 policy values (expiry-alert window, reorder quantities) remain open, so none is shown.
* Migration 0013 and the report queries have never run on a hosted database. Hosted performance is unknown.
* Receivables / outstanding performance (section F).

## I. What still needs manual testing (NOT TESTED by automation)

Visual design on real phones and a large monitor, print quality of the PDF, spreadsheet behaviour of the CSV in Excel/Sheets, screen-reader
reading of the charts (structure and text equivalents are tested, the actual experience is not), real-data plausibility of the numbers, and the
owner's reaction to wording.

**Suggested manual sequence for the owner**

1. Sign in as **Owner** → *Reports*: check the headline cards load for this month. Open *Financial reports → Summary*; compare *Net billed ex-GST*, *Collected*
   and *Outstanding* with a few invoices you know; open "How this is calculated".
2. *Operating margin*: confirm the label, the **Estimate** badge, and read the completeness panel.
3. Change the period (last 30 days, custom dates; try end before start; try 3 years), and tick *Compare with the previous period*.
4. *Payments*, *Receivables* (ageing), *By service*, *GST*, *Cancellations*: check each against known data.
5. *Appointments*, *Customers*, *Inventory*, *Staff performance* (no ranking; an Unassigned row), *Customer experience*.
6. Download **CSV** and **PDF** from a report; open the CSV in Excel; check numbers equal the screen and no customer names appear.
7. *Insights*: all rules off; set one threshold; save; check "Saved." stays; view the evidence.
8. Sign in as a **Branch Manager** (one branch): only that branch in the filter; try the other branch's data through the filter.
9. Sign in as the **Accountant**: financial and inventory only; try *Staff performance* (should refuse).
10. Sign in as **Front desk** and as a **Customer**: no reports. Sign in as **Staff**: only *My performance*, counts only.
11. Check a branch **without a time zone** is listed as excluded, not guessed.

## J. Git state (updated by the finalization, 2026-11-21)

HEAD is still `9af66e7c97cd9b26ac1a2c7ae70de487f783c1d2` (Phase 9) on `main`; Phase 8 `d58f4bb` and Phase 9 are intact (not amended or rewritten). The working tree holds
**uncommitted changes only**: 33 modified tracked files and 35 untracked paths (68 entries). Nothing is staged. **No commit, amend, rebase, push, deployment,
hosted migration, hosted-database access or secret inspection occurred.** Historical migrations 0001-0012 are unmodified; 0013 is additive (one table, permission rows, one function).

## K. Finalization (2026-11-21)

### K1. Timezone defect: root cause and fix
* **Root cause:** `mapping_service` defaulted a mapping's `effective_from` to the server-local `date.today()`, while `consumption_service` resolved a visit's service date in UTC. In India between 00:00 and 05:30 the dates differ, so a mapping created "today" did not apply to a visit completed the same Indian day ("No approved mapping"). The same UTC-versus-local mismatch made goods receipts and stock movements dated "today" be refused as "in the future" in that window.
* **Fix:** new `app/services/business_date.py`, one rule: the branch's local date (`branches.timezone`); a branch without a valid zone uses the UTC date (as payroll does; nothing is assumed); an organization-wide mapping uses the earliest local date among branches that have a zone (UTC if none). It is used for the mapping default and the mapping resolution date, for the service date of appointment and invoice usage, and for the "not in the future" guard of goods receipts and manual stock movements (`inventory_service._occurred`, `receive_goods`). Explicit dates are never altered; stored historical values are untouched; other uses of the UTC date in inventory (order dates, expiry windows, imports) were deliberately left unchanged.
* **Tests:** `tests/test_business_date.py` (14): fixed clocks at 00:15, 05:29 and 05:30 IST, same-day mapping and completion, organization-wide mapping, future-effective, past-effective, ended mapping, Los Angeles and no-zone branches, explicit dates. **Against the old code (HEAD versions of the two services) 6 of the 14 fail; with the fix all 14 pass.** `test_mapping_api.py` had one assertion on the old server-local default; it now states the UTC default for a branch with no zone (an approved expectation change, not a weakening).
* **Environment:** all runs after the fix used the normal Windows time zone (India), no `TZ` override.

### K2. Stock-cost interpretation (goods_receipt_lines.unit_cost)
* **Evidence:** a receipt line stores the entered `quantity` and `unit`, the converted `base_quantity` and a single `unit_cost`. Nothing in the schema, API, form label ("Unit cost (optional)"), design notes or owner decisions says whether the number is per entered unit, per base unit or a line total. The reports read it as the price per entered unit (line cost = quantity x unit_cost; cost per base unit = sum of line costs / sum of base quantities).
* **Tests:** `tests/test_stock_cost_units.py` (10) pins that reading for g, kg, ml, l, piece and kit, mixed units, uncosted and partial coverage, and rejection of incompatible units. They record the current behaviour; they do not settle the question.
* **Decision needed (P10-02, OWNER):** "When a supplier price is typed next to a quantity and unit (for example 2 kg at 400), is 400 the price per kg (per entered unit), per gram (per base unit), or the total for the line?" Until answered, history is **not** revalued, and the interpretation stays a labelled assumption. Impact: stock value and operating margin for products received in kg or l (identical results for g, ml, piece, kit).

* **Update 2026-11-22 (delegated decision D1):** the working decision is that a typed unit cost is the cost of ONE selected entered unit (the reading the reports already used). The stock forms now say so ("Unit cost per kg", with an example), and no history was revalued. Client confirmation is still recommended; see `PHASE_10_DECISION_LOG.md`.

### K3. Performance investigation (EXPLAIN ANALYZE, synthetic 30,000 invoices)
* **Where the time goes:** the receivables query takes **86-89 ms as superuser and 2.5-2.6 s as the owner under RLS (about 30x)**. Under RLS all 29,400 invoice rows and 25,200 payment rows are read and each passes the per-row policy function; the aggregation itself is cheap. The financial summary's outstanding figure pays this once; the receivables report paid it **twice** (totals, then ageing).
* **Safe improvement applied:** receivables now runs one query and derives the per-branch totals from the ageing buckets. No policy, permission or SQL-security change. Guarded by `test_receivables_reads_the_invoices_once_and_totals_equal_the_ageing`; `test_explain_analyze_of_the_receivables_query_under_row_level_security` records the plan numbers.
* **Before / after (owner, 365-day period; manager in brackets):** receivables **5.09 s -> 2.52 s** (2.37 -> 1.22 s); 31-day period 5.19 -> 2.57 s; 1-day period 5.21 -> 2.66 s. Financial summary unchanged (4.38 s; one pass). Other reports unchanged.
* **Not done (needs owner approval):** rewriting the row policies to use an uncorrelated permitted-branches subquery, which would remove most of the remaining cost. No cache, materialized view, definer function or bypass was added.

### K4. Automated verification (exact commands and results)
Environment: Windows 11, normal local time zone (India), embedded local PostgreSQL, `REQUIRE_DB_TESTS=1`, no hosted system.
* `.\scripts\check-all.ps1` (unmodified, no `TZ` override): secret scan clean; ruff lint "All checks passed!"; ruff format (240 files) clean; strict mypy (239 files) clean; **backend pytest 1,275 passed (11 min 47 s)**; frontend typecheck, oxlint, prettier clean; **Vitest 283 passed (17 files)**; production build; mocked browser tests 10 passed; build credential scan clean; "All checks passed.", exit 0.
* The 1,275 backend tests include migration 0013 up/down, model/migration parity, RLS isolation and restricted-role SQL tests, the authz registry and role matrix (all new routes registered), report permission matrix, cross-branch isolation, staff own-data, CSV formula-injection regression, export permission and audit tests.
* **Live browser suite** against the real local stack (`live_stack.py`, desktop and mobile projects): **104 passed (1.1 min), exit 0**, including `flow.spec.ts` test 4, **without** the earlier `TZ=UTC0` workaround.
* Backend test count history: 1,249 (before) -> 1,275 (+14 business date, +10 stock cost units, +2 performance/regression).

### K5. Final security and code review
Reviewed the full diff (33 tracked files, plus the new files). Findings: no debug code, credentials or test-only shortcuts in application code; reports contain no customer names, phones, review or complaint text or salary (staff names appear only on the management staff report); staff see only their own counts; migration 0013 is additive and reversible; all 29 new routes are in `route_registry.json`; changed test expectations are the approved permission additions (Accountant gets `report.export`; Staff `report.read_own`), counts and pins, and the one date assertion in K1; no feature was deleted; no historical migration was edited; no RLS policy was changed. The finalization adds small service edits (K1, K3) and no permission change. One deliberate reach beyond the brief, called out for the owner: the receipt and manual-movement "not in the future" guards now use the branch date (K1), because the same defect made those tests fail and would refuse real receipts at night.

### K6. Status separation
| Category | Items |
|---|---|
| Completed and verified (automated) | Stages 10.1-10.9; timezone fix and tests; stock-cost reading pinned by tests; receivables single-pass optimisation; full check-all; live suite (104); security tests |
| Completed but manually untested | All screens, PDF/print, CSV in a spreadsheet, screen-reader use, phone layouts: see `PHASE_10_MANUAL_ACCEPTANCE_CHECKLIST.md` (blank, 24 items + 2) |
| Pending owner decision | P10-02 stock-cost unit; P10-01 KPI targets; approval to rewrite RLS policies for performance; P7 expiry window and reorder quantities; commit approval |
| Not implemented by design | Targets, SLA timers, cached or materialized report tables, background jobs, stock revaluation, KPI ranking of staff |
| Blocked by external or hosted environment | Hosted migration 0013 and hosted performance (never run); credential rotation and repository privacy checks before any push |

### K7. Remaining actions before commit
1. Owner performs the manual checklist and records results.
2. Owner answers P10-02 (or accepts the assumption in writing) and decides on the RLS-policy rewrite (separate phase).
3. Owner gives explicit approval to commit Phase 10 (one commit). Do not push before credential rotation and repository privacy are confirmed.

### K8. Final status
**READY FOR OWNER ACCEPTANCE** — all automated evidence passes in the normal time zone. This is not a claim of production readiness; manual acceptance and P10-02 remain with the owner, and nothing has run on a hosted system.

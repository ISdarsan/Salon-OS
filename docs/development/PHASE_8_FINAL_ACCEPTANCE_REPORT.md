# Phase 8 Final Acceptance Report: Payroll, Advances, Expenses and Front Desk

> **Update (final policy reconciliation, migration 0011):** the six owner decisions on half days, unpaid leave, the Receptionist, receipts, individual payroll payments and discount/refund limits are applied; see section H. Figures in D and F below are the updated ones.
>
> **Status: implemented and verified locally; NOT committed, NOT pushed, NOT deployed.** Branch `main`, HEAD `19df399`. No hosted Supabase or hosted database was contacted; credentials were not touched; only local and disposable databases with synthetic data were used. Design reference: [../architecture/PHASE8_DESIGN.md](../architecture/PHASE8_DESIGN.md).

## A. Implementation

**Features completed:** salary structures with history; monthly payroll per branch (calculate, review, approve, reject, finalize, pay, adjust, CSV); attendance- and leave-based deductions; salary advances (request, approve, reject, pay, cancel, recovery through payroll, summary, CSV); expenses (draft, submit, approve within limits, reject, revise, pay, cancel, filters, CSV); owner-managed expense categories with the eight defaults; financial settings (payroll day, divisor, manager limit, self-approval, advance limit) with branch overrides, including branch overrides of the existing discount and refund limits; financial dashboard (expenses, payroll, advances, by branch, by category, six-month trend); the new **Receptionist (front desk)** role; employee self-service (my advances, my payslips); "unpaid" leave types.

**Backend modules:** `models/finance.py`; services `payroll_calc` (pure arithmetic), `payroll_service`, `advance_service`, `expense_service`, `finance_settings_service`, `finance_report_service`, `finance_common`; routers `endpoints/payroll.py`, `endpoints/finance.py`; schemas `schemas/finance.py`; billing integration (branch discount/refund overrides) in `billing_service.py`; `leave_types.is_paid` in the leave API.

**Frontend modules:** `pages/finance/` (Finance dashboard, Expenses with create/edit sheet, Expense categories, Payroll list, Payroll run detail, Salaries, Advances, My advances, My payslips, Financial settings), `components/finance/`, `services/financeService.ts`, `types/finance.ts`, `i18n/locales/en.finance.ts`, navigation and routes, front-desk workspace, unpaid-leave switch on the leave screen.

**Database changes:** migrations `0010_payroll_expenses` (additive) and `0011_payroll_payments` (additive; section H). 0010: ten tables, one column, nineteen permissions, role `front_desk`, nine functions, eight state/integrity triggers plus `updated_at` triggers, RLS enabled and FORCED on all ten tables, column-level UPDATE grants, no DELETE. 78 tables in total after 0011.

**API changes:** forty-two new routes (40 + 2 payment routes) (listed in the design document section 8), all classified in `backend/tests/authz/route_registry.json`; the approved access matrix gained exactly those forty routes and no existing route changed.

**Role and permission changes:** additions only (verified against the previous golden): Owner +19; Manager +12 (no salary amounts, payroll approval/finalization/payment, settings or categories); Staff +2 (own payroll, own advance requests); legacy Accountant +3 read-only; new role `front_desk` with 14 billing-desk permissions. No permission was removed from any role; no membership was converted.

## B. Business rules

| Area | Rule | Source |
|---|---|---|
| Salary policy | Monthly fixed salary; changes create a new salary from a date, history kept; finalized payroll never rewritten; no mandatory commissions or incentives; no statutory deductions | Confirmed (Phase 8 brief) |
| Attendance calculations | Paid leave no deduction; unpaid leave (calendar days) and unapproved absence deducted at monthly ÷ divisor per day; an unpaid half-day absence deducts half a daily rate; paid half-day leave deducts nothing | Confirmed (rules and final owner decisions) |
| Divisor | Days in the month (default) or 30, owner setting, snapshotted per run | Recommended default, configurable |
| Payroll cycle | Calendar month; processing day set by the Owner (organization, branch override); no hard-coded day; DRAFT → REVIEWED → APPROVED → FINALIZED → PAID, reject to draft with reason | Confirmed / configurable |
| Advance workflow | REQUESTED → APPROVED → PAID → PARTIALLY_RECOVERED → RECOVERED, REJECTED (reason), CANCELLED; recovery only of paid amounts, never more than outstanding or payable, once per payroll line; optional % limit | Confirmed / configurable limit |
| Expense categories | Eight defaults per organization, owner-editable, deactivated not deleted | Confirmed |
| Expense approval | Manager within limit (default ₹5,000, organization and branch configurable); above it Owner; no self-approval unless enabled; approval and payment separate | Confirmed default, configurable |
| Receptionist limits | Separate Owner-configurable discount and refund limits (organization, branch override); nothing hard-coded (₹1,000 not used); until a limit of that kind is configured the Receptionist cannot independently approve it; above a configured limit a manager-level override right is needed; T-52 kept | Confirmed; Owner must still enter the values |

## C. Security

* **RLS coverage:** all eleven Phase 8 tables (ten from 0010, `payroll_payments` from 0011) have RLS enabled and forced; `verify_rls.sql` check 4 and `test_rls_isolation.py` both assert **78** tables (77 after 0010, 78 after 0011; see section I). `payroll_payments` has SELECT and INSERT policies only.
* **Branch isolation:** salary, payroll, advance and expense rows are visible and writable only with the permission at their branch (tested through the API and directly as the restricted database role: managers, accountants, front desk).
* **Organization isolation:** composite foreign keys reject cross-organization references (tested: a category of another organization); other-organization callers get 403 or see nothing.
* **Permission checks:** route guard, service check at the record's branch, and database trigger per state transition; employees see only their own finalized lines and their own advances; the front desk is refused every payroll, salary, advance, expense and settings route.
* **Integrity:** finalized lines immutable (even for the database owner role through the trigger); no double payment; no over-recovery; one payroll per branch and month; one included line per employee and month; one recovery per advance and line; no DELETE for the application role.
* **Audit coverage:** every action in the brief's list is written to `audit_logs` (salary, payroll, advance, expense, category, settings and branch-settings changes, with before/after values for settings and edits). Audit metadata never contains free-text salary notes.

## D. Testing (all run locally on the final tree)

| Gate | Result |
|---|---|
| `scripts/check-all.ps1` (unmodified, `REQUIRE_DB_TESTS=1`, `-rs`), launcher exit code | **0**, "All checks passed." |
| Backend pytest (full) | **1076 passed, 0 failed, 0 skipped** (1016 before Phase 8; +35 Phase 8; +18 reconciliation; +7 security/concurrency in section I) |
| Phase 8 backend tests | `test_payroll_calc.py` 14, `test_finance_api.py` 11, `test_front_desk_role.py` 4, `test_finance_database.py` 5, `test_payroll_migration.py` 1 |
| Ruff lint, ruff format, strict mypy | clean (193 files formatted, 192 source files) |
| Frontend typecheck, oxlint (0 errors; only the 2 existing shadcn warnings), Prettier, production build | pass |
| Vitest | **233 of 233** (15 files; 17 in `finance.test.tsx`) |
| Mocked browser suite | 10 of 10 |
| Build credential scan, secret scan | clean |
| **Combined live browser suite** (one command, fresh stack with migrations 0001–0011, desktop + mobile) | **88 of 88 passed** (finance screens on both viewports; the payroll flow now also pays one employee in two payments through the screens) |
| Migration checks | 0010 and 0011 each up/down/up on scratch databases (0011 restores the 0010 definitions exactly and refuses with payments); 0009 → 0010 → 0009 → 0010 on a scratch database; earlier guard, policies, triggers and bundles unchanged; downgrade refuses with data |

Integration examples from the brief, where they are proven:
1. Advance → approve → pay → payroll → recovery → approve → finalize → pay: `test_advance_request_approval_payment_recovery_and_payroll_to_paid` (API, real database).
2. Expense within the limit → manager approves → paid → branch and owner dashboards: `test_expense_within_the_limit_is_approved_by_the_manager_paid_and_reported`, and live `finance.spec.ts` through the screens.
3. Above the limit → manager refused → owner approves → paid: `test_an_expense_above_the_limit_needs_the_owner`.
4. and 5. Front desk discount within / above the limit: `test_the_front_desk_bills_and_discounts_within_the_branch_limit` (refusal code `discount_limit_exceeded`, manager-level approval succeeds, change audited).
6. Accountant of branch A2 cannot reach branch A1 (API and database): `test_payroll_is_branch_limited_and_hidden_from_other_roles`, `test_expenses_are_branch_and_organization_limited`, `test_branch_and_organization_isolation_of_financial_rows`.

Changed existing tests (each a direct consequence of approved additions, none weakened): count assertions (78 tables after 0011, 81 owner permissions, +19 permissions in the Phase 7 migration test, verify script 78 tables); the 0009 migration test now upgrades to `0009_delegation_lifecycle` explicitly (its subject); the registry's documented member routes gained the two read-only finance routes; regenerated goldens (additions only); the live access test's role list now includes "Receptionist (front desk)". Defect found by the live run and fixed: the expenses screen offered "Approve" on the person's own expense (the server already refused it).

## E. Limitations, deferred decisions and dependencies

* P8-06 to P8-11 are resolved by the owner (section H). Still true: absences are derived from schedules at the payroll branch only; leave requests are whole-day, so a paid half-day leave is recognised through the day's `HALF_DAY` attendance record; no overtime, incentives or statutory deductions; CSV exports only.
* **Owner action:** the discount and refund limits must still be entered (Billing settings / Financial settings); until then the Receptionist cannot approve discounts or refunds on their own (managers can).
* Receipts are text references; secure file upload is a documented future enhancement.
* Payroll payment records cannot be voided or reversed (append-only); `payroll.pay` belongs to the Owner role (and custom roles), not to managers.
* Hosted integration remains deferred: credentials must be rotated before the first hosted connection; migration 0010 has never run on a hosted database (whether the owner role has `BYPASSRLS`, which the definer triggers rely on, is still to be verified there).
* No real screen reader was run.

## F. Git

* Branch `main`, HEAD `19df399` (unchanged), nothing staged or committed, nothing pushed.
* Everything is uncommitted: Phase 8 and the reconciliation (`git status` lists the files), plus `docs/development/PRE_PHASE_8_FINAL_ACCEPTANCE_REPORT.md`, which predates Phase 8.
* New migrations: `2026_11_25_1000-0010_payroll_expenses.py` and `2026_11_26_1000-0011_payroll_payments.py` (neither has run on any hosted database). Migrations 0001–0009 unchanged and 0010 untouched by the reconciliation (`git diff HEAD -- backend/alembic/versions` empty).
* No `.env`, credentials, workbooks, customer data, databases or build output in the change set; secret scan clean.

## G. Phase 8 acceptance

| Area | Result |
|---|---|
| Payroll (salaries, calculation, workflow, adjustments, exports) | PASS |
| Salary advances | PASS |
| Expenses and categories | PASS |
| Financial settings and branch overrides | PASS |
| Dashboards and reports | PASS |
| Receptionist (front desk) role | PASS |
| Security (RLS, isolation, permissions, audit) | PASS |
| Tests and quality gates | PASS |
| Hosted integration | NOT IN SCOPE (deferred; local only by instruction) |

## H. Final policy reconciliation (owner decisions applied)

| # | Decision | Implementation | Evidence |
|---|---|---|---|
| 1 | Unpaid half-day absence deducts half the daily salary; paid half-day leave deducts nothing; transparent on payslips | `payroll_calc.py` (HALF_DAY attendance = half rate unless approved paid leave covers the day); payslip, run page, CSV show half days and the deduction | `test_payroll_calc.py`, `test_payroll_payments.py::test_half_day_*`, Vitest |
| 2 | Unpaid leave in calendar days; divisor and rounding documented and consistent | rule printed on the payslip; `PHASE8_DESIGN.md` section 3 | calc tests (leap year, fixed 30, one rounding per component) |
| 3 | Receptionist creates customers and appointments within the assigned branch, nothing organization-wide, no finance rights | existing `appointment.create` bundle (no permission change); customer linked to the creator's branch; other branch refused | `test_front_desk_role.py` |
| 4 | Receipts stay text references; uploads documented as a future enhancement | no attachment code; documented | `PHASE8_DESIGN.md` section 10 |
| 5 | Individual employee payments; partly paid / paid runs; no duplicate or excessive payments; never PAID with a balance; immutability preserved; reports and dashboards integrated | migration 0011 (`payroll_payments`, `PARTIALLY_PAID`, triggers), `pay_line` and `pay` services, two routes, UI per employee | `test_payroll_payments.py` (13), `test_payroll_payments_migration.py`, Vitest (+6), live flow |
| 6 | Separate Owner-configurable discount and refund limits; no hard-coded ₹1,000; Receptionist cannot approve until configured; T-52 kept | `front_desk_only` check in `billing_service.py` (codes `discount_limit_not_configured`, `refund_limit_not_configured`); managers unchanged | `test_front_desk_role.py`, existing billing tests unchanged |

Changes to existing tests (policy-driven, none weakened): the half-day calculation test now asserts the new policy; `test_payroll_migration.py` upgrades to 0010 explicitly; table count 78 in `test_rls_isolation.py` and `verify_rls.sql`; access goldens regenerated (additions only: two routes).

## I. Final security verification (read-only review; tests added, no application or migration change)

**1. `payroll_payments` row-level security (migration 0011).** Verified from the catalog and as the restricted role `salonos_app`:

| Property | Finding | Evidence |
|---|---|---|
| RLS enabled and FORCED | yes (`relrowsecurity` and `relforcerowsecurity` both true) | `test_payroll_payments_rls_is_enabled_forced_and_grants_are_select_and_insert_only`, `test_payroll_payments_migration.py` |
| Policies | exactly SELECT and INSERT; **no UPDATE or DELETE policy** | same test (`pg_policies`) |
| SELECT | `payroll.read` at the row's branch, or the employee's own row (`fin_own_staff` + `payroll.read_own`); other branches, other employees and other organizations see nothing | `test_payment_rows_are_isolated_by_branch_organization_and_employee` (owner, manager A1, accountant A2, manager A2, both employees, front desk, other organization) |
| INSERT | `recorded_by` = caller **and** `payroll.pay` at the branch; the trigger re-checks `payroll.pay`; the other organization's owner, the employee and non-payers are refused; composite keys refuse cross-tenant combinations | `test_the_database_refuses_excess_early_foreign_and_unauthorized_payments`, `test_a_payment_cannot_be_written_across_organizations_or_by_the_wrong_person` |
| Grants | `salonos_app`: SELECT, INSERT only; `anon`, `authenticated`, `service_role`, `PUBLIC`: none | catalog test (`information_schema.role_table_grants`) |
| UPDATE / DELETE / TRUNCATE | `permission denied` for the app role; a trigger also refuses UPDATE and DELETE for the table owner | catalog test, `test_payments_are_append_only_and_the_run_cannot_be_paid_with_a_balance` |
| Audit integrity | one `payroll.payment_recorded` row per stored payment, written in the same transaction; refused attempts leave no payment and no audit row | `test_simultaneous_requests_never_overpay_and_failures_leave_no_records_or_audit_rows`, cross-tenant test |

**Table-count discrepancy (77 vs 78): not a defect in the assertions.** 77 is the count after 0010 and 78 after 0011. `sql/verify_rls.sql` (check 4), `tests/test_rls_isolation.py` and `test_verify_sql.py` already asserted 78 (the verify script is run by the suite against the migrated database, so a missing table would fail it); the stale "77" was only prose in this report and in `DATABASE_SCHEMA.md`, now corrected. The final assertion is: **78 tables, every one with RLS enabled AND forced and at least one policy.**

**2. Concurrent payment integrity.** Mechanism: the service locks the payroll run row (`SELECT ... FOR UPDATE`) and every payment, adjustment and status change runs in one transaction; independently the database takes a per-line advisory lock in `guard_payroll_payment` and recomputes the balance (net payable + adjustments − payments) after acquiring it, so the cap holds even if the API were bypassed. A unique index on (organization, line, lower(btrim(reference))) makes duplicate references impossible; `guard_payroll_run` refuses `PAID` while any line balance is positive. Tests (each repeated four times without failure):

| Test | Design | Result |
|---|---|---|
| `test_two_open_transactions_cannot_both_pay_the_same_balance` | **Deterministic.** Transaction A inserts 20,000 of 25,000 and stays open; transaction B (6,000) starts; the test asserts B is still blocked after 2 s, then commits A | B is refused with "more than the amount still payable (5000.00 remaining)"; one stored payment |
| `test_simultaneous_requests_never_overpay_and_failures_leave_no_records_or_audit_rows` | 6 simultaneous full-balance requests (barrier) | exactly one 201, five 409; one payment row; one payment audit row, one `partially_paid`, no `paid` |
| `test_simultaneous_duplicate_references_for_one_employee_store_exactly_one_payment` | 6 simultaneous requests, same reference (differing in case and spacing) | one 201, five 409; one row and one audit row |
| `test_simultaneous_final_payments_end_paid_exactly_once_with_every_balance_zero` | 3 employees paid in full simultaneously | run PAID once, outstanding 0.00, 3 payments, 3 payment audits, one `paid` audit |
| `test_a_whole_run_payment_racing_a_single_payment_never_pays_anyone_twice` | pay-everyone request racing a single full payment to one employee | that employee is paid exactly once (25,000, never 50,000); PAID if and only if nothing is outstanding |
| existing `test_concurrent_payments_cannot_exceed_what_is_payable`, direct-update refusal of PAID with a balance | unchanged | pass |

A run can never become PAID with an outstanding balance: the API only sets it from the computed balances while holding the run lock, and the trigger refuses it regardless.

**3. Regression.** Half-day and divisor/rounding calculations, employee-level partial payments, finalized-payroll immutability, append-only payments, role permissions and branch isolation are exercised by the same suite and passed unchanged (counts below).

**Changed in this round:** `backend/tests/test_payroll_payments.py` (+7 tests: 20 in total), `docs/architecture/DATABASE_SCHEMA.md` (count prose), this report. No application code, no migration, no other test changed.

**Remaining limitations (unchanged):** no payment reversal; `payroll.pay` is Owner-only; Receptionist limits not entered; 0010 and 0011 never run on a hosted database (hosted `BYPASSRLS` behaviour of the owner role, which the definer triggers rely on, is still to be verified there); legacy PAID runs are handled (section K).

**Exact commands and exit codes:** see section J.

## K. Legacy runs paid under migration 0010 (final check)

**Finding (reproduced, then fixed).** Before this change, a run marked PAID under 0010 has no `payroll_payments` rows, so the balance formula (net payable + adjustments − payment rows) made the application report the whole salary as outstanding. Reproduction on synthetic data (a finalized run set to PAID with a run-level payment record and no payment rows): the run API showed status PAID with **outstanding 73,000.00 and paid 0.00**, the employee's payslip showed **unpaid / 25,000.00 outstanding**, and a +500.00 adjustment reopened the run with **73,500.00 outstanding** and cleared `paid_by` and `payment_date`, destroying the historical payment record. The database function `payroll_line_balance` had the same flaw. So the answer to "can a PAID run produce a non-zero outstanding after 0011" was **yes**; a code change was necessary.

**Design (nothing invented).**
* Migration 0011 adds `payroll_runs.paid_before_payment_records` (default false) and sets it, once, for runs that are PAID when the migration runs (all were paid under 0010), with user triggers disabled so no historical value, including `updated_at`, changes. The flag is a **settlement baseline**: the net payable of each line counts as settled. It is never turned into payment rows; no payment method, date, reference, employee payment event or audit record is created.
* Outstanding = net payable + adjustments − payment rows − (net payable if the run is flagged). Applied identically in the database (`payroll_line_balance`, `guard_payroll_payment`, `guard_payroll_adjustment`, `payroll_run_outstanding`) and in the service (run detail, run list, dashboard, payslip, whole-run payment).
* An adjustment that already exists on such a run (recorded under 0010 after it was paid) was never paid: the migration reopens exactly those runs as PARTIALLY_PAID so the amount can be paid; all other legacy runs stay PAID with outstanding 0.
* The reopening or later re-payment of a legacy run does **not** overwrite its run-level payment record (`paid_by`, `paid_at`, `payment_date`, method, reference); the screens show it with a note that no per-employee details were kept.
* The flag cannot be written by the application role, and a check ties it to PAID / PARTIALLY_PAID runs; lines can only be added while a run is DRAFT, so a flagged run cannot be fabricated to skip payments. The employee payslip learns the flag through a SECURITY DEFINER helper restricted to the caller's own line or branch payroll readers.
* Finalized payroll stays immutable (totals unchanged), the historical salary cannot be paid a second time (payment refused), and a correction below what was already settled is refused.

**Evidence (all new tests pass).**

| Scenario | Test | Verified |
|---|---|---|
| 0010 data (PAID run with run-level payment, PAID run with an unpaid adjustment, FINALIZED unpaid run) upgraded to 0011 | `test_runs_paid_under_0010_stay_paid_and_owe_nothing_after_0011` | flags true/true/false; **0 payment rows; audit log count unchanged**; historical rows identical (including `updated_at`, method, reference) except the adjusted run reopened; balances 0 / 150 / 3000; the historical salary cannot be paid again; the reopened run accepts exactly 150 (150.01 refused); a partial payment on the ordinary run works and `PAID` with a balance is still refused; the legacy payment record survives |
| downgrade restriction | `test_a_legacy_run_reopened_by_0011_makes_the_downgrade_refuse` | "downgrade refused" while a legacy run is PARTIALLY_PAID; nothing invented |
| clean downgrade and re-upgrade | `test_a_plain_legacy_paid_run_downgrades_cleanly_and_is_reflagged_on_reupgrade` | historical rows identical to the 0010 state after downgrade (flag column gone); re-upgrade flags the run again, 0 payment rows |
| API / UI view of a legacy run | `test_a_run_paid_before_payment_records_stays_paid_and_owes_nothing` | PAID, outstanding 0.00, paid = payable, no payment records, run list and dashboard 0.00, employee payslip paid, further payment 409, **no payment or audit rows created** |
| adjustment on a legacy run | `test_an_adjustment_after_a_legacy_paid_run_owes_only_the_adjustment_and_keeps_history` | +500 owes only 500 (not the salary); `paid_by`, `payment_date`, method and reference preserved; 500.01 refused by API and database; a negative correction refused; two new partial payments bring it to PAID with only the two real rows and two audit rows |
| screen | Vitest "paid before payment records" | shows paid, the legacy note and run-level record, no payment list, no payment button |

**Restrictions (documented).** Downgrade of 0011 refuses while any payment exists or any run is PARTIALLY_PAID (including a legacy run reopened by the migration). If a run becomes PAID under 0011 with no payable amount and 0011 is downgraded and upgraded again, it is flagged legacy; its balance is zero either way. 0010 and 0011 have still never run on a hosted database.

**Files changed in this check:** `backend/alembic/versions/2026_11_26_1000-0011_payroll_payments.py` (uncommitted; 0001–0010 untouched), `backend/app/models/finance.py`, `backend/app/schemas/finance.py`, `backend/app/services/payroll_service.py`, `backend/tests/test_payroll_payments_migration.py`, `backend/tests/test_payroll_payments.py`, frontend `types/finance.ts`, `i18n/locales/en.finance.ts`, `pages/finance/PayrollRunPage.tsx`, `pages/finance/MyFinancePages.tsx`, `pages/finance.test.tsx`, and the docs `PHASE8_DESIGN.md`, `DATABASE_MIGRATIONS.md`, `SECURITY_ARCHITECTURE.md`, `TESTING.md`, this report. Commands and exit codes: section L.

## L. Verification commands for section K

| Command (from `d:\SalonOS`, synthetic data, no hosted service) | Result / exit code |
|---|---|
| reproduction (temporary test, since deleted) | before the fix: PAID run with outstanding 73,000.00, employee "unpaid", +500 adjustment reopened with 73,500.00 outstanding and cleared `paid_by` |
| `cd backend; .\.venv\Scripts\python.exe -m pytest tests/test_payroll_payments.py tests/test_payroll_payments_migration.py tests/test_schema_constraints.py tests/test_finance_api.py tests/test_finance_database.py tests/test_rls_isolation.py -q` | 94 passed before the migration tests were added; `test_payroll_payments_migration.py` 4 passed after |
| `.\.venv\Scripts\python.exe -m ruff check` / `ruff format` / `mypy` | clean / clean / no issues in 194 source files |
| `powershell -File scripts\check-all.ps1` (unmodified, `REQUIRE_DB_TESTS=1`) | **exit 0**, "All checks passed.": secret scan clean, backend **1081 passed**, 0 skipped, Vitest **234 of 234**, mocked browser 10 of 10, build credential scan clean |
| live suite (fresh stack, rebuilt production bundle): `live_stack.py` + `npx playwright test -c playwright.live.config.ts --project=desktop --project=mobile` | exit 0, **88 passed** |

Backend count history: 1016 before Phase 8, 1051, 1069, 1076, now **1081** (+5 legacy-run tests: 3 migration, 2 API). Git: branch `main`, HEAD `19df399`, 69 uncommitted entries, nothing staged, committed or pushed; `git diff HEAD -- backend/alembic/versions` is empty (0001–0010 untouched; 0011 is a new, uncommitted file).

## J. Verification commands

All run locally from `d:\SalonOS` on 2026-11-19 with synthetic data; nothing contacted a hosted service.

| Command | Result / exit code |
|---|---|
| `cd backend; $env:REQUIRE_DB_TESTS='1'; .\.venv\Scripts\python.exe -m pytest tests/test_payroll_payments.py -q` | 20 passed (the five concurrency tests also repeated four times: 6 passed each time) |
| `.\.venv\Scripts\python.exe -m pytest tests/test_payroll_payments_migration.py tests/test_payroll_migration.py tests/test_rls_isolation.py tests/test_verify_sql.py -q` | passed (as part of the full run below) |
| `.\.venv\Scripts\python.exe -m mypy` | Success: no issues found in 194 source files (exit 0) |
| `powershell -File scripts\check-all.ps1` (unmodified, `REQUIRE_DB_TESTS=1`) | **exit 0**, "All checks passed.": secret scan clean; ruff clean; 195 files formatted; mypy clean; backend **1076 passed**, 0 skipped; frontend typecheck, lint (the 2 existing warnings), Prettier clean; Vitest **233 of 233**; build; mocked browser **10 of 10**; build credential scan clean |
| live suite (previous round, no application code changed since): `live_stack.py` + `npx playwright test -c playwright.live.config.ts --project=desktop --project=mobile` | exit 0, 88 passed |

Backend count history: 1016 before Phase 8, 1051 after Phase 8, 1069 after the policy reconciliation, **1076** now (+7 security and concurrency tests).

**Files changed in this verification round:** `backend/tests/test_payroll_payments.py`, `docs/architecture/DATABASE_SCHEMA.md`, `docs/development/PHASE_8_FINAL_ACCEPTANCE_REPORT.md`. No migration, no application code. Git: branch `main`, HEAD `19df399`, 69 uncommitted entries, nothing staged, committed or pushed.

**Overall: PASS (local), including legacy runs paid under 0010.** Remaining items need owner decisions (P8-06 to P8-11) or the deferred hosted work; none blocks local use of Phase 8. Commit and push await your approval.

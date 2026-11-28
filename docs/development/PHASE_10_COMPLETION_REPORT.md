# Phase 10 completion report (sign-off preparation)

Date: 2026-11-22 · Branch `main` · HEAD `9af66e7` (Phase 9) · everything below is **uncommitted, nothing staged** · local only: no hosted database, migration, deployment or real data was touched; no `.env` or secret was read.
Companion documents: `PHASE_10_FINAL_ACCEPTANCE_REPORT.md` (sections A to K), `PHASE_10_MANUAL_ACCEPTANCE_CHECKLIST.md`, `ROLE_CONSOLIDATION_REPORT.md`, `ROLE_PERMISSION_MATRIX.md`.

**Final status (2026-11-22): PHASE 10 CLOSED LOCALLY, ACCEPTANCE DEFERRED. Code complete and automated checks green (section G); live owner acceptance is deferred by the owner's decision, not completed. Phase 10 is NOT fully user-accepted, NOT ready for staging and NOT production-ready** (manual acceptance deferred, client decisions open, Manager rollout not performed, nothing run on a hosted system). Decisions D1 to D6 stay recorded in `PHASE_10_DECISION_LOG.md`.

## A. Implemented (present in code)

* **Phase 10:** reports and analytics (owner overview, financial summary, payments, receivables and ageing, revenue by service, GST, cancellations, profitability estimate, appointments, customers and retention, inventory and stock cost, staff performance, customer experience, own performance, insights), CSV and PDF exports, report permissions, audit of views, exports and threshold changes; migration 0013.
* **Finalization fixes:** one branch-local business date for mapping and usage dates and the receipt and movement date guards (`business_date.py`); receivables read in one pass (5.1 s to 2.5 s on 30,000 invoices); the completeness panel always shows the number of branches excluded for a missing time zone.
* **Role consolidation (migration 0014):** Owner, Manager, Staff; technical add-ons `addon_billing_desk`, `addon_booking_desk`, `addon_financial_reports`; Manager overrides moved to the Owner; limits bind Managers and desk Staff; staged Manager-reports rollout (dry run screen, operator apply and restore commands, **not applied**); legacy Receptionist and front-desk mapping with permission diffs (Accountant never offered).
* **HR and Accountant (migration 0015, new in this task):** `addon_hr` (11 permissions) and `addon_accountant` (10) on a Staff base, branch-scoped, Owner-assigned, lifecycle and audit as for every add-on. Matrix: `ROLE_PERMISSION_MATRIX.md`. Legacy Accountant untouched and not offered for conversion.

## B. Automated verification (actually executed; see section G for the exact results)

Backend pytest, ruff lint and format, strict mypy, frontend typecheck, oxlint, prettier, Vitest, production build, mocked browser tests, build credential scan and the live browser suite on a real local stack (desktop and mobile), all with the normal machine time zone. Coverage includes migration up and down for 0013, 0014 and 0015, model and migration parity, RLS and branch isolation, the authz registry and golden files, the per-profile permission matrix, export permissions and audit, CSV formula injection, the timezone regression tests, and the stock-cost unit tests.

**Re-verification basis for the Phase 10 rules in the brief:** the rules (net revenue ex-GST, refunds reverse revenue, cancellation date, ageing bands, margin as estimate with completeness, expense and payroll states, staff attribution and suppression below five reviews, no names or phones in aggregates, timezone exclusion, CSV safety, insights off by default) are implemented and covered by the Phase 10 test files (`test_reports_*.py`, `reports.test.tsx`, `e2e-live/reports.spec.ts`) and the earlier acceptance report, whose results were reproduced in this task's runs. This task did not re-derive each formula by hand; the manual checklist is where a person confirms the figures against known data.

## C. Manually accepted (performed and recorded by a human)

Formal PASS, performed by the owner on 2026-11-21: checklist item 1 (Owner overview) and item 2 (Financial summary).

**Viewed by the owner on 2026-11-22, no formal pass/fail given:** the Operating margin management estimate, payments by method, receivables ageing, revenue by service, the date range with previous-period comparison, and the branch inclusion/exclusion messaging (items 3 to 7). These are recorded as `REVIEWED (no formal pass/fail given)`, not as PASS. The excluded-branch count on the completeness panel (item 3, which failed on 2026-11-21 before the panel was fixed) is **not confirmed** and stays a known open item.

**Every other item, including the HR, Accountant, reception, Manager and customer role checks, is `DEFERRED — owner will review later`.** Reason: the owner is closing Phase 10 locally and will revisit live acceptance after moving forward (2026-11-22). No item was marked as passed by automation; automated results (section G) and manual acceptance are kept separate.

## D. Blocked or pending

| Item | Why | Needed |
|---|---|---|
| Manual checklist items 3 to 24, A, B and H1 to C1 | **DEFERRED — owner will review later** (owner is closing Phase 10 and will revisit live acceptance after moving forward). Items 3 to 7 were viewed, not formally passed | Owner testing on the local stack, whenever the owner chooses; not a prerequisite for starting Phase 11 |
| P10-02 stock-cost unit | **Decided D1 by delegation (2026-11-22):** cost of ONE selected entered unit; labelled in the stock forms; no revaluation (`PHASE_10_DECISION_LOG.md`) | Client confirmation recommended |
| P10-03 HR scope | Decision D2 recorded: HR maintaining employee records and drafting salary changes is NOT built (organization-wide `staff.manage`; draft/approval needs a reviewed permission and policy change); HR is read-only there | Approval of that security change, then a build |
| P10-04 Accountant scope | Expense approval, audit log, payroll reconciliation not granted | Client answer |
| P10-05 legacy Accountant migration | Not offered; nothing converted | Owner approval per person |
| P10-01 KPI targets, P7 expiry window and reorder quantities | Not provided; none invented | Client answer |
| Manager reports rollout (`manager-reports-apply`) | Needs add-on grants to real Managers and a reviewed dry run | Owner action and explicit authorization (not run) |
| RLS policy rewrite for report speed | Reviewed security change | Separate approval |
| Hosted migrations 0013 to 0015, hosted performance, credential rotation, repository privacy check before any push | External environment | Out of scope here |

## E. Deployment readiness

* **Local development: Phase 10 closed, acceptance deferred.** **Staging: not ready** (manual acceptance and the decisions above first). **Production: not ready**: no hosted migration or hosted performance run, no completed manual sign-off, open client decisions, rollout steps unperformed, no deployment steps executed.

## F. Remaining steps to close Phase 10

1. (Deferred, any time) Owner works through the remaining checklist items on the local stack and records results; any failure goes back for a regression-tested fix. Correct address for the margin report: `/reports/financial`, tab "Operating margin" (there is no `/reports/financial/profitability` page; that is only the API path).
2. Client confirms the delegated decisions in `PHASE_10_DECISION_LOG.md` (D1 stock cost per unit; D2 HR and D3 Accountant scope) and answers P10-04 and P10-05; the HR maintenance and salary-drafting build waits for an approved permission and policy change.
3. Owner grants the financial reports add-on to the Managers who need it, reviews the dry run, and only then authorizes `manager-reports-apply`.
4. Owner approves one local commit of the working tree (nothing is committed or staged now); push only after credential rotation and the repository privacy check.

## G. Final verification results (this task)

Environment: Windows 11, normal local time zone (India), embedded local PostgreSQL, `REQUIRE_DB_TESTS=1`, no `TZ` override, no hosted system.

* `.\scripts\check-all.ps1` (unmodified), exit 0, "All checks passed.": secret scan clean; ruff lint and format clean; strict mypy clean; **backend pytest 1,304 passed** (12 min 42 s, rerun after the D1 label change); frontend typecheck, oxlint (two existing warnings in `ui/badge.tsx` and `ui/button.tsx`), prettier clean; **Vitest 288 passed (17 files)**; production build; **mocked browser tests 10 passed**; build credential scan clean (final run, after the D1 label change).
* **Live browser suite** (real local stack, desktop and mobile, run after the final code change): **107 passed**, exit 0.
* New in this task: migration 0015 tests (2), `test_role_profiles.py` (8: five-profile matrix at the database level, branch isolation, lifecycle, API reach, legacy Accountant untouched), one live HR and Accountant spec.
* Backend count history: 1,249 (Phase 10) to 1,275 (finalization) to 1,294 (role consolidation) to 1,304 (HR and Accountant).

## H. Git state

Branch `main`, HEAD `9af66e7`; Phase 8 `d58f4bb` and Phase 9 intact. Nothing staged; 101 working-tree entries (modified and new). **No tracked historical migration was modified** (the only changes in `backend/alembic/versions` are the new files 0013, 0014 and 0015). No generated test artifacts remain. No commit, push, merge, tag, deployment, hosted migration or hosted data access occurred; `manager-reports-apply` was not run; no add-on was granted to a real user.

## I. Known issues and limitations (not hidden by the close)

* Excluded-branch count on the completeness panel (checklist item 3): fixed in code and covered by automated tests, **not confirmed by the owner**. Open until re-checked.
* Stock cost basis D1 (cost of ONE selected unit) is a delegated working decision; the client has not confirmed it. Historical receipts are not revalued.
* HR is read-only for employee records and salaries (D2): maintaining records and drafting salary changes needs an approved permission and row-level-security change.
* Accountant is read-only finance on one branch (D3); P10-04 (expense approval, audit log) and P10-05 (converting the legacy Accountant) are open. The legacy Accountant is unchanged.
* Manager reports rollout is staged and **not applied**: `manager-reports-apply` has not been run and no add-on was granted to a real user.
* Open client items: P10-01 KPI targets, P7 expiry window and reorder quantities.
* Receivables run in about 2.5 s on 30,000 invoices locally; a further speed-up needs a row-level-security policy rewrite (separate approval). No hosted performance run.
* Hosted migrations 0013 to 0015 are not run. Credential rotation and a repository privacy check are required before any push.

## J. Starting Phase 11

1. Nothing needs to be done first. Do not run hosted migrations, the Manager rollout or the deferred acceptance as a prerequisite.
2. When ready, ask for one local commit of the Phase 10 working tree (nothing is committed or staged yet; list of files is `git status`). Commit only after explicit approval.
3. Start Phase 11 from `docs/architecture/IMPLEMENTATION_ROADMAP.md` (next phase after Phase 10), on a new branch or after the Phase 10 commit, so that Phase 11 work does not mix with the uncommitted Phase 10 changes.
4. Keep the deferred items above on the Phase 11 risk list and revisit the owner checklist before any staging or production release.

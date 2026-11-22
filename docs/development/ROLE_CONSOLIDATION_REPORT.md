# Role consolidation report: three business roles and technical permission add-ons

Date: 2026-11-22 · Branch `main`, HEAD `9af66e7` (Phase 9) · **uncommitted, nothing staged** · migration `0014_role_addons` (local only; never run on a hosted database).
Decisions: `OWNER_DECISIONS.md` T-93..T-100. Security text: `SECURITY_ARCHITECTURE.md` ("Role consolidation").

## 1. What changed

* **Business roles:** exactly Owner, Manager, Staff (plus the separate Customer portal account). `front_desk`, `receptionist`, `accountant` are retired from NEW assignment; their role rows, permissions, memberships and history are kept. Accountant is never converted.
* **Technical add-ons (Option B), not roles:** `addon_billing_desk` (Staff, 12 permissions), `addon_booking_desk` (Staff, 6), `addon_financial_reports` (Manager, 4: `report.financial`, `report.export`, `cash.reconcile`, `inventory.report`). Branch-scoped only, Owner-assigned only, need an active base membership at the same branch, end with it in the same transaction, every change audited. No RLS policy or permission function was rewritten.
* **Limits:** `discount.override`, `refund.override`, `invoice.price_override` removed from Manager (Owner keeps them). Discount and refund limits bind Managers and Staff with billing access; with no limit configured a non-Owner cannot discount or refund.
* **Manager financial reports, staged:** step 1 (migration) removes nothing; step 2 is the operator command `manager-reports-apply --confirm`, refused until every active Manager branch membership holds the add-on; `manager-reports-restore --confirm` rolls back. Not run.
* **Legacy tooling:** Receptionist and front desk may be mapped per person and branch, only after Owner confirmation AND acceptance of the shown gained permissions, to Staff plus add-ons; Accountant is never offered; suspended or revoked memberships are never reactivated; organization-wide memberships need chosen branches.

## 2. Files

* **Migration:** `backend/alembic/versions/2026_11_29_1000-0014_role_addons.py` (new; 0001-0013 untouched, `git diff` shows no tracked migration modified).
* **Backend:** `models/role.py`, `core/permissions.py`, `services/access_service.py`, `services/legacy_access_service.py` (rewritten), `services/manager_report_rollout.py` (new), `services/billing_service.py` (limits), `api/v1/endpoints/access.py` (4 Owner-only routes), `schemas/access.py`, `cli.py` (3 commands, richer dry run).
* **Frontend:** `AddonsPage.tsx` (new), `LegacyAccountsPage.tsx`, types, service, navigation, routes (retired workspaces redirect), labels, `permissions.ts`.
* **Tests/fixtures:** new `test_role_addons_migration.py`, `test_role_addons.py`; updated authz goldens (reviewed diff below), billing, front desk, legacy, access API and CLI tests, finance and feedback fixtures (reception persona is Staff + `addon_billing_desk`), live stack personas `desk_staff` and `manager_reports`, live specs.
* **Docs:** OWNER_DECISIONS, SECURITY_ARCHITECTURE, DATABASE_SCHEMA, DATABASE_MIGRATIONS, TESTING, USER_ROLES_AND_PERMISSIONS, PHASE10_DESIGN, this report.

## 3. Golden-file diff (reviewed)

* `role_bundles.json`: `branch_manager` loses exactly `discount.override`, `refund.override`, `invoice.price_override`; three new bundles equal the approved add-on contents. No other bundle changed.
* `role_matrix.json` / `route_registry.json`: four new routes, Owner-only.

## 4. Legacy mapping diffs (computed from the golden bundles)

| Legacy role | Becomes | Gained | Lost |
|---|---|---|---|
| front desk | Staff + billing desk | 11 Staff-base permissions: `appointment.progress`, `attendance.punch`, `leave.request`, `advance.request`, `payroll.read_own`, `report.read_own`, `review.read_about_me`, `complaint.note`, `complaint.read_involved`, `mapping.read`, `product.read` | none |
| receptionist | Staff + billing desk + booking desk | the same 11 plus `complaint.log`, `complaint.read` | none |
| accountant | never converted | none | none |

## 5. Verification (local, normal time zone, no `TZ` override)

* `scripts\check-all.ps1` stages: secret scan clean; ruff lint and format clean; strict mypy clean; **backend pytest 1,294 passed** (15 min).
* Frontend: typecheck, oxlint (two existing warnings in `ui/badge.tsx` and `ui/button.tsx`), prettier clean; **Vitest 287 passed**; production build; mocked browser tests 10 passed; build credential scan clean. (The script stopped once at prettier on a generated `test-results-live` folder left by a live run; the folder was deleted, and the remaining stages were run by hand with the same commands.)
* **Live browser suite (real local stack, desktop + mobile): 106 passed**, including the reception Staff persona and the add-on rollout dry run.
* New tests prove: exact add-on permissions at the add-on's branch only; base and branch rules; Owner-only assignment (Manager and delegate refused); suspend, reactivate and revoke follow the base; delegate cascade; no moving or forging; audit rows; reception Staff bill within limits but reach no payroll, salary, expense, report or other branch (and `/payroll/my` shows only their own); limits bind Managers and desk Staff but not the Owner; the staged rollout on a scratch database (refused, applies, restores, audited, a Manager without the add-on is refused afterwards); migration additive, reversible, refuses to discard add-on memberships.

## 6. Test expectations that changed (all consequences of decisions T-96 to T-98)

Billing, front-desk, Phase 6 RLS and billing-security tests that used a Manager or an unconfigured limit to discount, refund or override a price now configure limits or act as the Owner, and the "front desk is assignable" test became "front desk is retired and equals Staff + billing desk". `payroll.read_own` is now correctly asserted as the one accepted self-service payroll permission. No assertion was removed to hide a failure; each is rewritten to the new rule.

## 7. Remaining manual Owner actions and limits

1. Before any real Manager loses reports: grant `addon_financial_reports` per Manager and branch (Add-ons screen), check the dry run says ready, then an operator runs `manager-reports-apply --confirm`.
2. Migrate real legacy Receptionist and front-desk accounts (if any exist outside local data) one person at a time with the dry run; Accountants stay as they are.
3. Phase 10 manual checklist items 18 to 20 must be re-read with the new rules (Manager reports until step 2; desk Staff has no reports).
4. Not done: the staged removal itself (operator step), any hosted migration, commit, push or deployment.
5. Known limits: add-ons are Owner-managed on a screen and API only (no bulk grant); the people list shows add-ons as memberships of kind "addon".

## 8. Git state

HEAD `9af66e7`, Phase 8 and 9 commits intact, nothing staged, 96 working-tree entries, no tracked migration modified, no generated artifacts left, no secrets read or printed.

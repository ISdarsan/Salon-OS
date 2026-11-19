# Role Rework Stage S-1: Test Report

> **Status: implemented locally and UNCOMMITTED, awaiting owner review.** Scope: stage S-1 only (Section 15 of [ROLE_REWORK_PROPOSAL.md](ROLE_REWORK_PROPOSAL.md)). Stages S-0 and S-2 to S-6 were not started. Owner decisions D-01 to D-17 were not taken. Synthetic data only; no hosted service was contacted.
> Results below are from runs on 2026-11-18. Nothing is claimed that was not run.

> **Updated by the final review:** after this report the own-record rule became permission-based (RR-01 resolved), operators became subject to last-owner protection (with an explicit break-glass), the audit-forgery guard was strengthened (a temporary-trigger bypass was found and fixed), and `db_user` was added to access audit rows. The figures below are from the first S-1 run; the final numbers are in [ROLE_REWORK_S1_FINAL_REVIEW.md](ROLE_REWORK_S1_FINAL_REVIEW.md).

## 1. What changed

| Area | Change |
|---|---|
| Migration | `backend/alembic/versions/2026_11_22_1000-0007_access_hardening.py` (revision `0007_access_hardening`, revises `0006_inventory`). Additive; no table, column, role, permission or membership added, changed or migrated; nothing backfilled. |
| Backend code | `backend/app/services/portal_admin_service.py`: `GET /portal-admin/settings` now needs `organization.manage` or `customer.link`. |
| Verification script | `backend/sql/verify_rls.sql` block A gained check 13 (the S-1 safeguards exist); `backend/tests/test_verify_sql.py` expects 13 rows instead of 12. |
| New tests | `test_own_record_checks.py` (15), `test_portal_settings_authz.py` (4), `test_membership_guards.py` (27), `test_membership_audit.py` (12), `test_authz_registry.py` (11), `test_access_hardening_migration.py` (1), helpers `access_helpers.py`, `authz_registry.py`, data `tests/authz/{route_registry,role_bundles,role_matrix}.json`. |
| Documentation | `ROLE_REWORK_PROPOSAL.md` (status, S-1 record), `ROLE_REWORK_ENDPOINT_INVENTORY.md` (post-S-1 note), `SECURITY_ARCHITECTURE.md`, `DATABASE_MIGRATIONS.md`, `DATABASE_SCHEMA.md`, `TESTING.md`, `OPEN_QUESTIONS.md` (new RR-01), this report. |
| Not touched | Frontend (0 files), historical migrations 0001 to 0006, role definitions, permission bundles, billing, inventory, appointments and every other business workflow. |

## 2. Security issues confirmed and fixed

Reproduced against a database at migration 0006 (before) and at head (after), as the restricted application role:

| Scenario | Before (0006) | After (0007) |
|---|---|---|
| Owner changes their **own** role to Accountant | allowed | refused: "you cannot change your own access" |
| Owner suspends **themselves** (the only owner) | allowed | refused |
| Delegated administrator suspends the **last owner** | allowed | refused: "the organization must keep at least one active owner" |
| Administrator holding only the staff bundle grants **Branch Manager** | allowed | refused: "cannot grant permissions you do not hold" |
| Membership changes audited by the database | 0 rows | rows for every change |

| Finding | Evidence | Fix |
|---|---|---|
| F-02 self-edit and last owner | scenarios above; concurrent two-owner test | guard trigger with advisory lock |
| F-03 grant ceiling | scenario above | ceiling inside the guard trigger |
| F-04 no database audit | 0 audit rows before | `trg_memberships_audit`, immutable `access.*` rows, forgery guard |
| F-05 open admin read | staff, accountant, customer and a stranger received 200 | explicit permission check; they now receive 403 |
| F-07 own-record shortcuts | **8 reproducing tests failed** before the fix (suspended or revoked membership, suspended organisation, mismatched role, for staff and customers) | `is_own_staff`, `is_own_customer` require an active matching membership |
| F-07b (found during S-1) `customers_select` carried the same shortcut inline | covered by the same tests | policy replaced |
| F-14 no route classification guarantee | n/a | route authorization registry |

## 3. Investigated but not reproduced

* **Branch-scoped user creating organization-wide access:** already refused by row-level security before S-1 (user administration needs an organization-wide grant). The guard adds a second layer; it was not exploitable.
* **Profile deactivation ending own-record access:** already worked (`current_profile_id()` requires an active profile); tests confirm it.
* **Customer self-enrolment broken by the guard:** not broken; the real `portal_enroll` function is tested and the one legal self-grant (customer role, organization-wide) is allowed.

## 4. Before and after: role permissions

Compared with `HEAD b0d00b8` (recorded before any S-1 edit):

* **Permission bundles identical for all six roles** (owner 60, branch_manager 46, receptionist 21, accountant 13, staff 9, customer 6) and **scopes identical**.
* **Route matrix: 176 routes before, 176 after; exactly one differs:** `GET /organizations/{organization_id}/portal-admin/settings`: before no permission check (every role passed), after owner, manager and receptionist pass; accountant, staff and customer are refused. This is the intended F-05 fix.
* The earlier independent reading of each route and the new registry verified against the code agree on the other 175 routes.

## 5. Tests run and results

| Command | Result |
|---|---|
| `pytest tests/test_own_record_checks.py` before the fix | 8 failed, 7 passed (reproduction) |
| `pytest tests/test_portal_settings_authz.py` before the fix | 1 failed, 3 passed (reproduction) |
| same two files after the fix | 15 passed, 4 passed |
| `pytest tests/test_membership_guards.py` | 27 passed |
| `pytest tests/test_membership_audit.py` | 12 passed |
| `pytest tests/test_authz_registry.py` | 11 passed |
| `pytest tests/test_access_hardening_migration.py` | 1 passed |
| `pytest tests/test_verify_sql.py` | 8 passed |
| `scripts/check-all.ps1` (full) | **All checks passed** |

`check-all.ps1` detail: secret scan clean; ruff lint and format clean; mypy strict, no issues in 160 files; **backend pytest 904 passed** (834 existing + 70 new); frontend typecheck passed; oxlint passed with the same two existing warnings (`button.tsx`, `badge.tsx`); prettier passed; **Vitest 193 passed**; production build passed; **stubbed browser tests 10 passed**.

Cross-organisation and cross-branch cases covered: another organization's owner cannot grant here, an owner cannot grant elsewhere, branch-scoped actors cannot create organization-wide access, access history visible only to audit readers of that scope. Identity states covered: active, suspended membership, revoked membership, suspended profile, suspended organization.

## 6. Failed or skipped tests

* **During development:** one defect in my own trigger (an untyped array concatenation) was caught by the audit tests on first run and fixed; the reproduction tests above failed by design before their fixes; two audit tests had wrong expectations (they ignored the operator's seeding grant) and were corrected.
* **Final runs:** no failures. No test is skipped in normal runs (two registry tests skip only when `UPDATE_AUTHZ_MATRIX=1` is set to regenerate the approved files).
* **Not run:**
  * The 53-test live browser suite (`scripts/live_stack.py`, `frontend/e2e-live`): it uses ports 8000, 5188 and 54399, which your running local test environment occupies, and S-1 changed no frontend code. It can be run on request after stopping that environment.
  * Anything against hosted Supabase (forbidden).

## 7. Does existing user access remain unchanged?

Yes, with one intended exception. Bundles and scopes are identical; the full existing backend suite (834 tests, including the per-phase security and RLS matrices) passes unchanged except one assertion count (`verify_rls.sql` 12 to 13 checks); self-service for active staff and customers is verified; owners can still grant every existing role and change other people's access; the operator workflow is unrestricted. The one change: `GET /portal-admin/settings` is refused for accountant, staff, customer and unrelated users. Consequences to be aware of: (superseded: no separate `staff` membership is needed; see the final review) a login linked to a staff record needs an active membership carrying a staff self-service permission for database-level own-record access (question RR-01, resolved), and operator grants now write two audit rows (the CLI's own `membership.granted` plus the database's `access.granted`).

## 8. Remaining concerns

1. Database identity is a transaction-local setting set by the backend after token verification (known limitation 4 in `SECURITY_ARCHITECTURE.md`); the guard rails assume that setting is honest.
2. (Superseded by the final review: operators are now subject to last-owner protection unless they set the explicit break-glass setting.)
3. Own-profile rows keyed only by profile id (customer link requests, privacy requests, notifications) are not gated on membership status. By reading the policies, not tested; the API still refuses. Candidate for S-2.
4. The registry's service-layer check proves the declared permission is referenced in the code path, not that every execution path enforces it; the full route-by-persona behavioural matrix is stage S-6.
5. Not addressed (later stages or your decisions): no user-management API or UI (F-01), customer directory visible to every manager (F-06), roles still editable only by operators (F-09), session tokens outlive revocation until expiry (F-10), hard-coded role names in the frontend (F-11).
6. Migration 0007 has not been applied to any hosted database; run `sql/verify_rls.sql` block A afterwards (check 13).
7. Your local manual-test environment still runs the pre-S-1 code and database; restart it to pick up S-1.

## 9. Git

Nothing committed or pushed; `HEAD` is still `b0d00b8`. See the final report for `git status`.

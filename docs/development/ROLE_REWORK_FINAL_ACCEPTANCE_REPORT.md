# Role & Access Management: Final Acceptance Report

> **Status: corrected, verified locally and COMMITTED (`9617101`); NOT pushed, NOT deployed.** The work is committed as `9617101` on top of `b0d00b8` (the text below was written before the commit, so statements about the "working tree" refer to the tree that became that commit; see section 18). No hosted Supabase or hosted database was contacted; only disposable synthetic databases and a local stack with a stand-in identity provider were used. Phase 8 was not started. Migrations 0001 to 0008 are untouched.

## 1. Executive verdict

**Ready for owner review; no outstanding blockers.** Both findings of the pre-commit review are resolved: the three documents no longer misstate the delegation role's permissions, and a Staff-administration delegation now lives and dies with its parent Manager membership, enforced by database triggers (new additive migration `0009_delegation_lifecycle`) and covered by regression tests at the database, API and browser level. All gates pass on the final working tree: one unmodified `check-all.ps1` run (backend 1016 tests, 0 skipped; frontend 216; mocked browser 10) and one combined live run (72 tests, desktop and mobile in one command on a fresh stack).

## 2. Resolution of the two original findings

| Finding | Resolution |
|---|---|
| **A. Documentation said the delegation role carries `staff.contact.read`** | The role carries exactly `user.manage_staff` and `user.read`. Corrected in `DATABASE_SCHEMA.md`, `DATABASE_MIGRATIONS.md` and `ROLE_REWORK_FINAL_DELIVERY_REPORT.md` (three places). A repository-wide search found no other document with the claim. The migration, the approved bundle golden and a test (`test_the_delegation_role_carries_exactly_two_permissions`) are authoritative; no permission was added to the role. A delegated Manager sees staff contact details only through the Manager role's own `staff.contact.read`, for staff in their own branches. |
| **B. Delegation survived suspension or revocation of its parent Manager membership** | Fixed by migration 0009 (section 3). Verified: suspend, reactivate, revoke, independent revoke, isolation, audit. |

## 3. Delegation lifecycle design

The *parent* is the same person's ACTIVE `branch_manager` membership in the same organization and branch.

| Parent Manager membership | Delegation behaviour (database-enforced) |
|---|---|
| Active | Works if the delegation itself is active |
| Suspended | Active delegations are suspended in the same transaction and marked `suspended_by_parent`: unusable at once |
| Reactivated | Only delegations that the parent's suspension suspended return to active. A delegation suspended on its own, or revoked, stays as it is |
| Revoked, or its role, branch or person changed | Dependent delegations are revoked permanently |
| Delegation revoked on its own | Stays revoked through any parent change |

Further rules: a delegation cannot be created or reactivated without an active parent in the same branch; it is always limited to one branch (never organization-wide); it cannot be moved to another person, branch, organization or role (no transfer or reuse); it never carries Owner or Manager permissions, and the S-1 guard still stops a delegate touching Managers, Owners, other delegations, other branches or their own access.

Deliberate Owner actions are unchanged and documented: an Owner can grant the delegation again onto an active Manager (the revoked row is reused and audited; this is a new decision, not a restoration), and "Reactivate all access" for a person reactivates everything suspended, including a delegation that was suspended on its own.

## 4. Database enforcement and API authorization

* **Migration `0009_delegation_lifecycle`** (additive, revises 0008, single head): column `memberships.suspended_by_parent`; functions `delegation_parent_active`, `guard_delegation_membership`, `cascade_delegation_lifecycle`; triggers `trg_memberships_lifecycle_guard` (BEFORE INSERT/UPDATE) and `trg_memberships_lifecycle_cascade` (AFTER UPDATE); composite foreign key (section 7). Trigger names sort after the S-1 triggers, so the S-1 guard still decides first and its messages are unchanged. The cascade is in the same transaction as the parent change, so no committed state lets a suspended or revoked parent authorize a delegated action. A statement already executing when the change commits can still finish; the next statement is refused. The marker cannot be written by callers (no column grant; the guard resets it).
* **API:** authorization reads membership status, so the cascade needs no change in `AuthContext`. `access_service.change_status` now processes parents before their delegations and refreshes each row after a cascade (so person-level suspend, reactivate and revoke stay consistent). Direct API calls by the delegate are refused at the next request (`/access/*`, `/staff`, lookups). The Users & access screen no longer offers "Reactivate" on a suspended delegation while its Manager access is not active (the server refuses it regardless).
* **Audit:** the cascaded changes pass through the S-1 audit trigger and produce immutable `access.suspended`, `access.reactivated` and `access.revoked` rows for the delegation as well as the parent, with the acting Owner. Restricted callers still cannot forge, update or delete audit rows (tested).
* **Backfill on upgrade:** an unfixed 0008 database could hold a delegation with no active parent. 0009 suspends it (parent suspended) or revokes it (no parent, or parent revoked), audited as operator changes. A database without delegations is unchanged.

## 5. New regression tests

* `backend/tests/test_delegation_lifecycle.py` (13 tests): normal behaviour and limits (own branch only; no Manager, Owner or delegation grants); suspension (same transaction, restricted application role, direct API calls, no bypass by re-activating the delegation); reactivation (restores only what the parent suspended; independently revoked or suspended delegations stay); revocation (permanent, even when an operator restores the parent; parent role or branch change ends it); invariants (needs an active parent in the same branch, no transfer, never organization-wide, marker not writable); isolation (another Manager, another branch, another organization); audit (parent and delegation rows; no forging, changing or deleting); API walk-through (suspend, reactivate, independent revoke, parent revoke, re-grant refused when the parent is not active); person-level suspend, reactivate, revoke; exact delegation bundle.
* `backend/tests/test_delegation_lifecycle_migration.py` (1 test): see section 8.
* `frontend/src/pages/access.test.tsx` (+2 tests): no Reactivate for a suspended delegation while its parent is suspended; Reactivate offered when the parent is active.
* `frontend/e2e-live/access.spec.ts` (+1 live test): through the screens, suspend only the Manager membership (delegation shows Suspended, the delegate's next direct calls get 403), reactivate (delegation Active, calls work), revoke the Manager membership (both Revoked, calls refused, history shows two suspended, reactivated and revoked rows each).
* No existing test was weakened. One existing migration test (`test_role_access_migration.py`) now upgrades to the explicit 0008 revision instead of `head` (its subject is 0008) and compares the S-1 objects as before.

## 6. Role permission golden

`backend/tests/authz/role_bundles.json` is the approved permission-bundle golden: `test_role_bundles_are_unchanged` compares it with the database. It did not contain the delegation role (it listed the six matrix roles only). It now does, with exactly `user.manage_staff` and `user.read` (no `staff.contact.read`); `GOLDEN_EXTRA_ROLES` in `tests/authz_registry.py` adds it to the golden without adding a column to the access matrix. The regenerated file differs from before only by that one added entry; `role_matrix.json` and `route_registry.json` are unchanged.

## 7. Composite foreign key decision

**Added**, because it was safe: `customers` already has `UNIQUE (organization_id, id)` (`uq_customers_org_id`), existing links are derived from rows that carry the customer's own organization, and the change is additive. Migration 0009 adds `fk_customer_branch_links_org_customer_composite` on `(organization_id, customer_id)` referencing `customers (organization_id, id)`; the existing single-column key stays. The upgrade would fail loudly on a row that already mixes organizations. Tested: after the upgrade, inserting a link for a customer of another organization is refused by the database (`IntegrityError`); the downgrade drops the key. The model declares it too.

## 8. Migration verification (disposable synthetic databases only)

* `test_delegation_lifecycle_migration.py`: seed at 0008 a Manager with active delegation, parent suspended, parent revoked, an independently suspended delegation and a delegation with no parent; upgrade to head; assert the corrected states, that no membership was deleted and no parent changed; assert the **S-1 guard function body, the S-1 audit function, every RLS policy and every existing trigger are identical to what 0008 left** (the new triggers are exactly `trg_memberships_lifecycle_guard` and `trg_memberships_lifecycle_cascade`, all triggers enabled); downgrade and compare again (S-1 objects identical, memberships identical, column gone, delegation states kept); re-upgrade and compare again.
* `test_role_access_migration.py` (0007 to 0008, compared with 0007) and `test_access_hardening_migration.py` still pass; `sql/verify_rls.sql` passes in the suite.
* The live stack applies 0001 to 0009 on a fresh database before every live run.
* Not done: any hosted database (forbidden).

## 9. Backend results

| Check | Result |
|---|---|
| Full suite inside `check-all.ps1`, `REQUIRE_DB_TESTS=1`, `-rs`, `faulthandler_timeout=300` | **1016 passed, 0 failed, 0 skipped** in 384 s (1002 before this task, plus 13 lifecycle tests and 1 migration test) |
| Ruff lint, ruff format, strict mypy | clean (176 files formatted, 175 source files) |
| Secret scan | "No credentials detected in files that would be committed" |

## 10. Frontend results

TypeScript clean; oxlint 0 errors (2 existing warnings); Prettier clean; production build succeeds; **Vitest 216 of 216** (14 files); mocked browser suite **10 of 10**. All inside the same `check-all.ps1` run.

## 11. Combined live browser result

One command on a fresh local stack (real FastAPI + PostgreSQL with 0001 to 0009 + production bundle): `playwright test -c playwright.live.config.ts --project=desktop --project=mobile` gave **72 passed** (44.8 s), no failure, no retry. It covers the existing workflows and layouts, Owner user management, delegated Staff administration, non-delegated Manager restrictions, the two-branch Manager and branch switching, the legacy accounts flow, suspend, reactivate and revoke including the delegation lifecycle, access history, customer lookup and its limit, responsive layouts, keyboard-only confirmation and accessibility-tree checks (roles, accessible name and description, focus order), and tenant and branch isolation through forced API calls. No screen reader (NVDA or VoiceOver) was run.

## 12. Unified `check-all.ps1` result

The unmodified script was run once on the final tree in a detached process with its output redirected, and it ended with "All checks passed." after printing every step's result (sections 9 and 10). The script stops at the first failing step, so reaching its last line means each step passed. The process exit code could not be read back from the launcher (it returned an empty value), so I am not quoting an exit code. The earlier unexplained log lag did not occur in this run (about 8 minutes of wall time) and remains unexplained; see Appendix A.3.

## 13. Git scope audit (final working tree)

* Branch `main`, `HEAD` `b0d00b8`. **Nothing staged** (0 paths). No commit, push, branch, tag, stash or deployment.
* **40 tracked files modified** (533 insertions, 50 deletions); **50 untracked files** (43 status entries). No file deleted, renamed or mode-changed.
* `git diff HEAD -- backend/alembic/versions` is empty: **migrations 0001 to 0006 are byte-identical to HEAD.** 0007 (untracked) has SHA-256 `a330fe3ff805bc9a80c2fa36...`, equal to the value recorded earlier, so it has not changed since that was recorded; an independent earlier copy still does not exist (its timestamp precedes the S-1 reports). 0008 was not edited in this task. 0009 is new.
* Modified tracked files, by area: backend app (`endpoints/{appointments,inventory,staff}.py`, `router.py`, `cli.py`, `core/permissions.py`, `models/{__init__,role,membership}.py`, `services/{billing,portal_admin,staff}_service.py`); `sql/verify_rls.sql`; 8 existing test files (`phase4_helpers`, `test_phase3_schema`, `test_phase7_migration`, `test_portal_api`, `test_rls_isolation`, `test_schema_constraints`, `test_staff_api`, `test_verify_sql`); 12 frontend files; `scripts/live_stack.py`; 5 documents. Untracked: migrations 0007, 0008, 0009; the access, customer-directory, legacy and throttle code; the new test modules including `test_delegation_lifecycle.py` and `test_delegation_lifecycle_migration.py`; `tests/authz/*.json`; the access screens, service, types, strings and tests; `e2e-live/access.spec.ts`; the role-rework documents.
* No `.env`, key, workbook, CSV, build artefact or customer data in the change set (git-ignored folders are build output). The secret scan is clean. No Phase 8 content. No permission expanded: the only permission-bundle golden change is the added delegation entry with two permissions. No security test weakened or deleted.
* Files touched in this task: `alembic/versions/2026_11_24_1000-0009_delegation_lifecycle.py` (new), `models/membership.py`, `models/customer_link.py`, `services/access_service.py`, `tests/test_delegation_lifecycle.py` (new), `tests/test_delegation_lifecycle_migration.py` (new), `tests/test_role_access_migration.py`, `tests/authz_registry.py`, `tests/authz/role_bundles.json`, `frontend/src/pages/access/UserDetailSheet.tsx`, `frontend/src/pages/access.test.tsx`, `frontend/e2e-live/access.spec.ts`, and the documents named in section 14.

## 14. Documents updated

`DATABASE_SCHEMA.md` (corrected permissions; section 6i), `DATABASE_MIGRATIONS.md` (corrected; 0009 notes), `ROLE_REWORK_FINAL_DELIVERY_REPORT.md` (corrected in three places), `ROLE_REWORK_PRE_COMMIT_REVIEW.md` (resolution note), `SECURITY_ARCHITECTURE.md` (delegation lifecycle), `TESTING.md` (new tests and totals), and this report.

## 15. Remaining limitations (kept documented)

* **Legacy customer visibility:** until each Receptionist or Accountant membership is individually migrated, it keeps its previous organization-wide customer visibility (D-07's branch limit fully applies only after migration). There is no bulk remap.
* **Lookup rate limit:** 20 lookups per person per 10 minutes, per API process; several workers multiply it, a busy front desk may reach it. A temporary safeguard; a shared counter is a production-readiness follow-up.
* **Staff contact masking** is API-level, not database column security.
* No invitation mechanism; suspension blocks the next request and does not invalidate an existing JWT; the database actor identity is set by the trusted backend (PostgreSQL does not verify it); Manager financial overrides stay under D-04; operator SQL can still assign retired roles.
* A statement that started before a parent suspension commits can still finish.
* No real screen reader was run.
* The unexplained `check-all.ps1` log lag seen in earlier attempts (Appendix A.3).

## 16. Outstanding blockers

None. Open owner items (unchanged): commit approval; invitation and session-ending approach; running 0008 and 0009 on the hosted development database and the legacy dry run; credential rotation, repository privacy and push approval from earlier phases.

## 17. Explicit statement

Before the commit instruction no file was staged. **No hosted database was contacted and no push or deployment was performed;** the single commit is described in section 18. The local development environment was stopped to free its ports for the clean test stack and then restarted on the new code (its synthetic test data is reset again). Phase 8 was not started.

---

## Appendix A: carried over from the earlier acceptance audit (still valid)

### A.1 Customer lookup privacy review (earlier audit, still valid)

Design: `POST /customers/lookup` needs a session and the right to book (`appointment.create` anywhere in the organisation). It returns at most 3 matches of `customer_id`, first name plus last initial, the last 3 phone digits and an "already in my branches" flag. A phone needs at least 6 digits; matching is exact (digits equal after removing non-digits; e-mail equal, case-insensitive); there is no prefix, partial or wildcard matching. Linking (`associate`) needs the exact details again and answers 404 whatever the reason.

Tests added and passing:
* Response keys are exactly the four above; customer notes, e-mail, the full phone, surname, invoice or appointment data never appear; the customer stays out of the Manager's directory and its invoice history is indistinguishable from an id that does not exist.
* Fuzzy inputs (`%`, prefixes, wrong digits, e-mail wildcards) return nothing. (`9666600000%` returns the exact number because only digits count; that is normalisation, not a wildcard.)
* A customer of another organisation with the same number is never returned; another organisation's Owner gets 403; no session gets 401.
* Staff, customers, retired Accountants, suspended or revoked people and strangers get 403 and consume none of the allowance.

**Genuine weakness found and fixed:** nothing limited how fast a permitted user could run lookups, so a script could use the lookup as an enumeration oracle over phone numbers. Added `app/core/throttle.py`: 20 lookups per person per 10 minutes across customer lookup, link-by-details and account lookup, answered with 429 and `Retry-After` (the refusal reveals nothing). Tested in unit-style API tests and live. Every lookup was already audited with a SHA-256 of the searched value (never the value).

Remaining limitations (not hidden):
1. The counters are per API process (N workers allow N times the allowance; a restart resets them). A shared counter (database or Redis) is the follow-up if the API runs with many workers.
2. A signed-in Manager can still confirm that an exact phone number is a customer somewhere in the organisation; that is the approved D-07 trade-off, now audited and rate-limited. A person holding several accounts multiplies the allowance.
3. The account lookup (`/access/lookup`, Owners and Staff-administration delegates) reveals whether a platform account exists for an exact e-mail, and its name, even if that account belongs to another organisation. It is needed to give access without invitations; it is permissioned, audited, rate-limited, and returns nothing else.

### A.2 D-13 staff contact privacy review (earlier audit, still valid)

Implementation (`_contact_rule` in `endpoints/staff.py`): phone and e-mail are returned for a staff record only when the caller is an Owner, or holds `staff.contact.read` at a branch the staff member is **assigned to**. **This is masking in the API layer, not database column protection:** the database returns the contact columns to anyone who can read the staff row, and the API removes them. A bug or a direct database read by a backend-level actor would bypass it; I did not add column security and do not claim it.

Tested through direct API calls (no frontend), list and single reads, and write responses:
* Owner sees all. Manager of Branch One sees staff of Branch One and staff who work in One **and** Two; Branch-Two-only staff are not even visible (404); unassigned staff, if visible, have contact removed.
* Manager of Two mirrors it; a Manager of both branches sees both.
* A delegated Manager sees contact only where they administer; they cannot widen their view by moving staff into a branch they do not administer (403/404).
* Roles without `staff.contact.read` (retired Accountant, Receptionist) never receive contact; Staff, Customer, no-access and other-organisation callers get 403.
* The staff audit trail never contains contact details (existing test, still passing).

### A.3 About the earlier `check-all.ps1` "stall"

In earlier attempts I stopped two detached runs after the redirected log stopped advancing (about 36% of the backend suite) and observed the log freezing for long stretches in another run that then completed. A hung test is ruled out (with `faulthandler_timeout=300` no test exceeded 300 s; the same suite run directly always finished in about 6 minutes). I could not establish a root cause and I am not calling it solved; the evidence points at the redirected log lagging behind the process. In this task's final run the log advanced normally and the run completed. If it recurs, run the script in a visible terminal.

## 18. Commit record

* **Commit `9617101dd6c690b14addb0dce57079a6e51ab901`** (`9617101`) on `main`, parent `b0d00b8` (Phase 7): `feat(access): complete role and access management`. One combined commit, 90 files, 15,384 insertions and 50 deletions: S-1 (migration 0007), the role and access management work (0008) and the delegation lifecycle (0009), with code, tests, goldens and documents. **Not pushed, not deployed.**
* **Final `scripts/check-all.ps1` before committing**, run in the foreground with `REQUIRE_DB_TESTS=1` and `-rs`, working tree unchanged except documentation since the earlier passing run: backend **1016 passed**, 0 skipped (494 s); ruff, format, mypy and secret scan clean; frontend typecheck, lint, Prettier, build clean; Vitest **216 of 216**; mocked browser **10 of 10**; script ended "All checks passed." and its **process exit code was 0** (548 s in total). The live browser and migration suites were not re-run because no code, test or migration file had changed since they passed (only documentation was edited afterwards, checked by file timestamps).
* **Scope check at staging:** 90 paths staged, none ignored; no `.env`, key, workbook, CSV, build artefact, cache or customer data; no Phase 8 file; no tracked migration changed (0001 to 0006 identical to the previous commit); the final secret scan was clean and a pattern scan of the staged additions found only a documentation sentence naming `service_role`. Migration 0007 is part of this commit exactly as it was in the working tree (SHA-256 `a330fe3ff805bc9a80c2fa36...`, equal to the value recorded earlier); no independent earlier copy exists, so independent historical integrity is not claimed.
* This section was written after the commit, so the report file shows as modified (uncommitted) in the working tree.

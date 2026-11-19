# Role & Access Management: Final Pre-Commit Review

> **Resolution (added after the review; the review below is otherwise unchanged).** Finding 1 (delegation permissions misdocumented): corrected in `DATABASE_SCHEMA.md`, `DATABASE_MIGRATIONS.md` and `ROLE_REWORK_FINAL_DELIVERY_REPORT.md`; no other document carried the claim. Finding 2 (delegation outliving the Manager membership): fixed by migration `0009_delegation_lifecycle` with database triggers and tests. Finding 3 (composite key): added in 0009. Finding 8 (bundle golden): the delegation role is now in `role_bundles.json`. Findings 4 to 7 and 9 remain documented limitations. Evidence: `ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md`.

> **Read-only review.** The only file written is this report. Nothing was edited, staged, committed, pushed, deployed or migrated; no hosted system was contacted; the local database and the running development environment were not touched.

## 1. Verdict

**No hard blockers.** The working tree is what the reports say it is, nothing sensitive or unrelated is in it, and no Phase 8 work is present. Two things I recommend settling before the commit (section 6): a documentation error about what the delegation role carries, and a decision on whether a delegation should end when the Manager access it belongs to is revoked. Migration 0007's integrity can be shown to be consistent, but **cannot be independently established** (section 3).

## 2. Git state and change inventory

* `HEAD` = `b0d00b84d8802d4f4b4429a9d82c4585e05b223a` (`b0d00b8`, "Phase 7: inventory management"), branch `main`. Nothing staged (0 paths), no stash.
* **39 tracked files modified** (505 insertions, 49 deletions) and **46 untracked files** (about 13,770 lines) before this report; 47 with it. (The acceptance report says "45 untracked files"; that count was taken before `app/core/throttle.py` existed. No other discrepancy.)
* No file is deleted, renamed or mode-changed (`git diff --name-status HEAD` shows only `M`).

| Area | Modified | New |
|---|---|---|
| Backend app | `endpoints/{appointments,inventory,staff}.py`, `router.py`, `cli.py`, `core/permissions.py`, `models/{__init__,role}.py`, `services/{billing,portal_admin,staff}_service.py` | `endpoints/{access,customer_directory}.py`, `core/throttle.py`, `models/customer_link.py`, `schemas/access.py`, `services/{access,customer_directory,legacy_access}_service.py` |
| Migrations | none tracked | `0007_access_hardening`, `0008_role_access_management` |
| Backend SQL and tests | `sql/verify_rls.sql`; 8 existing test files (`phase4_helpers`, `test_phase3_schema`, `test_phase7_migration`, `test_portal_api`, `test_rls_isolation`, `test_schema_constraints`, `test_staff_api`, `test_verify_sql`) | 10 test modules, `access_helpers.py`, `authz_registry.py`, `tests/authz/*.json` |
| Frontend | 12 files (navigation, routes, permissions, i18n, branch switcher, booking and team screens, live-test config and helpers) | `components/access/*`, `pages/access/*`, `pages/access.test.tsx`, `services/accessService.ts`, `types/access.ts`, `i18n/locales/en.access.ts`, `e2e-live/access.spec.ts` |
| Tooling | `scripts/live_stack.py` | none |
| Docs | 5 (`DATABASE_SCHEMA`, `SECURITY_ARCHITECTURE`, `DATABASE_MIGRATIONS`, `TESTING`, `OPEN_QUESTIONS`) | 8 `ROLE_REWORK_*` documents (7 earlier plus this one) |

Existing-test edits are limited to count changes the approved decisions cause (67 tables, 62 Owner permissions, 13 verify checks, permission-bundle diff), customer-to-branch fixture links, and the rewritten D-13 staff-contact test. No test was deleted.

## 3. Migration integrity

* **0001 to 0006:** `git diff HEAD -- backend/alembic/versions` is empty; all six are byte-identical to `HEAD`. **Confirmed.**
* **0007:** SHA-256 `a330fe3ff805bc9a80c2fa36d3f14711f9fd74e1c0fb2d3f72951588093386f7`; it **matches the reported prefix `a330fe3ff805bc9a`**. **However that prefix was recorded by the same assistant, from the same file, in the preceding audit, so the match proves only that the file has not changed since that audit.** It is untracked, so Git holds no earlier copy, and no document or test stores an earlier hash. Supporting but non-independent evidence: the file's modification time (14:42, 18 Nov) precedes the S-1 test report (14:48) and S-1 final review (14:57); it contains no reference to anything introduced in 0008; the S-1 test suites run against it and pass. **Conclusion: integrity since S-1 acceptance cannot be independently established.** If the owner has a hash or a copy from the S-1 review, compare it before committing.
* **0008:** single new revision, `down_revision = "0007_access_hardening"`, single head. Reviewed in full: additive (flags, one table, two permissions, one role, helper functions, policy replacements, an extended guard); no data is deleted or rewritten; legacy roles are flagged, not removed; the downgrade restores the 0007 definitions and refuses when delegation memberships or customer links exist. The tests compare the post-downgrade guard body (statements, ignoring comments and whitespace), policies and triggers with 0007.

## 4. Security, authorization, privacy and audit findings

What I checked by reading the code: the guard trigger and RLS in 0008, `access_service`, `customer_directory_service`, `throttle`, the staff contact rule, the CLI/legacy path and the frontend access pages.

**Confirmed sound**
* Membership guard: no self-edit, last-owner protection with an advisory lock, grant ceiling, Owner-only Owner grants, retired roles refused for application callers, and a non-Owner may touch only delegate-grantable roles (today Staff). Suspend and revoke fall under the same rule, so a delegate cannot reduce a Manager or Owner. Branch scope of a delegate is enforced by the RLS policies (`has_permission(org, branch, 'user.manage_staff')` plus `role_grantable_by_delegate`) and again in the service.
* Revoked memberships cannot be reactivated (`reactivate` is allowed only from `suspended`).
* Delegation can be granted and revoked only by an Owner (service check; the guard independently refuses a non-Owner touching the delegation role).
* Customer visibility is branch-limited through `customer_in_my_branches`, which always compares against the customer's own organisation. Lookup is exact, minimal, capped at 3, audited by hash, and now rate-limited (20 per person per 10 minutes).
* Access history (`access.*`, `membership.granted`) is Owner-only in the audit policy.
* Frontend: no raw HTML injection, no secrets or tokens stored, role options come from the server, confirmation dialogs are keyboard-safe. The server remains the authority for every rule.

**Findings (none is a blocker)**

| # | Severity | Finding | Suggested handling |
|---|---|---|---|
| 1 | Medium (documentation, factual) | `DATABASE_SCHEMA.md`, `DATABASE_MIGRATIONS.md` and `ROLE_REWORK_FINAL_DELIVERY_REPORT.md` say the delegation role carries `user.manage_staff` **and `staff.contact.read`**. The migration and its test give it `user.manage_staff` and **`user.read`** only. A delegate sees staff contact details only because they are also a Manager. | Correct the three documents before committing (read-only review, so not changed here). |
| 2 | Medium-low (behaviour) | A delegation does not depend on the Manager access it was granted for. If an Owner revokes or suspends only the Manager membership (the per-membership actions allow it), the delegation membership stays active and still gives `user.manage_staff` and `user.read` at that branch: the person could keep granting, suspending and revoking Staff access there. Suspending or revoking the whole person is unaffected. No test covers this combination. | Decide: end the delegation automatically (or refuse delegated actions without an active Manager membership at that branch) and add a test, or accept and document that the Owner must revoke both. |
| 3 | Low (integrity hardening) | `customer_branch_links` references `customers(id)` alone, not `(organization_id, id)`. The insert policy checks only the caller's own organisation and branch, so a link row that mixes a customer from another organisation could be written if a backend bug allowed it. I traced the read paths: every function compares the link's organisation with the customer's own organisation, so this creates no cross-tenant read. | Follow-up: composite foreign key in a later migration. |
| 4 | Low (expected, documented in spirit) | Until legacy accounts are migrated, a Receptionist or Accountant holding an organisation-wide membership keeps organisation-wide customer visibility (`has_permission(org, NULL, 'appointment.read')`). D-07's branch limit therefore fully applies only after the legacy migration. | State this in the owner hand-over; it follows from "no automatic remap". |
| 5 | Low (operational) | The lookup limit is per API process and per person (20 per 10 minutes, in-memory, never pruned of empty keys). Many workers multiply it; a busy front desk could reach it. | Owner may tune the number; shared counter if deployed with many workers. Already listed in the acceptance report. |
| 6 | Low (known) | Staff contact masking is API-level; the database returns the columns to anyone who can read the staff row. Unassigned staff are visible to any delegate of the organisation (needed to create staff), with contact masked by the API. | Already documented; keep the wording "API-level" in every document. |
| 7 | Low (known) | `find_profile_by_email` lets Owners and delegates learn whether a platform account exists for an exact e-mail, even outside their organisation; permissioned, audited, rate-limited. | Already documented. |
| 8 | Info | `role_bundles.json` (the approved permission golden) has no entry for `delegate_staff_admin`; its bundle is asserted only in the migration test. | Optional: add it to the golden. |
| 9 | Info | The database actor identity is still set by the backend; PostgreSQL does not verify it (S-1 limitation, unchanged). | Keep stating it. |

Audit concerns: audit rows for access changes are written by the database trigger with before and after values, are immutable, and application callers cannot forge `access.*` rows (S-1 guard retained). Lookup audit rows store only a hash of the searched value.

## 5. Secrets and data exposure

* Repository secret scan (`scripts/check_secrets.py`, read-only): "No credentials detected in files that would be committed."
* No `.env`, key, certificate, spreadsheet, CSV or archive is tracked or untracked; only the three `.env.example` templates are tracked (unchanged). `.env`, `assets/`, `dist*`, `test-results`, caches and `node_modules` are ignored by Git and not part of the change set.
* A pattern scan of every untracked file for bearer tokens, `sb_secret_`, `service_role` and private-key headers found nothing.
* Test data is synthetic (`example.test` addresses, invented names and numbers). The only compiled caches that matched a text search are ignored `__pycache__` files.

## 6. Blockers and pre-commit recommendations

* **Blockers: none.**
* **Fix before commit (small):** finding 1 (three documents misstate the delegation role's permissions).
* **Owner decision before or soon after commit:** finding 2 (delegation outliving the Manager membership). It is not exploitable by anyone who is not already a trusted, Owner-selected Manager, and an Owner can revoke the delegation, but the behaviour is surprising.
* **Optional before commit:** finding 8. Findings 3 to 7 can be follow-ups.
* If an independent copy or hash of 0007 exists, compare it (section 3).

## 7. Recommended commit scope

Commit everything in the working tree as one change, because S-1 and the 0008 work share files (`permissions.py`, `role.py`, `verify_rls.sql`, the registry and several tests) and a clean split would need hand-edited partial files that were never tested on their own. Suggested message: "Role & access management: S-1 hardening and migration 0008 (four-role model, delegation, branch-limited customers, legacy tooling)". Include the 47 new files and 39 modified files as listed; exclude nothing; no ignored folder needs attention. If the owner prefers two commits, the only safe split is S-1 first (0007, its tests and its documents) followed by the rest, and the S-1 commit must be rebuilt and re-tested separately. Do not push until repository privacy, credential rotation and push approval from the earlier phases are settled.

## 8. Confirmation of no change

I changed no existing file, created exactly one file (this report), staged nothing, committed nothing, pushed nothing, deployed nothing, ran no migration, opened no connection to any database or hosted service, and did not stop, restart or modify the running local development environment. Commands used were read-only (`git` status, diff, log and listing, `sha256sum`, `grep`, file reads, and the repository's secret scanner, which only reads files).

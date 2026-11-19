# Role Rework Stage S-1: Final Security Review and Acceptance Checks

> **Status: review complete, S-1 corrected where the evidence required it, local and UNCOMMITTED, awaiting owner approval.** Only S-1 was touched. No S-2, no Phase 8, no role retirement, no permission-bundle change, no hosted database, no commit or push. Synthetic data only. Everything below was run; nothing is claimed that was not.
> Companion documents: [ROLE_REWORK_PROPOSAL.md](ROLE_REWORK_PROPOSAL.md) (Section 18), [ROLE_REWORK_S1_TEST_REPORT.md](ROLE_REWORK_S1_TEST_REPORT.md) (first S-1 run).

## Summary

| # | Item | Outcome |
|---|---|---|
| 1 | Operator CLI bypass | Bypass was broader than necessary in **three** ways; all three corrected without weakening bootstrap or recovery |
| 2 | Actor identity and audit integrity | **One real bypass found and fixed** (audit forgery via a caller-created temporary trigger). The restricted role can still choose its identity setting: a **known limitation, now asserted by tests, not fixed** |
| 3 | RR-01 | Resolved: the own-record rule is now permission-based (consistent with the API); first-version rule was too strict and was replaced |
| 4 | Live browser suite | **53 of 53 passed** on a clean stack running the S-1 migration and code |
| 5 | Migration date and ordering | Intentional (project convention); chain verified; filename kept |
| 6 | Regression | `check-all.ps1` **All checks passed**; backend **936 passed** |

**Is S-1 ready for owner approval? Yes, with the limitation in Section 2C stated plainly** (the database does not verify identity independently of the backend). Details and remaining limitations at the end.

---

## 1. Operator CLI bypass review

**Commands and code paths** (`backend/app/cli.py`; the CLI uses `admin_connection()`, an owner-level connection that never runs `SET ROLE` and never sets an application identity):

| Command | Writes memberships? | Notes |
|---|---|---|
| `grant-role` | **Insert only** | the only command that touches memberships; can grant any role (including `owner`) to anyone |
| `create-organization`, `create-branch` | no | organization/branch rows and their audit rows only |
| `import-catalogue / -products / -mappings`, `notify-upcoming` | no | |
| *(none)* | - | **There is no CLI command to suspend, revoke, demote or change a membership.** Only raw SQL can. |

**What the exemption bypassed (first S-1 version):** every protection of the membership guard trigger (self-edit, last owner, grant ceiling, org-wide check, owner-only owner grant) for *any* caller without an application identity. The audit trigger is **not** bypassed (operator changes are audited); the audit-immutability triggers are not bypassed.

**Was it limited to bootstrap and recovery? No, it was broader than necessary in three ways:**

| Finding | Evidence | Correction |
|---|---|---|
| (a) Raw SQL by an operator could suspend or demote the **last active owner** by accident | test at the previous version: allowed | The last-owner protection now applies to operators too. Recovery still works: add the replacement owner first, then remove the old one. To orphan an organization **on purpose**, the operator sets the transaction-local `salonos.allow_last_owner_removal = 'on'` (break-glass; ignored for application callers) |
| (b) The exemption keyed on "no identity", so the **restricted role with a blank identity** was treated as an operator at trigger level (row-level security still stopped the write) | probe | The trigger now refuses the restricted role without an identity: "the restricted role needs an authenticated identity" (defence in depth) |
| (c) The audit row carried no reliable operator identity | rows had `actor = NULL`, `via = operator` only | Access audit rows now also record `db_user`, the PostgreSQL login (`session_user`), which PostgreSQL verifies |

**Can ordinary operator operations remove the last owner?** `grant-role` cannot (it only inserts). Ad hoc SQL could before; now it is refused unless the break-glass setting is set deliberately.

**Reliable actor identity for operators?** There is **no application-level identity** (actor is NULL by design) and the CLI offers no operator name. What is reliable: `via = 'operator'` (derived from the connection, not claimed) and `db_user` (the PostgreSQL login). If each operator uses a personal login, the trail identifies them; if everyone shares one login it does not. **Recommendation (not implemented, outside S-1):** give operators personal database logins and, optionally, an `--operator` label in the CLI's own audit row. Note the CLI also writes its own `membership.granted` row, so an operator grant produces two rows (`membership.granted` and `access.granted`).

**Bootstrap and recovery are not weakened:** creating the first owner, adding roles, ordinary role/branch/status changes of non-owner memberships and replacing an owner all work as before (`test_operator_bootstrap_and_ordinary_changes_are_unrestricted`, `test_the_operator_cannot_orphan_an_organization_by_accident`).

## 2. Database actor identity and audit integrity

Probed and tested as the **restricted application role** (`salonos_app`) with a transaction-local identity, the real request path. Before/after probe outputs were captured; tests are in `test_access_audit_identity.py` (12) and `test_membership_audit.py` (12).

### A. What PostgreSQL itself prevents
* The restricted role **cannot** create or drop triggers or functions on the protected objects, disable triggers, call the trigger functions directly ("trigger functions can only be called as triggers"), or run DDL on `memberships`/`audit_logs`.
* Audit rows are immutable for **everyone**, including the table owner: `UPDATE`, `DELETE` and `TRUNCATE` are refused.
* A direct audit insert claiming **another** actor is refused by the existing row-level policy (actor must equal the caller).

### B. What the S-1 triggers prevent
* **Direct `INSERT` of an `access.*` row** (even as yourself, even with no identity): refused.
* **Forgery through a caller-created temporary trigger: this was a REAL BYPASS in the first S-1 version.** The restricted role may create `TEMP` tables, functions and triggers; a temporary trigger inserted a forged `access.granted` row at trigger depth 2 and defeated the guard (which relied on `pg_trigger_depth()`): **1 forged row reached the audit log** (probe, before). **Fixed:** the guard is now a SECURITY INVOKER trigger checking `current_user`, i.e. the role executing the INSERT. The legitimate path runs inside a definer function owned by the schema owner; any statement an application caller runs, including from a temporary trigger or temporary SECURITY DEFINER function, runs as the restricted role and is refused (probe after: refused; `test_b_a_caller_created_temporary_trigger_cannot_forge_an_access_row`, both variants).
* **Supplying the actor of a membership audit row:** impossible. The actor is computed inside the trigger; there is no parameter.
* **Writing memberships with no identity under the restricted role:** refused by the trigger (previously only by row-level security). *Correction of an early misreading:* my first probe reported "allowed" for this, but it inserted zero rows (without an identity the role lookup returns nothing); with an explicit role id the trigger refuses.

### C. What depends on the backend honestly setting the identity (NOT independently verified)
**The restricted role CAN set or overwrite the identity setting** (`app.auth_user_id` is an ordinary transaction-local setting). Demonstrated: a session authenticated as a *staff member* switched the setting to the owner's id, suspended a manager (1 row changed) and **the audit row named the owner**. Consequently:
* The database does **not** independently verify who a caller is. Code (or SQL injection) running inside a request could act as another profile, and the audit row would name that profile. This is the already-documented known limitation 4 in `SECURITY_ARCHITECTURE.md`; S-1 did not change it and **does not fix it**.
* Impersonation gains only the impersonated person's own authority, and the S-1 guards still bind that identity (an impersonated owner still cannot edit their own access or remove the last owner): `test_c_impersonation_only_ever_grants_the_impersonated_persons_own_authority`.
* `db_user` identifies the PostgreSQL login, which for application requests is the connection pool's login, not a person.
* **Both facts are asserted by tests** (`test_c_known_limitation_the_restricted_role_can_choose_its_own_identity_setting`) so that any future hardening (for example binding the identity cryptographically per request) must change them knowingly.

## 3. RR-01 resolved: staff provisioning and own-record access

**Provisioning flows (as built):**
1. **Staff record created:** `POST /staff` (`staff.manage`, owner only) creates a `staff_members` row; a login link is optional.
2. **Login linked:** at creation or by `PATCH /staff/{id}` (`user_profile_id`). `staff_service._check_login` requires the profile to hold **an active membership of any role** in the organization.
3. **Staff membership created:** by **no API**; only the operator `grant-role` command (role `staff`, with a branch). The usual order is therefore: person signs in once, operator grants the membership, owner links the login to the staff record.

**Consistency across API and database.** The API decides "my staff record" by the link alone and then requires **permissions** for each self-service action (`attendance.punch` to punch, `leave.request` to ask for leave, `appointment.progress` to progress own appointments). The first S-1 rule required the role key `staff`, which was *stricter* than the API and wrong for "roles are data" (a custom role carrying `attendance.punch` would have lost its own staff record; a manager or owner who is also a stylist would have been refused).

**Final rule (migration 0007 as corrected):**
* staff record = linked login + an active membership carrying `attendance.punch`, `leave.request` **or** `appointment.progress` (in an active organization with an active profile);
* customer record = linked login + an active membership carrying `appointment.request` (the permission every `/portal` route needs).

**Could legitimate staff lose access?**
* Built-in roles: staff, manager, receptionist and owner keep it (each holds at least one of the three permissions). **Accountant-only logins linked to a staff record would not get staff self-service. They never could:** the API already refused them (they hold none of those permissions). Customers keep theirs.
* Custom roles: work like `staff` if they carry one of the permissions.
* Revoked or suspended membership, suspended profile or organization: own-record access ends (verified).
* **Hosted data is unknown** (I never connect). Read-only check for an operator, to run once on the hosted development project: staff records linked to a login whose memberships carry none of the three permissions, and customer records linked to a login without `appointment.request`:

```sql
SELECT 'staff' AS kind, s.id, s.full_name
FROM salonos.staff_members s
WHERE s.user_profile_id IS NOT NULL AND s.status = 'active'
  AND NOT EXISTS (SELECT 1 FROM salonos.memberships m
        JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
        JOIN salonos.permissions p ON p.id = rp.permission_id
        WHERE m.user_id = s.user_profile_id AND m.organization_id = s.organization_id AND m.status = 'active'
          AND p.key IN ('attendance.punch', 'leave.request', 'appointment.progress'))
UNION ALL
SELECT 'customer', c.id, c.full_name
FROM salonos.customers c
WHERE c.user_profile_id IS NOT NULL AND c.status = 'active'
  AND NOT EXISTS (SELECT 1 FROM salonos.memberships m
        JOIN salonos.role_permissions rp ON rp.role_id = m.role_id
        JOIN salonos.permissions p ON p.id = rp.permission_id
        WHERE m.user_id = c.user_profile_id AND m.organization_id = c.organization_id AND m.status = 'active'
          AND p.key = 'appointment.request');
```
An empty result means nobody loses own-record access.

**Tests added or updated** (`test_own_record_checks.py`, 31): manager, receptionist and owner who are also stylists keep self-service; a custom role carrying `attendance.punch` keeps it and loses it on revocation; an accountant-linked staff record does not; and a **cross-layer consistency test per built-in role** proving the database answer equals the permission rule the API enforces, for staff and customers (12 parametrised cases).

**Decision recorded** in `OPEN_QUESTIONS.md` (RR-01, resolved, nothing for the owner to decide).

## 4. Live browser suite

* Stopped the local test environment (its synthetic data was reset, as the restart you authorised implies) and started a **clean stack** (`scripts/live_stack.py`): disposable embedded PostgreSQL, real Alembic migrations, real FastAPI backend with RLS, production frontend build, real Chromium. Only sign-in used the documented local stand-in. No hosted service, no real data.
* **Verified the stack ran the S-1 code:** `alembic version = 0007_access_hardening`; the three S-1 triggers present; the stack's own seeding produced 6 database-written `access.*` audit rows.
* **Result: 53 passed (32 desktop + 21 mobile), 0 failed**, the same 53 as before S-1.
* **Real-HTTP check of the portal-settings fix on that stack:** owner, both managers and receptionist: 200; accountant and staff: 403. (The live seed has no customer login; customers are covered by `test_portal_settings_authz.py`.)
* The live stack was stopped afterwards and **your local test environment was restarted on the S-1 code** (same accounts, `ACCOUNTS.txt`; fresh demo data).

## 5. Migration naming and ordering

* **Why 2026-11-22:** the project's convention since migration 0003 is one calendar day per revision file name: 0003 = 11-18, 0004 = 11-19, 0005 = 11-20, 0006 = 11-21, so 0007 = 11-22. Today (system date) is 2026-11-18, and 0004 to 0006 are *already* dated after today. The date is a label, not the calendar date.
* **No effect on behaviour:** Alembic orders revisions only by `down_revision`. Verified: single head `0007_access_hardening`, single base `0001_foundation`, chain `0001 → … → 0006 → 0007`, and **the filename sort order equals the chain order**.
* **Upgrade, downgrade, re-upgrade verified** (`test_access_hardening_migration.py`: seed all six roles at 0006, upgrade, data and bundles identical, downgrade restores the previous function and policy definitions and keeps already-written audit rows, re-upgrade; plus `test_phase7_migration.py`, which downgrades from head through 0007 to 0005).
* **Decision: keep the filename.** Renaming to 11-18 would make the file sort *before* 0004 to 0006 and misleading in a directory listing; nothing is gained. The convention is now written down in `DATABASE_MIGRATIONS.md` and the migration's docstring. The migration was edited in place during this review because it is uncommitted and has only ever been applied to throw-away local databases; **once it is committed or applied anywhere, it must not be edited.**

## 6. Tests and results

| Command | Result |
|---|---|
| `pytest tests/test_own_record_checks.py` | 31 passed (8 failed in the first-run reproduction, before the fix) |
| `pytest tests/test_membership_guards.py` | 31 passed |
| `pytest tests/test_membership_audit.py` | 12 passed |
| `pytest tests/test_access_audit_identity.py` | 12 passed |
| `pytest tests/test_authz_registry.py` | 11 passed |
| `pytest tests/test_portal_settings_authz.py` | 4 passed |
| `pytest tests/test_access_hardening_migration.py`, `tests/test_verify_sql.py` | 1 passed, 8 passed |
| Probe `probe_identity.py` (restricted role) | before: temp-trigger forgery **allowed**; after: **refused** |
| **Live browser suite** (`playwright.live.config.ts`, desktop + mobile) | **53 passed** |
| `scripts/check-all.ps1` (final, after all changes) | **All checks passed** |

`check-all.ps1` detail: secret scan clean; ruff lint and format clean; mypy strict, no issues in 161 files; **backend pytest 936 passed** (834 pre-S-1 + 102 S-1 tests); frontend typecheck, prettier, production build passed; oxlint passed with the same two existing warnings; **Vitest 193 passed**; **stubbed browser tests 10 passed**.

**Failures and fixes during this review:** the first full run failed strict typing in my new test file (`rowcount`); fixed with the repo's `affected_rows` helper and re-run. Three existing tests needed changing because the design changed (the operator unrestricted test, the migration test's function list, and the `verify_rls.sql` structure check content); none weakens a guard. No test is skipped in normal runs. Not run: anything against hosted Supabase (forbidden).

## 7. Files changed (this review, on top of the first S-1 implementation)

| File | Change |
|---|---|
| `backend/alembic/versions/2026_11_22_1000-0007_access_hardening.py` | rewritten (uncommitted): operator last-owner protection with break-glass, refusal of the restricted role without identity, invoker-based forgery guard, `db_user` in audit rows, permission-based own-record rule; `holds_active_role` removed |
| `backend/sql/verify_rls.sql` | check 13 content updated |
| `backend/tests/test_own_record_checks.py` | RR-01 rule, consistency tests (15 → 31) |
| `backend/tests/test_membership_guards.py` | operator, break-glass and blank-identity tests (27 → 31) |
| `backend/tests/test_access_audit_identity.py` | **new** (12) |
| `backend/tests/test_access_hardening_migration.py` | function list |
| `docs/requirements/OPEN_QUESTIONS.md` (RR-01 resolved), `docs/architecture/SECURITY_ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `docs/development/DATABASE_MIGRATIONS.md`, `TESTING.md`, `ROLE_REWORK_PROPOSAL.md`, `ROLE_REWORK_S1_TEST_REPORT.md` | brought in line with the final design |
| `docs/development/ROLE_REWORK_S1_FINAL_REVIEW.md` | this document (new) |

Application code (`app/`) was not changed in this review; the only application change in S-1 remains `portal_admin_service.py`. No frontend file, historical migration, role definition or permission bundle changed. Role bundles and the 176-route matrix still differ from `HEAD` only in `GET /portal-admin/settings`.

## 8. Remaining limitations

1. **The database does not verify identity independently of the backend** (Section 2C). Closing it needs a per-request cryptographic binding of identity (design work for a later hardening stage). Until then the guards and the audit actor are only as trustworthy as the backend that sets the identity setting.
2. **Operators:** no application-level identity and no operator name in the CLI's audit row; attribution depends on personal PostgreSQL logins (`db_user`). Operators can still bypass every guard except last-owner protection, by design (bootstrap and recovery), and can override that one deliberately.
3. **Own-profile rows keyed only by profile id** (customer link requests, privacy requests, notifications) are not gated on membership status. By reading the policies, **not tested**; the API refuses. Candidate for S-2.
4. **The registry's service-layer check** proves the declared permission appears in the code path, not that every execution path enforces it; the behavioural route-by-persona matrix is stage S-6.
5. **Hosted databases:** 0007 has not been applied anywhere hosted; hosted data is unknown (queries above and in the proposal's Appendix A).
6. **Not addressed (later stages or your decisions):** F-01 (no user-management feature), F-06 (customer directory), F-08 to F-13, F-15.

## 9. Is S-1 ready for owner approval?

**Yes.** All six review items are resolved or explicitly bounded; the one real bypass found (audit forgery through a caller-created trigger) is fixed and tested; the full suite, the live browser suite and the static checks pass on the final code; bundles and permissions are unchanged except the intended portal-settings fix. Approval should be given knowing limitation 1 (identity is as honest as the backend) and that the migration is still **uncommitted**. Waiting for your review; **S-2 has not been started.**

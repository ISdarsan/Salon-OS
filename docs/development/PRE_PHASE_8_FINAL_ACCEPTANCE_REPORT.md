# Pre-Phase 8 Final Acceptance Report

Status words: **PASS**, **FAIL**, **BLOCKED**, **NEEDS OWNER DECISION**, **NOT VERIFIED**, **NOT APPLICABLE**. "Offline evidence" means local PostgreSQL, a stand-in identity provider and synthetic data; "hosted evidence" means the real Supabase development project. **No hosted evidence exists, because the hosted project has never been connected.**

## 1. Executive summary

**Phase 8 entry decision: BLOCKED.** One security boundary stops the hosted half of this assignment: **the exposed database password and Supabase secret key have not been rotated** (re-checked in this pass with `python scripts/configure_env.py --dry-run`, which still reports "NOT CONFIGURED: SUPABASE_DB_PASSWORD is still the credential that was exposed earlier"). Everything that does not need the hosted project is complete and verified: the repository is synchronized and clean, migrations 0001 to 0009 are intact, the offline test evidence is complete, the secret scan is clean. A second, independent blocker exists for Phase 8 itself: **its five business decisions (P8-01 to P8-05) are unanswered**, and one cross-module decision (who bills at the front desk now that Receptionist is a retired role) needs the owner. I started no Phase 8 work, made no hosted connection, changed no code and no credential.

## 2. Git and CI status

| Check                                                  | Result                                                                                                                                                                                                                                                                     | Status                                   |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| Branch, local HEAD                                     | `main`, `19df399` (`fix(ci): stabilize GitHub Actions pipeline`)                                                                                                                                                                                                           | PASS                                     |
| Remote `main` (live `git ls-remote`)                   | `19df399`; local equals remote, no upstream drift                                                                                                                                                                                                                          | PASS                                     |
| Working tree                                           | clean (`git status`) at the start of this pass; the only change now is this report (uncommitted)                                                                                                                                                                           | PASS                                     |
| Migrations                                             | nine files, head `0009_delegation_lifecycle` (`alembic heads`); unchanged since `7457b84`                                                                                                                                                                                  | PASS                                     |
| Secret scanner                                         | "No credentials detected in files that would be committed"                                                                                                                                                                                                                 | PASS                                     |
| CI on `19df399`                                        | You reported it green. I **could not observe it**: no GitHub CLI or token here, and the private repository returns 404 unauthenticated                                                                                                                                     | NOT VERIFIED by me (owner-reported PASS) |
| Repository privacy, branch protection, push permission | Owner stated PRIVATE and owner; GitHub's settings are not readable from here                                                                                                                                                                                               | NOT VERIFIED (owner-reported)            |
| Key documents read                                     | POST_ROLE_ACCESS_HOSTED_READINESS_REPORT, ROLE_REWORK_FINAL_ACCEPTANCE_REPORT, CI_STABILIZATION_REPORT, INTEGRATION_ACCEPTANCE, SUPABASE_SETUP, TESTING; critical claims re-verified above (head, table count 67 in `verify_rls.sql` check 4, secret/password usage below) | PASS                                     |

## 3. Credential security status

| Item                                  | Finding                                                                                                                                                                                           | Status                     |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| Database password                     | Used **only** by `scripts/configure_env.py`, which builds `DATABASE_URL` in `backend/.env` (git-ignored); the API and Alembic read `DATABASE_URL`. It is the value the tool refuses while exposed | BLOCKED (rotation pending) |
| Secret / service-role key             | Referenced only by `config.py` (an unused field), the env tool and tests; **no request path or frontend uses it**                                                                                 | BLOCKED (revoke pending)   |
| Dependent variables                   | `SUPABASE_DB_PASSWORD` (root `.env`) feeds `DATABASE_URL`; `SUPABASE_SECRET_KEY` feeds nothing; `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `VITE_*` are public values and do not need rotation   | PASS (mapped)              |
| Other credentials                     | None found needing rotation: no JWT secret configured (asymmetric/JWKS expected), CI uses a throw-away database password only                                                                     | PASS                       |
| `.env` ignored, history clean         | `.env` ignored; all of git history scanned against the actual `.env` values earlier (0 matches); scanner clean today                                                                              | PASS                       |
| Frontend cannot expose server secrets | Only `VITE_`-prefixed variables reach the bundle (no `envPrefix` override); only three `VITE_` variables are read; CI scans the built bundle                                                      | PASS                       |

**Exact rotation sequence (you, in the Supabase dashboard; never paste values anywhere):** (1) Project Settings, Database: reset the database password. (2) Project Settings, API Keys: disable the old secret key (create a new one only if a tool needs it; the app does not). (3) Edit the root `D:\SalonOS\.env` yourself and delete the old values. (4) Run `python scripts/configure_env.py --dry-run`; it must show no "NOT CONFIGURED" line (the secret-key warning disappears once the value is new). (5) Run `python scripts/configure_env.py` to write `backend/.env` and `frontend/.env.local`. Then tell me; I will re-run the dry run and continue. I will not bypass the tool's protection.

## 4. Supabase development configuration

Nothing can be verified without a connection. The exact requirements, derived from the code, are in `SUPABASE_SETUP.md` and the readiness report section 6; the checklist to complete in the dashboard:

| Setting                              | Required value                                                                                                      | Status                                                                        |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| Project                              | the **development** project, synthetic data only                                                                    | NOT VERIFIED                                                                  |
| `SUPABASE_URL`                       | project URL; derives issuer `<url>/auth/v1` and JWKS                                                                | NOT VERIFIED                                                                  |
| Signing keys / JWKS                  | asymmetric preferred; check `/auth/v1/.well-known/jwks.json` (else `/auth/v1/jwks`, else set `SUPABASE_JWT_SECRET`) | NOT VERIFIED                                                                  |
| Email provider, **Confirm email ON** | required, because the API trusts the token's email and does not check `email_verified`                              | NOT VERIFIED (owner action)                                                   |
| Site and redirect URLs               | `http://localhost:5173` (and `http://127.0.0.1:5173` if used)                                                       | NOT VERIFIED                                                                  |
| CORS                                 | backend `CORS_ORIGINS` equals the frontend origin exactly, no `*`                                                   | NOT VERIFIED (configuration written by the tool defaults only after rotation) |
| Data API exposed schemas             | default; `salonos` and `salonos_private` never added                                                                | NOT VERIFIED                                                                  |
| Connection                           | session pooler (port 5432, user `postgres.<ref>`) or direct host; not the transaction pooler for migrations         | NOT VERIFIED                                                                  |
| Dev versus production                | separate projects; this plan is development only                                                                    | PASS (documented)                                                             |

## 5. Migration readiness and execution evidence

**Offline evidence (PASS):** nine migrations, one linear head; 67 application tables (the offline SQL shows 68 CREATE TABLE = 67 + the version table), 184 policies, 67 RLS enabled and forced; `DROP` only as 13 `DROP POLICY` (0008); no `TRUNCATE` statement, data `DELETE`, extension or touch of `auth`, `storage`, `public`; 0007 to 0009 up, down and re-up on disposable databases with S-1 guard body, audit function, policies and triggers compared; composite customer-link key tested; downgrade of 0008 refuses while delegations or links exist. CI runs the full chain on a PostgreSQL 16 service on every push.

**Hosted evidence: none (BLOCKED).** Pre-migration conditions, all **not yet met**: target confirmed as the development project (NOT VERIFIED); a recent backup identified and restorable (the free tier has no point-in-time recovery: take a manual `pg_dump` first; NOT VERIFIED); hosted current version read (`salonos_alembic.alembic_version`; expected empty); SQL preview reviewed (done offline, to repeat against the real target); **your explicit approval of the first hosted migration** (NEEDS OWNER DECISION). The migration will not be run merely because credentials appear. Never `alembic downgrade` or reset the hosted database.

## 6. Database verification (hosted)

BLOCKED. Planned: `alembic current` = `0009_delegation_lifecycle (head)`; 67 tables; functions and triggers (`trg_memberships_guard`, `trg_memberships_audit`, `trg_audit_logs_access_guard`, `trg_memberships_lifecycle_guard`, `trg_memberships_lifecycle_cascade`) present; RLS enabled and forced everywhere; policies compare with the repository; composite keys valid; **the owner role's `rolbypassrls`** (the SECURITY DEFINER triggers rely on it; offline tests model it but it has not been observed on Supabase, NOT VERIFIED). Note: `verify_rls.sql` block A has 13 checks and **none specific to 0008 or 0009**, so those are verified by the acceptance runs below, not by that script.

## 7. RLS and isolation results

| Evidence                                                                                                                                                                                                                                                                              | Status         |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| Offline: RLS isolation suites (organisation, branch, customer, staff, billing, inventory), restricted-role tests, forced RLS on 67 tables, Supabase-shaped database tests, `verify_rls.sql` executes in tests (1016 backend tests passing, 0 skipped, also under a UTC database zone) | PASS (offline) |
| Hosted: `verify_rls.sql` blocks A, B, C, D on the real project                                                                                                                                                                                                                        | BLOCKED        |

## 8. Authentication results

Offline (PASS): JWT verification (signature, `exp`, `iat`, `aud`, issuer, `role`, `alg=none`, HS256 downgrade, forged key, unknown `kid`, real JWKS fetch over HTTP); profile creation and e-mail sync; membership, branch and permission loading per request; suspended and revoked memberships carry no permissions; 401 handling and sign-out in the UI; PKCE, persistence and refresh configured in supabase-js with fake-client tests; the live suite signs in with a stand-in JWKS identity provider (72 tests). Hosted (BLOCKED): sign-up, email confirmation, real sign-in, real token issuance, JWKS retrieval, refresh, logout against Supabase. `email_verified` is not enforced by the backend, so the dashboard setting is mandatory.

## 9. Role-by-role acceptance

| Role                       | Offline                                                                                                                                                                  | Hosted                        |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------- |
| Owner                      | PASS (organisation-wide, all branches, Users & access, history, audit)                                                                                                   | BLOCKED                       |
| Manager (`branch_manager`) | PASS (own branches only, financial permissions kept per D-04, Staff administration only when delegated)                                                                  | BLOCKED                       |
| Receptionist               | PASS for the **retired legacy role** (existing memberships keep working; cannot be newly assigned); see decision D-A in section 13                                       | BLOCKED; NEEDS OWNER DECISION |
| Staff                      | PASS (own record, own schedule; no financial or customer-directory access)                                                                                               | BLOCKED                       |
| Customer                   | PASS (own record and bookings; no other customer visible)                                                                                                                | BLOCKED                       |
| Legacy Accountant          | PASS (existing membership behaviour; no cross-branch access when branch-scoped; org-wide legacy memberships keep org-wide visibility until migrated, no automatic remap) | BLOCKED                       |

## 10. Delegation lifecycle results

Offline PASS: 13 database/API tests plus a migration test and a live browser test: role carries exactly `user.manage_staff` and `user.read` (not `staff.contact.read`); creation needs an active same-person, same-organisation, same-branch Manager; parent suspension suspends dependents in the same transaction; reactivation restores only what the parent suspended; independent suspension and revocation preserved; parent revocation (or role/branch change) revokes permanently; audit rows for parent and delegation; invalid changes rejected (transfer, organisation-wide, no parent). Hosted: BLOCKED.

## 11. Multi-organisation and multi-branch results

Offline PASS: cross-organisation reads and writes, cross-branch access, customer and staff isolation, manipulated organisation and branch IDs, direct API calls without the frontend, suspended and revoked memberships, role switching, and branch-limited customer directory with rate-limited exact lookup, all in the backend suite and in the 72-test live suite (two-branch Manager, branch switcher, forced cross-branch calls). Hosted: BLOCKED. The hosted data set to create (synthetic): organisation A with two branches and organisation B with two branches, an Owner for each, Managers per branch, a delegate, a legacy Receptionist and Accountant (operator CLI), Staff, and two Customers.

## 12. Existing module integration results

| Module                                                                                                                                         | Offline                                                                                                 | Hosted                                           |
| ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| Catalogue and staff (services, hair-length prices, assignments, product mappings)                                                              | PASS                                                                                                    | BLOCKED                                          |
| Scheduling (create, availability, reschedule, cancel, assignment, conflicts, time zones; API timestamps are UTC, fixed in `19df399`)           | PASS                                                                                                    | BLOCKED                                          |
| Customer portal (sign-in, profile, bookings, isolation)                                                                                        | PASS (stand-in identity provider)                                                                       | BLOCKED                                          |
| Billing and membership (bills, payments, GST-inclusive amounts, per-branch GST settings, membership fee, discounts, refund approvals, audit)   | PASS; GST rates and registrations are **not configured** (owner decisions unanswered, nothing invented) | BLOCKED; NEEDS OWNER DECISION for the GST values |
| Inventory (suppliers, purchasing, receipts, batches and expiry, transfers, service consumption, retail sales, ledger, branch isolation, audit) | PASS                                                                                                    | BLOCKED                                          |

## 13. Outstanding business decisions (prioritised)

**Blocks Phase 8 (NEEDS OWNER DECISION):**

1. **P8-01** salary structure (fixed, commission, hybrid) and incentive rules.
2. **P8-02** statutory deductions (PF, ESI, PT, TDS): applicability and who handles them.
3. **P8-03** advances: limits, instalments, recovery, permitted deductions and authorisers.
4. **P8-04** pay cycle and method; record-only or also pay out.
5. **P8-05** expense categories, approval limits, receipt requirement, petty cash practice (also the approval roles).
6. **D-A (cross-module, affects who approves and enters expenses):** decisions C-08, C-09 and C-13 say Receptionist bills, takes payments, gives discounts and approves refunds, and Accountant sees assigned branches. The later four-role model **retires Receptionist and Accountant** and no Staff or Customer permission bundle includes billing. Decide how the front desk works after legacy accounts are migrated: (a) front-desk people become Managers (full manager rights), (b) a new restricted front-desk role is approved (a new role, which the four-role decision currently excludes), or (c) Staff is given billing rights. Until decided, legacy Receptionist and Accountant memberships stay as they are and billing keeps working for them.

**Needed before real use but not Phase 8 (still open from earlier phases):** GST rates, registration and invoice-numbering values per branch (P6), discount and refund limits (P6-06, currently empty by decision T-52), where membership cards are valid (owner setting unset), the P3 to P7 questions still marked open or new in `OPEN_QUESTIONS.md` (about 40 rows), RR-02 invitations, RR-03 session ending, RR-04 legacy account mapping.

## 14. End-to-end test results

| Evidence                                                                                                                      | Result                                                                                                               | Status             |
| ----------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ------------------ |
| Backend (offline, last full run for the current code, including under `PGTZ=UTC`)                                             | 1016 passed, 0 skipped; ruff, format, strict mypy clean                                                              | PASS (offline)     |
| Frontend                                                                                                                      | typecheck, oxlint, Prettier, 216 Vitest tests, production build, 10 stubbed-API browser tests, build credential scan | PASS (offline)     |
| Live browser suite (real FastAPI and PostgreSQL, stand-in identity provider)                                                  | 72 passed (desktop and mobile, one combined run)                                                                     | PASS (offline)     |
| GitHub Actions on `19df399`                                                                                                   | owner-reported green                                                                                                 | NOT VERIFIED by me |
| Real authentication, real development database, hosted multi-organisation and multi-branch tests, hosted module and role runs | not executed                                                                                                         | BLOCKED            |

These results come from earlier runs on the same code (`19df399` changed only CI, the UTC session setting, a test and the lockfile); I did not re-run the suites in this pass because nothing changed and the tree is clean, and none of it is hosted evidence.

## 15. Remaining blockers

1. Credential rotation (database password, secret key): **BLOCKED, owner action**.
2. Supabase development project and Authentication settings (email confirmation ON, URLs, exposed schemas, JWKS location): **BLOCKED, owner action**.
3. Backup and explicit approval for the first hosted migration: **NEEDS OWNER DECISION**.
4. Hosted verification (RLS script, `BYPASSRLS` on the owner role, authentication, roles, delegation, isolation, modules): **BLOCKED** until 1 to 3.
5. Phase 8 decisions P8-01 to P8-05 and decision D-A: **NEEDS OWNER DECISION**.
6. Independent observation of the CI result: **NOT VERIFIED** (needs `gh auth login` or your confirmation).

## 16. Final Phase 8 entry decision

| #   | Entry condition                                 | Status                                   |
| --- | ----------------------------------------------- | ---------------------------------------- |
| 1   | CI green on the latest relevant commit          | NOT VERIFIED by me (owner-reported PASS) |
| 2   | Repository synchronized and clean               | PASS                                     |
| 3   | Exposed credentials rotated                     | BLOCKED                                  |
| 4   | Development Supabase configuration verified     | BLOCKED                                  |
| 5   | Migrations 0001 to 0009 applied safely (hosted) | BLOCKED (offline PASS)                   |
| 6   | Hosted RLS verification                         | BLOCKED                                  |
| 7   | Real authentication works                       | BLOCKED                                  |
| 8   | JWT verification works (hosted)                 | BLOCKED (offline PASS)                   |
| 9   | Email confirmation enforced                     | BLOCKED                                  |
| 10  | Owner and Manager permissions (hosted)          | BLOCKED (offline PASS)                   |
| 11  | Receptionist permissions                        | BLOCKED; NEEDS OWNER DECISION (D-A)      |
| 12  | Staff permissions                               | BLOCKED (offline PASS)                   |
| 13  | Customer isolation                              | BLOCKED (offline PASS)                   |
| 14  | Legacy Accountant behaviour                     | BLOCKED (offline PASS)                   |
| 15  | Delegation lifecycle                            | BLOCKED (offline PASS)                   |
| 16  | Multi-organisation isolation                    | BLOCKED (offline PASS)                   |
| 17  | Multi-branch isolation                          | BLOCKED (offline PASS)                   |
| 18  | Existing module integration                     | BLOCKED (offline PASS)                   |
| 19  | End-to-end acceptance (hosted)                  | BLOCKED                                  |
| 20  | Phase 8 decisions resolved                      | NEEDS OWNER DECISION                     |

**Phase 8: BLOCKED.** No condition was waived. Of the 20 conditions, 1 is PASS (repository synchronized and clean), 1 is owner-reported only (CI), 1 needs owner decisions (20), and 17 are blocked by the hosted prerequisites (the offline halves of 5, 8, 10 and 12 to 18 are PASS).

## 17. What I need from you, in order

1. Rotate the two credentials and update the local `.env` yourself (section 3), then say "rotated".
2. In the dashboard: confirm the development project, switch **Confirm email ON**, set the URLs, check Exposed schemas (section 4).
3. Take a manual database dump of the project and tell me when it exists; then explicitly authorize the first hosted migration (I will first re-run the dry run, the offline SQL preview and the pre-migration checks).
4. Answer P8-01 to P8-05 and decision D-A (section 13).
5. Optionally install the GitHub CLI and run `gh auth login` so I can read CI runs myself.

After 1 to 3 I will run the hosted verification and the acceptance runbook (readiness report section 10, extended by sections 9 to 12 above) with synthetic accounts, and update this report with hosted evidence.

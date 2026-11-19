# Post Role & Access: Hosted Development Readiness Report

> **Updated 2026-11-19 (second pass).** Local, offline work only. Nothing was pushed, committed, deployed or migrated; **no hosted service or database was contacted**; the local `.env` was not changed; no secret value was printed (variable names and statuses only); no application code or migration was modified. The only network request in either pass was one unauthenticated GitHub repository-visibility check (first pass).
>
> **Statuses:** READY, NEEDS ATTENTION, BLOCKED, DEFERRED BY USER. **Evidence** was run or read in this session; **assumption** is labelled.

## 0. Headline

**Credential readiness: BLOCKED (rotation DEFERRED BY USER).** `python scripts/configure_env.py --dry-run` (run again in this pass) reports all four variables present, names only, and "NOT CONFIGURED: SUPABASE_DB_PASSWORD is still the credential that was exposed earlier - rotate it first", plus a warning that the secret key is the exposed one. I did not bypass or weaken that protection. Everything that does not need the hosted project is ready: the code, the migrations (offline), the tests and the procedures below. **No hosted connection may be made until rotation is done** (section 9).

| Area | Status |
|---|---|
| Hosted credential readiness | **BLOCKED** (rotation **DEFERRED BY USER**) |
| Local code, tests, configuration tooling | READY |
| Migrations 0001 to 0009, offline review | READY (hosted behaviour not verifiable until a connection is allowed) |
| Authentication code | READY (real Supabase sign-in not verifiable until a connection is allowed) |
| Hosted procedure documents | READY (corrected in this pass) |
| Supabase project and Auth settings | NEEDS ATTENTION (your dashboard work, section 6) |

## 1. Completed documentation corrections

| Document | Correction | Status |
|---|---|---|
| `INTEGRATION_ACCEPTANCE.md` | Re-based on migrations 0001 to 0009: title and banner; rotation marked deferred; additive-migration claim rewritten (13 `DROP POLICY`, no other drop, role-flag and backfill `UPDATE`s, 5,009-line offline SQL, 68 CREATE TABLE = 67 tables + version table, 184 policies, 67 RLS enabled and forced); head `0009_delegation_lifecycle`; verify block A is 13 checks and 67 tables (was 12 and 40); owner membership carries 62 permissions (was 7); backup step before migrating; email confirmation required; evidence table refreshed (git, 1016 backend tests, 216 Vitest, 72 live; old per-phase SQL rows kept and labelled historical); GitHub section updated; pointer to this report's acceptance checklist | READY |
| `SUPABASE_SETUP.md` | Status paragraph; rotation marked deferred with the risk stated; email confirmation required; migration section lists 0001 to 0009, 67 tables, backup and no-downgrade rule; post-migration SQL checks extended (head, table count, owner `bypassrls`); verify blocks A to D; Users & access and `legacy-report` mentioned | READY |
| `ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md` | Stale banner "HEAD is `b0d00b8`" replaced: the work is committed as `9617101` on top of `b0d00b8`, with a note that the text was written before the commit | READY |
| Cross-checks | Every number I wrote was taken from the repository in this session: table and policy counts from the offline SQL, 13 verify checks and "67 tables" from `verify_rls.sql`, 62 owner permissions from `role_bundles.json`, test counts from the test runs below. Search found no remaining `0004`, `40 tables`, `12 rows`, `f22bcb8` or `7 permissions` outside rows marked historical | READY |

Found while checking (not changed): `verify_rls.sql` has no check specific to migrations 0008 and 0009 (their behaviour is covered by the test suites and the acceptance checklist); `.env.example` at the repository root is empty by design while the real secrets file also sits at the root (NEEDS ATTENTION: use `scripts/configure_env.py` to produce `backend/.env` and `frontend/.env.local`).

## 2. Local checks and results

| Check | Result | Status |
|---|---|---|
| `python scripts/configure_env.py --dry-run` | All four root variables present (names only). Plan: `backend/.env` and `frontend/.env.local` would be written, the secret key is never copied. **NOT CONFIGURED: database password is the exposed one**; secret key warning | **BLOCKED** (as designed) |
| Variable validity | Presence verified by the tool; names match the code and the example files (`tests/test_environment_variables.py` passes); formats are accepted by the tool; **validity of the values against a real project cannot be checked offline** | READY (names), not verifiable (values) |
| Configuration, JWT, environment, Supabase-shaped, verification-SQL, health and 0007 to 0009 migration suites (`REQUIRE_DB_TESTS=1`, `-rs`) | **71 passed**, 0 skipped | READY |
| Secret scan (`scripts/check_secrets.py`) | "No credentials detected in files that would be committed" | READY |
| Full `scripts/check-all.ps1` on the current tree | **All checks passed**; wrapper exit code **0**. Backend: ruff lint, ruff format, strict mypy, secret scan clean; **1016 passed, 0 skipped** (369 s, `REQUIRE_DB_TESTS=1`, `-rs`). Frontend: typecheck, oxlint, Prettier, production build clean; **Vitest 216 of 216**; mocked browser suite **10 of 10**. (The live browser suite and the migration upgrade/downgrade suites were not re-run as part of this: no code, test or migration changed since they passed; the migration suites were re-run separately, see above.) | READY |
| Documentation cross-reference | Section 1 | READY |

## 3. Git status (end of this pass)

* Branch `main`, `HEAD` `9617101 feat(access): complete role and access management`; `origin/main` is `b0d00b8` (the role and access commit is local only; no upstream configured). Nothing staged.
* Working tree (uncommitted, documentation only):
  * `M` docs/development/INTEGRATION_ACCEPTANCE.md
  * `M` docs/development/ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md
  * `M` docs/development/SUPABASE_SETUP.md
  * `??` docs/development/POST_ROLE_ACCESS_HOSTED_READINESS_REPORT.md
* No application code, migration, test, configuration or `.env` file was changed in this pass. Migrations 0001 to 0009 are unchanged since the commit.

## 4. Offline migration readiness (0001 to 0009)

Evidence: `alembic upgrade head --sql` with a dummy URL (no connection) produced 5,009 lines for all nine migrations. Content scan: no `auth.`, `storage.` or `public.` reference, no `CREATE EXTENSION`, no data `DELETE`, no `TRUNCATE` statement (the only match is a trigger forbidding truncation of `audit_logs`), `DROP` only as 13 `DROP POLICY` (0008 replacing policies); `UPDATE` only for the 0008 role flags and label, the 0009 delegation backfill and logic inside functions. 67 tables have RLS enabled and forced. Disposable-database evidence: 0007, 0008 and 0009 upgrade, downgrade and re-upgrade pass with the S-1 guard body, audit function, every policy and every trigger compared (71 tests re-run in this pass).

| Item | Status |
|---|---|
| 0001 to 0006 (context): `CREATE ROLE salonos_app NOLOGIN NOBYPASSRLS NOINHERIT` and `GRANT ... TO current_user` need `CREATEROLE` on the owner role | READY. Assumption: the hosted `postgres` role has it; `tests/test_supabase_like_environment.py` (passing) models a non-superuser owner with CREATEROLE and BYPASSRLS |
| 0007 access hardening: three functions, three triggers; relies on custom setting `app.auth_user_id`, advisory locks, `current_setting('role')`, `current_user`; SECURITY DEFINER functions write `audit_logs` and read protected tables, which assumes the owner role bypasses forced RLS | READY offline. Assumption to verify on the first hosted run: `rolbypassrls = true` for the migrating role (SUPABASE_SETUP §5 gives the query) |
| 0008: one table (`customer_branch_links`, RLS enabled and forced), role flags and label, two permissions, delegation role, extended guard, 13 policy replacements, helper functions | READY offline |
| 0009: one column (default false), two triggers, three functions, composite foreign key (the upgrade fails loudly on a row that mixes organizations; impossible on an empty database) | READY offline |
| Application of the whole chain: one transaction, 0001 to 0009, on a database expected to hold no SalonOS objects (project memory records no hosted migration) | READY. Check `salonos_alembic.alembic_version` first if unsure |
| No extension, no superuser, no dashboard SQL needed | READY |
| Backup and rollback | READY as procedure: manual dump before migrating (free tier has no point-in-time recovery); a failed upgrade leaves nothing behind (one transaction); **never `alembic downgrade` on the hosted database**; recovery from a bad state is restore-from-dump or delete and recreate the development project (synthetic data only) |
| Hosted execution | **BLOCKED** by credential rotation (deferred) |

## 5. Authentication readiness

| Capability | Evidence | Status |
|---|---|---|
| JWT verification | `core/security.py`: JWKS (ES256/RS256/EdDSA) by default, HS256 only with a configured legacy secret, `none` rejected, `exp`, `sub`, `aud`, `iat` required, issuer checked when `SUPABASE_URL` is set, `role` must be `authenticated`; 52 JWT, config and health tests re-run and passing in this pass | READY |
| Login, sign-up, logout, refresh | supabase-js with PKCE, session persistence and auto-refresh; API client signs out on 401 `token_expired` / `invalid_token`; route guards; fake-client tests | READY (code) |
| Profile and membership resolution | First request creates the profile (audited) and syncs the e-mail; memberships and permissions loaded from the database on every request; branch and organisation headers are validated, never trusted | READY |
| Suspended and revoked access (including suspended delegations) | Active memberships only carry permissions; next request is denied; an issued token still verifies until expiry (limitation, needs the identity provider) | READY as designed |
| Email claim | Copied as given, `email_verified` not checked: **Supabase email confirmation must be ON** | NEEDS ATTENTION (dashboard setting) |
| JWKS location and real sign-in | Cannot be checked without contacting the project | **BLOCKED** (deferred rotation) |
| Second authentication system / weakened RLS | None; no authorization or RLS rule was changed in this pass | READY |

## 6. Hosted setup instructions (offline-prepared; do not execute before section 9 is complete)

**6.1 Supabase project checklist (dashboard, you):** dedicated development project, synthetic data only, note the region; Settings, Data API, Exposed schemas: leave the default, never add `salonos` or `salonos_private`; Database, Backups: note the tier (free has no point-in-time recovery).

**6.2 Authentication checklist (dashboard, you):** Email provider enabled; **Confirm email ON**; minimum password length 8 or more; Site URL `http://localhost:5173` and redirect URLs `http://localhost:5173/**` (and `http://127.0.0.1:5173` if used); signing keys: prefer asymmetric (Authentication, JWT Keys); sign-ups on for the synthetic test accounts (turn off later; there is no invitation feature, so a person must sign in once before an Owner can give them access).

**6.3 Environment variable reference (names only, never values)**

| File (git-ignored) | Variable | Notes |
|---|---|---|
| `backend/.env` | `ENVIRONMENT` (`local`, `staging`, `production`), `LOG_LEVEL` | `/docs` and `/openapi.json` are hidden only in `production` |
| | `CORS_ORIGINS` | exact frontend origin, comma-separated, no `*` |
| | `DATABASE_URL` | `postgresql+psycopg://` owner role, password URL-encoded; session pooler (port 5432, user `postgres.<ref>`) or direct host; not the transaction pooler for migrations |
| | `DB_APP_ROLE` (`salonos_app`), `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | defaults are fine |
| | `SUPABASE_URL` | derives issuer and JWKS URL |
| | `SUPABASE_JWKS_URL` | only if the JWKS check shows a non-default path |
| | `SUPABASE_JWT_SECRET` | only for a legacy HS256 project |
| | `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY` | reference only / leave blank; the API never uses the secret key |
| `frontend/.env.local` | `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` | public values only |
| root `.env` | `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_DB_PASSWORD` | input to `scripts/configure_env.py` only; never committed |

**6.4 Generating configuration:** after rotation, edit the root `.env` yourself, run `python scripts/configure_env.py --dry-run` (expect no "NOT CONFIGURED"), then `python scripts/configure_env.py`.

**6.5 JWKS / JWT verification (after rotation):** run the two-URL check in `INTEGRATION_ACCEPTANCE.md` §4.2 (`/auth/v1/.well-known/jwks.json`, else `/auth/v1/jwks`); keys found means nothing to do (or set `SUPABASE_JWKS_URL`); none at both means a legacy project (set `SUPABASE_JWT_SECRET` or switch to asymmetric keys). Then the real sign-in procedure, §5 of that document, including the decoded token header and claims check.

**6.6 Migration execution:** preview offline (INTEGRATION_ACCEPTANCE §4.3, with the corrected expectations), take a manual dump, `python -m alembic upgrade head` from `backend`, expect `python -m alembic current` to print `0009_delegation_lifecycle (head)`. Stop on any error and do not retry blindly.

**6.7 RLS verification:** `backend/sql/verify_rls.sql` blocks A (13 checks, all PASS), B, then (after the first tenant exists) C with an owner's Auth user id, optionally D; plus the SQL queries in `SUPABASE_SETUP.md` §5.

**6.8 Frontend and backend connection:** `uvicorn app.main:app --port 8000` (add `--reload` for development) and `npm run dev`; `GET /api/v1/ready` must say `ready`; frontend at `http://localhost:5173` with `CORS_ORIGINS` set to the same origin.

**6.9 Backup and recovery:** manual `pg_dump` before every migration; synthetic data only, so the fallback is recreating the development project; never downgrade the hosted database.

**6.10 First tenant:** `python -m app.cli create-organization`, `create-branch` (twice), sign in once, `grant-role --role owner`; then use Users & access for everything else.

## 7. Remaining blockers

| # | Blocker | Status |
|---|---|---|
| 1 | Exposed database password and secret key not rotated | **BLOCKED**, **DEFERRED BY USER** |
| 2 | Supabase project and Auth settings not yet confirmed (section 6.1, 6.2) | NEEDS ATTENTION (your dashboard work) |
| 3 | GitHub repository privacy not confirmed (an unauthenticated API request returns 404, which does not distinguish private from missing) | NEEDS ATTENTION before any push |
| 4 | Real Supabase sign-in, JWKS path, hosted migration and `verify_rls.sql` results | **BLOCKED** until 1 and 2 |
| 5 | Documentation corrections of this pass are uncommitted | NEEDS ATTENTION (awaiting your commit instruction) |

## 8. Deferred credential rotation risk

You decided on 2026-11-19 to rotate at the end of the project. This is recorded as an **accepted, outstanding security risk**: the exposed database password gives owner access to the project's database and the exposed secret key bypasses RLS. Mitigations while deferred: the values stay only in the git-ignored root `.env`; the application never uses the secret key; the tooling refuses to build a connection string from the exposed password; no hosted connection or migration is permitted; the project must hold synthetic data only. The risk does not shrink with time: if the project is reachable, the exposure stands. **Rotation is required before the first hosted connection, not only "at the end"**, because the first hosted step is a migration with that password (section 9). Credentials to rotate: the database password (used only in `backend/.env` `DATABASE_URL`) and the secret key (not used by the app; revoke it). The URL and publishable key are public and need no rotation. Nothing was rotated, deleted or modified by this assessment.

## 9. Exact actions required before the first hosted database connection

1. Reset the Supabase database password; disable or delete the old secret key (create a new one only if a tool needs it, and do not copy it into the app).
2. Edit the root `.env` yourself with the new values (do not paste them anywhere); run `python scripts/configure_env.py --dry-run` and confirm there is no "NOT CONFIGURED" line; then `python scripts/configure_env.py`.
3. In the dashboard: confirm the project is the development one, Confirm email ON, URLs set, Data API exposed schemas unchanged (no `salonos`).
4. Run the JWKS check (6.5) and set `SUPABASE_JWKS_URL` or the legacy secret only if needed.
5. Take a manual database dump; preview the SQL offline; then `alembic upgrade head`; verify `0009_delegation_lifecycle (head)`; run `verify_rls.sql` blocks A and B.
6. Create the synthetic tenants and accounts and walk the acceptance checklist (section 10).
7. Confirm the GitHub repository is private before any push (no push is part of this plan).

## 10. End-to-end acceptance checklist (synthetic accounts and data only)

**Setup (once the credentials are rotated):** apply migrations (section 10); create `dev-test-org` with two branches, and a second organisation (`dev-other-org`, one branch) with its own owner, using `python -m app.cli create-organization / create-branch`; create these Auth users (use obviously fake addresses you control), sign each in once, then grant with `grant-role` / the Users & access screen: Owner (org A), Manager A1, Manager A2, Staff A1, Customer (portal), Legacy Accountant (operator CLI, `accountant` role, organisation-wide), Delegate (a Manager at A1 given Staff administration by the Owner through the screen), and Owner of org B. Seed a few synthetic customers, services and staff through the application. Tick each line.

| # | Persona | Check | Expected |
|---|---|---|---|
| 1 | Anyone | Call any API route with no token, a malformed token, an expired token, a token for another project | 401 each; the UI returns to sign-in with a session message |
| 2 | Anyone | Sign in, wait for token refresh, keep working | No unexpected sign-out; refresh works |
| 3 | New user | Sign in with an account that has no membership | "No access" page; no data in any call |
| 4 | Owner A | Sees both branches, all staff with contact details, Users & access, Legacy accounts, access history, audit log | All visible |
| 5 | Owner A | Add person (exact e-mail, account must have signed in once) as Manager A1, then as Staff | Access appears; history shows `access.granted`; the next request of that person reflects it |
| 6 | Owner A | Try to suspend self; try to remove the only Owner | Refused |
| 7 | Manager A1 | Branch switcher shows only A1; own-branch staff contact visible; A2 data absent; forced calls with branch A2 ids | 403/404, never data |
| 8 | Manager A1 | Users & access link absent; `/access` route and API | No screen; 403 |
| 9 | Manager A1 | Customer directory only A1 customers; exact lookup finds an A2 customer with minimum fields; the 21st lookup in 10 minutes | Directory limited; minimal result; 429 |
| 10 | Staff A1 | Own schedule, attendance, leave only; no staff list, no financial screens, no Users & access | Matches role |
| 11 | Customer | Portal only: own bookings and profile; direct calls to staff or billing routes | 403 |
| 12 | Legacy Accountant (org-wide) | Existing reports and billing views still work; cannot be newly assigned (try assigning the retired role in the UI/API) | Works until migrated; new assignment refused |
| 13 | Owner A | Legacy accounts: dry run, confirm one person with branch, apply | Manager access created, old access revoked not deleted; unconfirmed person untouched |
| 14 | Delegate (A1) | Sees Staff access only; adds a Staff person in A1; cannot add a Manager or Owner, cannot act in A2, cannot touch own access, cannot see history | As stated |
| 15 | Owner A | Suspend only the delegate's **Manager** membership | Delegate's next call 403; delegation row shows Suspended; no Reactivate on the delegation |
| 16 | Owner A | Reactivate that Manager membership | Delegation active again; delegate works |
| 17 | Owner A | Revoke the delegation on its own, then suspend and reactivate the Manager membership | Delegation stays Revoked |
| 18 | Owner A | Revoke the Manager membership of a delegate | Delegation Revoked; calls refused; re-granting the delegation is refused until an active Manager exists |
| 19 | Owner B | Cannot see org A organisation, branches, staff, customers, audit, users; forced calls with org A ids | 403/404; list calls empty |
| 20 | Delegate or Manager of org A | Use org B ids in headers and paths | Refused |
| 21 | Owner A | Audit log: every change above recorded (`access.*`, `report.viewed`, lookups); a Manager cannot read `access.*` rows; no screen or API can edit or delete audit rows | As stated |
| 22 | Operator | Run `backend/sql/verify_rls.sql` blocks A, B, then C for an owner's Auth user id | All PASS |
| 23 | Operator | `python -m app.cli legacy-report --org dev-test-org` | Dry-run listing only |
| 24 | Everyone | Sign out on one browser, call the API with the old token | Token still verifies until expiry (documented limitation); next sign-in required in the UI |

---

## Appendix: security audit findings from the first pass (still valid)

### Findings table

| # | Finding | Location | Risk | Why it matters | Remediation | Status |
|---|---|---|---|---|---|---|
| S1 | Previously exposed credentials are still the ones in the local `.env` | root `.env` (names: `SUPABASE_DB_PASSWORD`, `SUPABASE_SECRET_KEY`) | **High** | An exposed database password (owner role) or secret key (bypasses RLS) gives full access to the hosted project | Rotate before use (section 4). The app tooling already refuses the old password | **BLOCKED**, DEFERRED BY USER |
| S2 | The real secrets file lives at the repository root while the backend reads `backend/.env` | root `.env` vs `backend/app/core/config.py` (`env_file=".env"` relative to the working directory) and `backend/.env.example` | Medium (operational) | The root `.env` is not read by the API; a developer might copy real values into a tracked-looking location | Keep the existing flow: `python scripts/configure_env.py` writes `backend/.env` and `frontend/.env.local` (both git-ignored) from the root file without printing anything and without copying the secret key | NEEDS ATTENTION |
| S3 | Frontend carries only public values | `frontend/src/config/env.ts` reads `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` only; no secret or service key reference anywhere in `src/`; the secret scanner can also scan a built bundle (`--path`) | Low | A secret in the browser bundle is irrecoverable | Keep; scan `dist` once after the first hosted build | READY |
| S4 | Backend uses the Supabase secret key nowhere in request handling | `config.py` marks `supabase_secret_key` "not used by request handling"; `configure_env.py` never copies it | Low | The key is not needed at all | Leave it out of `backend/.env`; revoke the old one | READY |
| S5 | CORS is an allow-list from `CORS_ORIGINS`, no credentials mode, explicit methods and headers | `backend/app/main.py` | Low | A wildcard would be accepted if someone wrote `*` (not blocked in code; without credentials mode it cannot carry cookies) | Set the exact dev origin; do not use `*` | READY (configuration) |
| S6 | API docs are exposed unless `ENVIRONMENT=production` | `main.py` (`/docs`, `/openapi.json`) | Low | Reveals the route list to anyone who can reach the dev API | Acceptable for a private dev API; for anything internet-reachable, run with `ENVIRONMENT=production`-style hiding or restrict access | NEEDS ATTENTION |
| S7 | JWT verification is strict | `core/security.py`: asymmetric keys via JWKS by default, HS256 only if a legacy secret is configured, `none` rejected, `exp/sub/aud/iat` required, issuer checked when the project URL is set, `role` must be `authenticated`, 10 s leeway | Low | Misconfiguration (missing `SUPABASE_URL`) disables the issuer check, though without a JWKS or secret no token verifies at all | Set `SUPABASE_URL`; run the JWKS check (section 7) | READY (code) |
| S7b | Email claim is trusted as given | `services/auth_service.py` copies the token's `email` to the profile; `email_verified` is not checked | Medium (configuration-dependent) | If Supabase allows sign-in without email confirmation, a person could register with someone else's address and be offered to an Owner by the exact-e-mail account lookup. No automatic linking of customers by e-mail exists (staff confirm links) | In Supabase, require **email confirmation**; keep the Owner flow "confirm the person before granting" | NEEDS ATTENTION |
| S8 | Debug and logging | No debug flag; `LOG_LEVEL`; errors return a generic body with a request id; metadata passes through `redact()`; DB errors are logged server-side only (`/ready` hides details) | Low | | None | READY |
| S9 | Database access path | API connects as the schema owner and runs every request as `salonos_app` (`NOLOGIN NOBYPASSRLS NOINHERIT`) via `SET LOCAL ROLE`; `prepare_threshold=None` and `pool_pre_ping` make it safe behind a pooler | Low | A wrong role would bypass RLS | Verify with `verify_rls.sql` blocks on the hosted project (section 6) | READY (code); hosted NOT VERIFIED |
| S10 | Session storage in the browser | supabase-js with `persistSession`, PKCE, auto-refresh (localStorage) | Low-Medium | Tokens are readable by any script that runs in the page (XSS) | No `dangerouslySetInnerHTML` outside tests; keep it that way; consider a CSP when hosting the frontend | READY |
| S11 | Per-process lookup limit and other known limitations | See `ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md` section 15 | Low-Medium | Unchanged by hosting; several API workers multiply the lookup allowance | Keep documented; shared limiter before multi-worker production | NEEDS ATTENTION (known) |

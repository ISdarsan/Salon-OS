# Integration & Acceptance Checkpoint (hosted development project)

> **Updated for migrations 0001 to 0009** (head `0009_delegation_lifecycle`, 67 tables). It began as the Phase 2 checkpoint; every count and expectation below was re-checked against the repository on 2026-11-19 (offline SQL preview, `backend/sql/verify_rls.sql`, the test suites). Credential rotation is **DEFERRED BY USER** until the end of the project: until it is done the hosted project must not be connected (hosted credential readiness is **BLOCKED**).

Purpose: connect the **development** Supabase project, prove the foundation works against it, and confirm GitHub/CI — **without** pushing, downgrading the hosted database, or using the credentials that were exposed earlier.

Legend: 🧑 **YOU** must do this · 🤖 **verified locally by Claude** (evidence in §3) · ⛔ cannot be verified until you complete the 🧑 step.

> Nothing in this checkpoint writes to GitHub, runs a downgrade, or modifies a Supabase-managed schema. The only hosted write is `alembic upgrade head` (additive; creates three new schemas) plus the optional bootstrap commands.

---

## 1. Checklist

### A. Credentials and environment

| # | Task | Who | Status |
|---|---|---|---|
| A1 | Rotate the database password and revoke the exposed secret key (the publishable key and URL are public and need no rotation); update `D:\SalonOS\.env` | 🧑 | ⛔ **DEFERRED BY USER** (decision 2026-11-19). Old values are compromised and are **not used** anywhere. `python scripts/configure_env.py --dry-run` reports NOT CONFIGURED while the database password is the exposed one. **No hosted connection before this is done** |
| A2 | Create `backend/.env` and `frontend/.env.local` with the variable **names** in §2 | 🧑 | names verified 🤖 |
| A3 | Env example files contain placeholders only; variable names match the code; frontend exposes only `VITE_*` | — | 🤖 `tests/test_environment_variables.py` |
| A4 | No credential-shaped strings in anything git would commit, and none in the production frontend bundle | — | 🤖 `scripts/check_secrets.py` (also detects a planted fake) |
| A5 | Real `.env` files are git-ignored and untracked | — | 🤖 |

### B. Supabase project

| # | Task | Who | Status |
|---|---|---|---|
| B1 | Confirm the project is the **development** one and will hold synthetic data only; note its region | 🧑 | ⛔ |
| B2 | Dashboard → Authentication → **JWT Keys**: note whether the project uses asymmetric keys (ES256/RS256) or the legacy shared secret | 🧑 | ⛔ |
| B3 | Run the **JWKS URL check** (§4.2). If it returns keys at a different path, set `SUPABASE_JWKS_URL` | 🧑 | ⛔ — path is configurable and the fetch path is tested against a local JWKS server 🤖 |
| B4 | Authentication → URL Configuration: add `http://localhost:5173` as Site URL / redirect URL | 🧑 | ⛔ |
| B5 | Switch **email confirmation ON** (required: the API copies the token's `email` claim to the profile and does not check `email_verified`, and the Owner's account lookup is by exact e-mail); set min password length ≥ 8 | 🧑 | ⛔ |
| B6 | Settings → API → Exposed schemas: leave as default; **do not add** `salonos` | 🧑 | ⛔ |
| B7 | Take a backup (or confirm PITR) before the first migration | 🧑 | ⛔ |

### C. Migration against the hosted database

| # | Task | Who | Status |
|---|---|---|---|
| C1 | The chain 0001 to 0009 is additive: no table, column or function is dropped; the only `DROP` statements are 13 `DROP POLICY` that 0008 replaces; no data `DELETE`, no `TRUNCATE` statement (the one match is a trigger that forbids truncating `audit_logs`); `UPDATE` only for the 0008 role flags and label and the 0009 delegation backfill (nothing on an empty database) and Alembic's version row; creates schemas `salonos`, `salonos_private`, `salonos_alembic` and one role | — | 🤖 offline SQL review (5,009 lines, `alembic upgrade head --sql`) |
| C2 | Migration never references `auth`, `storage`, `public`, `realtime`, `vault`, `extensions` or any Supabase role other than to **revoke** `anon`/`authenticated`/`service_role` on *our* schemas | — | 🤖 |
| C3 | On a database shaped like Supabase (non-superuser owner with CREATEROLE/BYPASSRLS; `auth`/`storage`/`public` owned by others; Data API roles + default privileges), upgrade leaves `auth`/`storage`/`public` **byte-for-byte unchanged** (objects, ACLs, policies, row hash) and adds only our 3 schemas; downgrade restores the original | — | 🤖 `tests/test_supabase_like_environment.py` |
| C4 | `alembic upgrade head` against the hosted database (§4.4): applies 0001 to 0009 in one transaction (expected head `0009_delegation_lifecycle`) after a manual backup | 🧑 | ⛔ blocked by A1 |
| C5 | **Never** run `alembic downgrade` against the hosted database | 🧑 | rule |

### D. Restricted role, RLS and tenant isolation

| # | Task | Who | Status |
|---|---|---|---|
| D1 | `backend/sql/verify_rls.sql` is valid, all structure checks pass, and it **fails** when RLS is deliberately disabled (negative control) | — | 🤖 `tests/test_verify_sql.py` |
| D2 | Run block **A** (structure: 13 checks) on the hosted database | 🧑 | ⛔ |
| D3 | Run block **B** (unauthenticated / unknown identity sees and changes nothing) | 🧑 | ⛔ |
| D4 | After bootstrap, run block **C** with the owner's Supabase user id (user sees only their organization) | 🧑 | ⛔ |
| D5 | Isolation as the restricted role (org A vs B, branch A vs B, unauthenticated, no self-escalation, pooled connections) | — | 🤖 `tests/test_rls_isolation.py`, `tests/test_api.py` |

### E. Real Supabase Auth

| # | Task | Who | Status |
|---|---|---|---|
| E1 | JWT verification logic (signature, `exp`, `iat`, `aud`, issuer, `role`, `alg=none`, HS256 downgrade, forged key, unknown `kid`) incl. **real JWKS fetch over HTTP** | — | 🤖 `tests/test_security_jwt.py` |
| E2 | Sign-in UI flows, route protection, token refresh/retry, sign-out, with a fake auth client | — | 🤖 frontend `app.test.tsx`, `apiClient.test.ts` |
| E3 | Execute the **real sign-in procedure** (§5) | 🧑 | ⛔ |

### F. GitHub and CI

| # | Task | Who | Status |
|---|---|---|---|
| F1 | `origin` = `https://github.com/ISdarsan/Salon-OS`, branch `main`; local `main` is at `9617101` (role and access management), `origin/main` is still `b0d00b8` (Phase 7); no upstream configured; nothing from this work is pushed | — | 🤖 (§3, §6) |
| F2 | CI reproduced in a clean environment without local-only packages: found and fixed **three** problems (below) | — | 🤖 |
| F3 | Confirm the GitHub repository is **private** and who has access (an unauthenticated API request returned 404 on 2026-11-19, which does not distinguish private from non-existent) | 🧑 | ⛔ |
| F4 | Decide whether `assets/` may ever be committed (it stays excluded until then) | 🧑 | ⛔ |
| F5 | Tell me explicitly when to push; then watch the first CI run | 🧑 | ⛔ |

CI problems found and fixed in this checkpoint:
1. **mypy failed in a clean environment** (an `ignore` comment that was only needed when an optional local package was installed). Would have failed the first CI run.
2. **`check_secrets.py --path dist` resolved relative to the repo root**, so in CI it would have scanned a non-existent folder and reported "clean" — a silent false pass. It now resolves from the working directory and **fails** if nothing was scanned.
3. **JWKS path** is now configurable (`SUPABASE_JWKS_URL`) because Supabase's own pages show two different paths.

### G. Confidential material

| # | Task | Who | Status |
|---|---|---|---|
| G1 | `assets/` is git-ignored and not tracked; `.env` files not tracked | — | 🤖 |
| G2 | No real branch/franchise names in **code** | — | 🤖 |
| G3 | **Committed docs do mention** the real branch names, the franchise, and a few prices/stock figures/product lines (10 files, e.g. `CLIENT_REQUIREMENTS.md`). They contain no raw asset files. **Do not push until G3 is decided** | 🧑 | ⚠ decision: (a) repo is private → fine; or (b) ask me to redact those details first |

---

## 2. Environment variable names (exact)

`backend/.env` (never committed) — read by `app/core/config.py`:

| Variable | Required | Value / notes |
|---|---|---|
| `DATABASE_URL` | yes | `postgresql+psycopg://…` for the **owner** role (`postgres`); URL-encode special characters |
| `SUPABASE_URL` | yes | `https://<project-ref>.supabase.co` — derives JWT issuer and JWKS URL |
| `SUPABASE_JWKS_URL` | no | only if the §4.2 check shows a non-default path |
| `SUPABASE_JWT_SECRET` | no | only for a legacy HS256 project |
| `SUPABASE_PUBLISHABLE_KEY` | no | reference only |
| `SUPABASE_SECRET_KEY` | no | leave **blank** — never used by request handling |
| `DB_APP_ROLE` / `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | no | defaults `salonos_app` / 5 / 5 |
| `ENVIRONMENT`, `LOG_LEVEL`, `CORS_ORIGINS` | no | defaults `local`, `INFO`, `http://localhost:5173` |

`frontend/.env.local` (never committed) — **browser-visible, non-secret only**:

| Variable | Value |
|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` |
| `VITE_SUPABASE_URL` | same project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | the **publishable** key |

Never put the secret key, a service-role key or the database password in a `frontend/` file.

---

## 3. What was verified locally (evidence)

| Check | Result |
|---|---|
| Git (2026-11-19) | branch `main`, `HEAD` `9617101dd6c690b14addb0dce57079a6e51ab901`, parent `b0d00b8`; `origin` set, **no upstream**, `origin/main` = `b0d00b8`; migrations 0001 to 0009 present and linear, 0001 to 0006 unchanged since their commits; no `.env`, `assets/`, key, workbook or build output tracked; only docs differ in the working tree |
| Backend | `ruff`, `ruff format`, `mypy --strict`: clean · **1016 tests pass, 0 skipped** (`check-all.ps1`, `REQUIRE_DB_TESTS=1`, 2026-11-18). On 2026-11-19 the configuration, JWT, environment, Supabase-shaped, verification-SQL, health and 0007 to 0009 migration suites were re-run: **71 passed** |
| **Clean-environment CI reproduction** (no `localdb` extra, database from `TEST_DATABASE_URL`, `REQUIRE_DB_TESTS=1`) | ruff ✔ · format ✔ · mypy ✔ (after fix) · pytest ✔ |
| Frontend | typecheck, oxlint, prettier, **216 Vitest tests**, build ✔, mocked browser suite 10 of 10, live browser suite 72 of 72 (local stack, stand-in identity provider); `package-lock.json` contains the Linux native bindings (`@oxlint`, `@rolldown`, `lightningcss`, `@tailwindcss/oxide`) so `npm ci` works on `ubuntu-latest` |
| **Offline migration SQL, full chain 0001 to 0009 (2026-11-19)** | 5,009 lines, generated with a dummy URL and no connection; 68 CREATE TABLE (67 application tables + Alembic's version table), 184 CREATE POLICY, 64 CREATE FUNCTION + 5 CREATE OR REPLACE, 63 CREATE TRIGGER, 133 GRANT, 49 REVOKE, 1 CREATE ROLE, 2 CREATE SCHEMA, 67 ENABLE and 67 FORCE ROW LEVEL SECURITY; 13 DROP POLICY (0008); 0 DROP of any other object; 0 CREATE EXTENSION; 0 references to `auth.`, `storage.` or `public.`; UPDATE only role flags/label (0008), delegation backfill (0009) and Alembic's version row |
| _(historical)_ Offline migration SQL — Phase 5 (`0004`) | 461 lines; 7 CREATE TABLE, 15 CREATE POLICY, 9 CREATE FUNCTION + 1 CREATE OR REPLACE (the availability helper, restored on downgrade), 5 CREATE TRIGGER, 12 GRANT, 5 REVOKE (one is `UPDATE (user_profile_id)` on `customers`, re-granted on downgrade); **0** DROP / DELETE FROM / TRUNCATE / CREATE EXTENSION; no reference to Supabase-managed schemas |
| _(historical)_ Offline migration SQL — Phase 4 (`0003`) | 974 lines; 13 CREATE TABLE, 38 CREATE POLICY, 16 CREATE FUNCTION (12 helpers + 4 trigger functions), 14 CREATE TRIGGER, 26 GRANT; **0** DROP / DELETE FROM / TRUNCATE / CREATE EXTENSION; no reference to Supabase-managed schemas (`auth`, `storage`); the only data statements are INSERTs of the 18 permissions, the `receptionist` role and role bundles |
| _(historical)_ Offline migration SQL — Phase 3 (`0002`) | 655 lines; 12 CREATE TABLE, 36 CREATE POLICY, 3 functions, 26 GRANT; **0** DROP/DELETE/TRUNCATE (the only UPDATE is Alembic's own version row); **0** references to Supabase-managed schemas. Upgrade is applied together with `0001` in one run |
| _(historical)_ Offline migration SQL — Phase 2 (`0001`) | 534 lines; kinds: 9 CREATE TABLE (8 + Alembic's), 16 CREATE POLICY, 18 GRANT, 3 REVOKE, 8 CREATE FUNCTION, 8 TRIGGER, 1 CREATE ROLE, 2 CREATE SCHEMA, 31 INSERT (reference data only); **0** DROP/DELETE/TRUNCATE/UPDATE; **0** references to Supabase-managed schemas |
| Supabase-shaped database | 3 tests: environment is genuinely non-superuser/BYPASSRLS; upgrade leaves `auth`/`storage`/`public` identical and adds only `salonos`, `salonos_private`, `salonos_alembic`; Data API roles have no access; isolation holds for a BYPASSRLS non-superuser owner; downgrade restores the original snapshot. Also exercised the "role does not exist yet, created by a non-superuser" path |
| Verification SQL | blocks A–D execute in `tests/test_verify_sql.py`; block A = 13 checks, all PASS locally (check 4: all 67 tables RLS enabled and forced; check 12: at least 64 permissions, 5 roles, 38 role-permission links; check 13: the 0007 guard and audit triggers). Block A has **no check specific to 0008 or 0009**; those are covered by the test suites and by the acceptance checklist; B and C pass for owner/manager/staff/owner-B; C rejects a user with no membership; negative control: with RLS disabled both B and C **FAIL** as they should; running them leaves no data or role changes |
| Secret scan | clean on committed files and on the production bundle; detects planted fake credentials; exits non-zero on an empty/missing scan path |

## 4. Exact manual procedure for the hosted development project

### 4.1 Rotate and configure
1. Supabase → Project Settings → Database → **Reset database password**; API Keys → create new keys, disable the old **secret** key.
2. Delete the old values from `D:\SalonOS\.env`.
3. Put the **rotated** values in the root `D:\SalonOS\.env` (names: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_DB_PASSWORD`), then generate the two app files without printing anything:
   ```powershell
   python scripts/configure_env.py --dry-run   # names only
   python scripts/configure_env.py             # writes backend/.env and frontend/.env.local
   ```
   The tool accepts the public URL and publishable key as-is (no rotation needed), refuses while the root `.env` still holds the **database password** exposed earlier, only *warns* about an exposed secret key (it is never copied or used), never copies the secret key, never puts the DB password in a frontend file, and refuses if a target is not git-ignored. (Manual alternative: create the files from the two `.env.example` templates, names in §2.)
   - Connection string: Dashboard → **Connect**. Use the **session pooler** (port 5432, user `postgres.<project-ref>`) if your network has no IPv6 — the direct host `db.<ref>.supabase.co` is IPv6-only unless the IPv4 add-on is enabled. The transaction pooler (6543) is fine for the API but **not** for migrations.
   - Encode the password: `@`→`%40`, `!`→`%21`, `#`→`%23`, `/`→`%2F`.

### 4.2 Check the JWKS URL (before starting the API)
```powershell
$p = "https://<project-ref>.supabase.co"
foreach ($path in "/auth/v1/.well-known/jwks.json", "/auth/v1/jwks") {
  try { "$path -> " + (Invoke-RestMethod "$p$path").keys.Count + " key(s)" } catch { "$path -> " + $_.Exception.Message }
}
```
- Keys found at the first path → nothing to do.
- Keys only at the second → set `SUPABASE_JWKS_URL=<that full URL>` in `backend/.env`.
- **0 keys at both** → the project still uses the legacy secret: set `SUPABASE_JWT_SECRET` (Dashboard → JWT Keys → legacy secret) or migrate to asymmetric keys in the dashboard. Without one of these, every token is rejected (safe, but sign-in will not work).

### 4.3 Review the SQL first (read-only, no database needed)
```powershell
cd D:\SalonOS\backend
$env:SALONOS_ENV_FILE = "NUL"; $env:DATABASE_URL = "postgresql+psycopg://x:x@localhost/x"
.\.venv\Scripts\python.exe -m alembic upgrade head --sql > migration_preview.sql
Remove-Item Env:DATABASE_URL; Remove-Item Env:SALONOS_ENV_FILE
Select-String -Path migration_preview.sql -Pattern "auth\.|storage\.|public\.|CREATE EXTENSION"   # expect NO matches
Select-String -Path migration_preview.sql -Pattern "DROP "        # expect only 13 lines, all "DROP POLICY" (migration 0008 replaces policies)
Select-String -Path migration_preview.sql -Pattern "UPDATE salonos\." # expect only role flag/label updates (0008) and delegation backfill updates (0009) plus customer-link/profile updates inside functions
```
(`migration_preview.sql` is not committed; delete it afterwards.)

### 4.4 Apply (additive only)
```powershell
cd D:\SalonOS\backend
# FIRST take a manual backup (pg_dump of the dev database); the free tier has no point-in-time recovery.
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current          # expect: 0009_delegation_lifecycle (head)
```
Runs in one transaction: it either completes or leaves nothing behind. **Do not run `alembic downgrade` on this database.** If it fails, copy the error and stop; do not retry blindly. Typical causes: the connection string uses the transaction pooler (6543), or the connecting role lacks `CREATEROLE`.

### 4.5 Verify the restricted role, RLS and isolation
Open `backend/sql/verify_rls.sql`; in the Supabase **SQL editor** (or `psql`) run **one block at a time**:
| Block | Expect |
|---|---|
| **A** | 13 rows, every `result` = `PASS` (67 tables with RLS enabled and forced, at least 64 permissions) |
| **B** | message `PASS: restricted role is isolated…` (it writes nothing; any refused write is the PASS path) |
| **C** | after §4.6 — replace the uuid with the owner's *User UID* (Authentication → Users); `PASS: user … sees exactly their 1 organization(s)…` |
| **D** | optional table view of what that user can see |

Any `FAIL` → stop and send me the exact text.

### 4.6 Create the first tenant (synthetic data)
```powershell
cd D:\SalonOS\backend
.\.venv\Scripts\python.exe -m app.cli create-organization --name "Dev Test Org" --slug dev-test-org
.\.venv\Scripts\python.exe -m app.cli create-branch --org dev-test-org --name "Dev Branch One" --code DEV1
.\.venv\Scripts\python.exe -m app.cli create-branch --org dev-test-org --name "Dev Branch Two" --code DEV2
```
Then sign in once as the owner (§5, step 3) and grant the role:
```powershell
.\.venv\Scripts\python.exe -m app.cli grant-role --org dev-test-org --email <owner email> --role owner
```
Use obviously fake names; this project must hold synthetic data only.

## 5. Real sign-in test procedure

Use two test accounts, **owner-test** and **other-test** (any email you control). Never paste tokens into chat or commit them.

1. **Start**: backend (`uvicorn … --port 8000`) and frontend (`npm run dev`). Check `GET /api/v1/ready` → `{"status":"ready"…}`.
2. **Register** `owner-test` at `http://localhost:5173/register`. If email confirmation is on, confirm via the email. *Expect:* success message or sign-in possible.
3. **Sign in** → *expect:* the "Your account is not linked to a salon yet" screen (profile created, no access). Confirm in SQL: `select email, status from salonos.user_profiles;` shows the row, and `select action from salonos.audit_logs where action='user.profile_created';` has an event.
4. **Grant owner** (CLI in §4.6), then **sign out and in** → *expect:* **Owner workspace**; the organization name in the breadcrumb; the branch switcher listing **Dev Branch One / Two** (from the database); switching changes the label and survives reload.
5. **Token facts** (confirms issuer/audience/algorithm match configuration; does not verify the signature). In the browser console while signed in:
   ```js
   const raw = Object.keys(localStorage).find(k => k.includes('auth-token'));
   const t = JSON.parse(localStorage.getItem(raw)).access_token.split('.');
   const dec = x => JSON.parse(atob(x.replace(/-/g,'+').replace(/_/g,'/')));
   console.log(dec(t[0]), (({iss,aud,role,exp}) => ({iss,aud,role,exp}))(dec(t[1])));
   ```
   *Expect:* `alg` `ES256`/`RS256` (or `HS256` for legacy), `iss` = `https://<project-ref>.supabase.co/auth/v1`, `aud` = `authenticated`, `role` = `authenticated`. Do not copy the token itself anywhere.
6. **API-level token test** (no browser): request a token with the password grant and call the API.
   ```powershell
   $p = "https://<project-ref>.supabase.co"; $pub = "<publishable key>"
   $body = @{ email = "<owner email>"; password = (Read-Host "password" -AsSecureString | ConvertFrom-SecureString -AsPlainText) } | ConvertTo-Json
   $tok = (Invoke-RestMethod -Method Post -Uri "$p/auth/v1/token?grant_type=password" -Headers @{ apikey = $pub } -ContentType "application/json" -Body $body).access_token
   $h = @{ Authorization = "Bearer $tok" }
   Invoke-RestMethod http://localhost:8000/api/v1/me -Headers $h | ConvertTo-Json -Depth 5
   ```
   *Expect:* profile, one organization, one `owner` membership carrying all 62 permissions.
7. **Negative tests** (all must be refused):
   | Request | Expect |
   |---|---|
   | `GET /api/v1/me` with no header | `401 not_authenticated` |
   | same with the last character of `$tok` changed | `401 invalid_token` |
   | `GET /api/v1/context` with header `X-Branch-Id: <any random uuid>` | `403 forbidden` |
   | `GET /api/v1/context` with header `X-Branch-Id: <id of Dev Branch One>` (as the owner) | `200`, echoes organization and branch |
8. **Cross-tenant test**: create a second organization (`other-org`, branch `OTH1`) with the CLI; register/sign in `other-test`, grant `owner` **in `other-org` only**. Then as `other-test`: `GET /api/v1/organizations/<dev-test-org id>/branches` → `403`, and the branch switcher lists only `OTH1`. Run SQL block **C** for both users.
9. **Expiry/refresh** (optional): leave the app open past the token lifetime (default 1 h) and click around — it should refresh silently, not sign you out.
10. **Sign out** → returns to the sign-in page; a protected URL redirects to sign-in.

Record each step as pass/fail and send me anything unexpected (without tokens or passwords). The full role-by-role acceptance checklist (Owner, Manager, Staff, Customer, legacy Accountant, delegated administrator, delegation lifecycle, isolation, audit, failure cases) is in [POST_ROLE_ACCESS_HOSTED_READINESS_REPORT.md](POST_ROLE_ACCESS_HOSTED_READINESS_REPORT.md) section 10.

## 6. GitHub (no push)

Verified locally (2026-11-19): `origin https://github.com/ISdarsan/Salon-OS`, branch `main` at `9617101 feat(access): complete role and access management` (local only), `origin/main` at `b0d00b8`, no upstream. Documentation changes may be uncommitted in the working tree; I will not commit or push without your instruction.

When you approve a push: `git push -u origin main`, then check the **Actions** tab. Expected first-run issues to watch: none known after the three fixes above, but this is the first time the workflow runs on GitHub (`ubuntu-latest`, Python 3.13, Node 22, `postgres:16` service).

## 7. Not verifiable without you

Hosted connectivity and pooler behaviour; whether the hosted `postgres` role can create the restricted role in your project; JWKS path and signing-key type; email/SMTP behaviour; Supabase rate limits; the first GitHub Actions run; repository privacy.

## 8. Stop conditions

Stop and send me the message if: any verification block says `FAIL`; the migration errors; `/ready` is 503 after migrating; sign-in succeeds but `/me` returns `401 invalid_token` (JWKS/secret mismatch, §4.2); or any account can see another organization's data.

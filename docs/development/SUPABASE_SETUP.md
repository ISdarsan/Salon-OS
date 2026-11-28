# Supabase Setup

How to point SalonOS at a Supabase project. **Use a separate project for development (synthetic data only) and another for production**, created in the region you intend to keep: a Supabase project's region cannot be changed later.

> **Local head is now 0025 (2026-11-27, Stage 4; 100 tables).** `0024_booking_integrity` adds the REJECTED/EXPIRED states, `appointments.expires_at` and the overlap-guard trigger; `0025_public_booking` adds the table-less `salonos_public` role (the migration grants it to the connecting role with the SET option, like `salonos_app`), 17 `public_*` functions, `otp_challenges`, `public_rate_events` and `notification_outbox`. Neither has been applied to the hosted project (D-017). Public booking stays off (`PUBLIC_BOOKING_ENABLED=false`) and cannot be enabled in production while only the fake provider exists (D-038). Earlier note: **Local head was 0023 (2026-11-27, Stages 2-3).** Migration `0022_branch_readiness` adds branch closures and three read-only helper functions; `0023_role_model` (97 tables) adds HR/Accountant roles, single-holder rules, one branch per staff member and permission switches. It exists **locally only**: the hosted project is still at 0021 and was not touched (decision D-017). It will be applied to the new, separate production project after credential rotation, with the owner's approval.
>
> **Status (2026-11-26):** migrations 0001 to 0021 (head `0021_app_role_set_option`, 95 tables in `salonos`, 243 policies) are verified against PostgreSQL 16 (embedded and CI), including a database shaped like Supabase (non-superuser owner with CREATEROLE and BYPASSRLS; `tests/test_supabase_like_environment.py`, `tests/test_app_role_set_option.py`). The hosted project **`kszkfcmhjslstkphizia`** (PostgreSQL 17.12, reached through the Session pooler) is migrated to head 0021: RLS is enabled and forced on all 95 tables, `anon`/`authenticated`/`service_role` hold no privilege on the `salonos` schemas, and `backend/sql/verify_rls.sql` blocks A and B pass. It holds **no data yet** (0 organizations, branches, users). The earlier credentials were exposed in chat; their rotation (§2) is still the owner's open task. The step-by-step acceptance procedure is in [INTEGRATION_ACCEPTANCE.md](INTEGRATION_ACCEPTANCE.md) (written for the earlier head; the commands still apply).
>
> **"I see no tables":** the Supabase Table Editor opens on the `public` schema, which is empty by design. Choose the `salonos` schema in its schema dropdown. SalonOS is not exposed through the Data API.

## 1. What SalonOS uses from Supabase

| Feature | Used for |
|---|---|
| **Auth** | all identities, passwords, email confirmation, sessions, JWTs |
| **PostgreSQL** | application schema `salonos` (+ `salonos_private`, `salonos_alembic`) |
| Storage | not yet (later phase) |
| Data API (PostgREST) | **not used.** Our schemas are not exposed through it and all privileges for `anon`/`authenticated`/`service_role` on them are revoked |

## 2. Rotate the previously shared credentials (required before the first hosted connection; DEFERRED BY USER)

The owner decided on 2026-11-19 to rotate at the end of the project. Until then: keep the local `.env` unchanged, never use these values to connect, and treat them as an outstanding security risk (the database password gives owner access to the project's database, and the exposed secret key bypasses RLS).

The database password, publishable key and **secret key** were pasted into a conversation. Treat them as compromised:

1. Dashboard → **Project Settings → Database → Reset database password** → choose a new strong password.
2. **Project Settings → API Keys** → create new keys and delete/disable the old **secret** key (and rotate the publishable key if you prefer).
3. Delete the old values from `D:\SalonOS\.env` (it is git-ignored, but still contains the old secrets). Use `backend/.env` and `frontend/.env.local` from now on.
4. Anything that already used the old password (other tools, teammates' machines) needs the new one.

## 3. Project settings to check

| Setting | Location | Recommendation |
|---|---|---|
| Region | project creation | closest to users; decide before production (data-residency question is open: Q-HOST-1) |
| Signing keys | Authentication → JWT Keys | Check which your project uses. **Asymmetric** keys (ES256/RS256) are preferred: SalonOS verifies tokens through the project's JWKS endpoint and needs no shared secret. A project still on the legacy shared secret needs `SUPABASE_JWT_SECRET`. The JWKS endpoint returns keys only for asymmetric projects. Supabase's pages show the path as `/auth/v1/.well-known/jwks.json` (our default) and, on one page, `/auth/v1/jwks` — run the check in INTEGRATION_ACCEPTANCE §4.2 and set `SUPABASE_JWKS_URL` if needed |
| Email confirmation | Authentication → Providers → Email | **On, including development.** The API copies the token's `email` claim into the profile and does not check `email_verified`; with confirmation off, someone could register with another person's address. The register screen tells users to confirm their email |
| Site URL / redirect URLs | Authentication → URL Configuration | add `http://localhost:5173` for development and the production URL |
| Rate limits & password rules | Authentication → Rate Limits / Policies | set a minimum password length ≥ 8 (the UI also enforces 8) |
| MFA | Authentication → Multi-Factor | enable TOTP; enforcement for Owner/Accountant is a planned hardening step |
| Exposed schemas | Settings → API → Exposed schemas | keep the default (`public`); do **not** add `salonos` |
| Backups | Database → Backups | enable PITR on the production project; practise a restore before go-live |

## 4. Configure SalonOS

### 4.1 Backend (`backend/.env`, never committed)

Copy `backend/.env.example` to `backend/.env`, then:

| Variable | Value |
|---|---|
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` (Project Settings → API). Used to derive the JWT issuer and JWKS URL |
| `DATABASE_URL` | connection string for the **`postgres` (owner) role**, in SQLAlchemy form `postgresql+psycopg://…`. URL-encode special characters in the password |
| `SUPABASE_JWKS_URL` | optional override of the JWKS endpoint (see §3) |
| `SUPABASE_JWT_SECRET` | only for legacy HS256 projects, else leave empty |
| `SUPABASE_SECRET_KEY` | leave empty — the API does not need it |

Connection options (Project Settings → Database → Connect):
- **Direct** (`db.<ref>.supabase.co:5432`) — simplest; **IPv6 only** unless the paid IPv4 add-on is enabled.
- **Session pooler** (port 5432 on the pooler host, user `postgres.<ref>`) — IPv4-friendly; works for migrations and the app.
- **Transaction pooler** (port 6543) — works for the app (we disable prepared statements and use only transaction-local settings); **do not run migrations through it**.

Encoding example: password `p@ss!word` → `p%40ss%21word`.

### 4.2 Frontend (`frontend/.env.local`, never committed)

| Variable | Value |
|---|---|
| `VITE_API_BASE_URL` | `http://localhost:8000` for development |
| `VITE_SUPABASE_URL` | the project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | the **publishable** key only. **Never** put the secret key, a service-role key or the database password in a frontend file |

## 5. Apply the schema

```powershell
cd D:\SalonOS\backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```
This applies migrations 0001 to 0021 and creates schemas `salonos`, `salonos_private`, `salonos_alembic`, the restricted role `salonos_app`, all 95 application tables, 243 policies, grants, the audit and membership triggers, append-only guards and the seed roles/permissions (111 permissions, 13 roles, 305 role-permission links). Migration 0021 lets the owner role `SET ROLE salonos_app` on PostgreSQL 16+; Supabase's `postgres` is not a superuser and without it every API request fails with "permission denied to set role". **Take a manual backup first** (the free tier has no point-in-time recovery) and never run `alembic downgrade` on the hosted database. Preview the SQL offline first (INTEGRATION_ACCEPTANCE.md §4.3). It does not touch Supabase-managed schemas. If the `postgres` role cannot `CREATE ROLE`/`GRANT`, the migration fails fast with a clear error and nothing is left half-applied (it runs in one transaction).

**After the first hosted migration, verify:**
```sql
select rolname, rolbypassrls, rolsuper from pg_roles where rolname = 'salonos_app';   -- false, false
select relname, relrowsecurity, relforcerowsecurity from pg_class where relnamespace = 'salonos'::regnamespace and relkind = 'r';  -- all true/true
select grantee, privilege_type from information_schema.role_table_grants where table_schema = 'salonos' and grantee in ('anon','authenticated','service_role');  -- no rows
select version_num from salonos_alembic.alembic_version;   -- 0021_app_role_set_option
select count(*) from pg_class where relnamespace = 'salonos'::regnamespace and relkind = 'r';   -- 95
select pg_has_role(current_user, 'salonos_app', 'SET');   -- true (PostgreSQL 16+; migration 0021)
select rolname, rolbypassrls from pg_roles where rolname = current_user;   -- the owner role: bypassrls = true is what the SECURITY DEFINER triggers rely on
```
Then run the blocks of `backend/sql/verify_rls.sql` one at a time (INTEGRATION_ACCEPTANCE.md §4.5). Blocks A (structure, 13 checks) and B (isolation, negative) need no edits and write nothing. Block C needs the id of an existing owner (run it after §6), and block D is an optional read-only listing. On 2026-11-26 blocks A and B passed on the hosted project (13/13 and PASS).

## 6. Create the first organization and owner

1. Create the organization and a first branch (operator command; uses the owner connection, audited):
   ```powershell
   .\.venv\Scripts\python.exe -m app.cli create-organization --name "Your Salon Group" --slug your-salon-group
   .\.venv\Scripts\python.exe -m app.cli create-branch --org your-salon-group --name "Main Branch" --code MAIN
   ```
2. The owner registers through the app (or Supabase dashboard → Authentication → Users) and signs in **once** so their profile exists.
3. Grant the role:
   ```powershell
   .\.venv\Scripts\python.exe -m app.cli grant-role --org your-salon-group --email owner@yourdomain.example --role owner
   ```
4. The owner signs in again → lands on the Owner workspace; the branch switcher lists branches from the database.

Branch names and codes are data. Nothing in code mentions any real branch. From here on, add people with **Users & access** in the application (an account must have signed in once; the product sends no invitations), and use `python -m app.cli legacy-report --org <slug>` for the read-only list of any retired Receptionist or Accountant memberships.

## 7. Verify

```powershell
curl http://localhost:8000/api/v1/health    # {"status":"ok",...}
curl http://localhost:8000/api/v1/ready     # {"status":"ready","checks":{"database":"ok"}}
```
`/ready` returns `503` with no details when the database is unreachable or not migrated.

## 8. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `/ready` is `503` | wrong `DATABASE_URL`, IPv6-only direct host from an IPv4 network (use the session pooler), or migrations not applied |
| `401 invalid_token` for valid sessions | `SUPABASE_URL` missing/incorrect (issuer mismatch), or legacy HS256 project without `SUPABASE_JWT_SECRET` |
| `permission denied for table …` | the request ran without the restricted role being granted — re-run migrations as the owner role |
| `permission denied to grant role "salonos_app"` | the role already existed (created by someone else) and the connecting role has no ADMIN option on it: as a database admin run `GRANT salonos_app TO <connecting role> WITH ADMIN OPTION`, or drop the stray role if unused |
| `must be able to SET ROLE "salonos_app"` | the connecting role is not a member of `salonos_app`; run `GRANT salonos_app TO <connecting role>` as an admin |
| `permission denied to set role "salonos_app"` | PostgreSQL 16+/Supabase: the connecting role is a member but lacks the SET option. Migration 0021 fixes it (`alembic upgrade head`); `verify_rls.sql` block A check 3 detects it |
| Tables "missing" in the dashboard | the Table Editor shows `public`; switch its schema selector to `salonos` |
| Frontend shows "not configured" | `VITE_SUPABASE_URL` / `VITE_SUPABASE_PUBLISHABLE_KEY` missing |

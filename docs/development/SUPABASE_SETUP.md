# Supabase Setup

How to point SalonOS at a Supabase project. **Use a separate project for development (synthetic data only) and another for production**, created in the region you intend to keep: a Supabase project's region cannot be changed later.

> **Status:** Phase 2 was verified against PostgreSQL 16 (embedded and CI), including a database shaped like Supabase (non-superuser owner, `auth`/`storage`/`public` left untouched). The hosted project has **not** been connected yet because the credentials shared earlier were exposed in a chat and must be rotated first (§2). The step-by-step acceptance procedure is in [INTEGRATION_ACCEPTANCE.md](INTEGRATION_ACCEPTANCE.md).

## 1. What SalonOS uses from Supabase

| Feature | Used for |
|---|---|
| **Auth** | all identities, passwords, email confirmation, sessions, JWTs |
| **PostgreSQL** | application schema `salonos` (+ `salonos_private`, `salonos_alembic`) |
| Storage | not yet (later phase) |
| Data API (PostgREST) | **not used.** Our schemas are not exposed through it and all privileges for `anon`/`authenticated`/`service_role` on them are revoked |

## 2. Rotate the previously shared credentials (required first)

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
| Email confirmation | Authentication → Providers → Email | On for production. If on, the register screen tells users to confirm their email |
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
This creates schemas `salonos`, `salonos_private`, `salonos_alembic`, the restricted role `salonos_app`, all tables, policies, grants and the seed roles/permissions. It does not touch Supabase-managed schemas. If the `postgres` role cannot `CREATE ROLE`/`GRANT`, the migration fails fast with a clear error and nothing is left half-applied (it runs in one transaction).

**After the first hosted migration, verify:**
```sql
select rolname, rolbypassrls, rolsuper from pg_roles where rolname = 'salonos_app';   -- false, false
select relname, relrowsecurity, relforcerowsecurity from pg_class where relnamespace = 'salonos'::regnamespace and relkind = 'r';  -- all true/true
select grantee, privilege_type from information_schema.role_table_grants where table_schema = 'salonos' and grantee in ('anon','authenticated','service_role');  -- no rows
```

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

Branch names and codes are data. Nothing in code mentions any real branch.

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
| Frontend shows "not configured" | `VITE_SUPABASE_URL` / `VITE_SUPABASE_PUBLISHABLE_KEY` missing |

# Deployment guide

**Nothing has been deployed.** This describes how to deploy; it is not a record of a deployment. No hosted migration has
been run. Production use is blocked on the items in `docs/product/PRODUCTION_READINESS.md`.

## Components
| Component | Technology | Notes |
|---|---|---|
| API | FastAPI (`app.main:app`) behind a TLS-terminating proxy | stateless; run several instances |
| Frontend | static build (`npm run build`, `dist/`) | any static host or the nginx image |
| Database | PostgreSQL, Supabase-style (role `salonos_app`, schemas `salonos`, `salonos_private`) | RLS is the second authorization layer; migrations run as the schema owner |
| Identity | Supabase Auth (JWT verified by the API) | invitation, reset and session revocation are not built in the API |
| Language model | optional: local Ollama, or hosted Gemini (off by default) | `LLM_*`; customer data never goes to a hosted model unless explicitly enabled |

## Environment variables (names only; `backend/.env.example` documents each)
* Core: `ENVIRONMENT` (`production`), `LOG_LEVEL`, `CORS_ORIGINS`.
* Database: `DATABASE_URL`, `DB_APP_ROLE`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`.
* Identity: `SUPABASE_URL`, `SUPABASE_JWKS_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_JWT_SECRET`.
* Agents: `AGENTS_KILL_SWITCH`, `AGENT_APPROVAL_TTL_HOURS`.
* Models: `LLM_ENABLED`, `LLM_PRIMARY_PROVIDER`, `LLM_FALLBACK_PROVIDERS`, `LLM_AGENT_ROUTES`, `LLM_EXTERNAL_ENABLED`,
  `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL` (keep `false`), `OLLAMA_*`, `LMSTUDIO_*`, `GEMINI_*`.

Secrets (`DATABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_JWT_SECRET`, `GEMINI_API_KEY`) belong in the platform's secret
store, never in an image, the repository or a log.

## Procedure
1. **Before anything**: rotate every credential that was ever exposed (the Supabase database password and secret key from
   earlier phases must be rotated first).
2. Take a backup (`BACKUP_AND_RESTORE.md`) and record its verification.
3. Run migrations explicitly, as the schema owner, over a direct or session-pooler connection:
   `python -m alembic upgrade head`. Read the new revision's notes in `docs/development/DATABASE_MIGRATIONS.md` first.
   Migration 0019 adds one append-only table; it is additive. Migration 0021 lets the migrating role `SET ROLE salonos_app` on PostgreSQL 16+ (required by the API on every request; Supabase's `postgres` is not a superuser). After migrating, run `backend/sql/verify_rls.sql`; check 3 must pass.
4. Deploy the API with the environment above and wait for `/api/v1/ready` = 200.
5. Deploy the frontend build with `VITE_API_BASE_URL` pointing at the API.
6. Smoke test with a synthetic account: sign in, `GET /api/v1/me`, open a branch.
7. Agents stay disabled per organization until an owner enables them; `AGENTS_KILL_SWITCH=true` disables all of them at once.

## Health and monitoring
`/api/v1/health` is liveness; `/api/v1/ready` is database reachability (503 when not). Responses carry a request id. There
is no metrics endpoint or tracing yet (structured JSON logging exists, see `LOGGING.md`): put an uptime check on `/ready` and alert on 5xx rates at
the proxy. The staging preparation list is `STAGING_CHECKLIST.md`.

## Rollback
* Application: redeploy the previous build. The schema is forward-compatible within one revision when the change is additive (0019 is).
* Database: **do not run a downgrade on real data** (a downgrade can drop tables holding financial records). Restore from the
  verified backup instead.

## Incident notes
* Suspected agent misbehaviour: set `AGENTS_KILL_SWITCH=true` and restart. Proposals already approved can still be executed
  by people, so also disable the organization's agent if needed.
* Suspected credential exposure: rotate first, then review `audit_logs` for the period.
* A language-model provider outage must not affect the core application: agent runs fail with `llm_unavailable`.

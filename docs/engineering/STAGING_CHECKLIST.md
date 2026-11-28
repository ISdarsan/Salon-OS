# Staging checklist (preparation only)

**Nothing here has been done.** No staging environment exists, nothing has been deployed, no hosted migration has been run and no
credential has been rotated. This is the list to work through, in order, once the owner decides to start. Staging is **not** production
and passing it does not make the product production-ready (`docs/product/PRODUCTION_READINESS.md`).

Rules for the whole exercise: staging uses **synthetic data only** (never a copy of real customer data), its own credentials, its own
database and its own identity project. `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL` stays `false`.

## 0. Gate: owner actions before anything hosted
| # | Action | Owner | Done |
|---|---|---|---|
| 0.1 | Rotate the Supabase database password and secret key exposed in earlier phases | owner | no |
| 0.2 | Revoke/rotate the Gemini key that was pasted into a chat session | owner | no |
| 0.3 | Confirm the repository stays private until 0.1 and 0.2 are done and the git history has been checked for the old values | owner | no |
| 0.4 | First green GitHub Actions run on the release-validation pull request (`CI_GUIDE.md`) | owner approves push | no |
| 0.5 | Decide the open business items that change behaviour (`docs/product/OPEN_BUSINESS_DECISIONS.md`): GST for credit notes, business hours in booking, retention | owner | no |

## 1. Separate staging backend services
* A **new** Supabase project (or other PostgreSQL + auth) used only for staging. Never point staging at the project that holds, or ever held, real data.
* Schemas `salonos` and `salonos_private` and the role `salonos_app` (NOLOGIN, NOBYPASSRLS) are **created by migration 0001** (run as the schema owner `postgres`); nothing is created by hand. Alembic's version table is `salonos_alembic.alembic_version`.
* **Fixed in code (migration 0021, 2026-11-26):** on Supabase PostgreSQL 16+ the migration role could not `SET ROLE salonos_app` after migration 0001 (implicit grant has `SET` disabled; 0001's `pg_has_role(...,'MEMBER')` guard skipped its own GRANT). A new database migrated to head now gets the grant automatically, and `verify_rls.sql` check 3 tests `SET`. The first hosted project (`kszkfcmhjslstkphizia`, at 0020) was fixed by hand with `GRANT salonos_app TO postgres WITH SET TRUE;`. See `TEST_RESULTS_2026-11-26.md`.
* On a free Supabase plan the direct host (`db.<ref>.supabase.co`) is IPv6-only and may not resolve from a developer machine or an IPv4-only CI runner: use the **Session pooler** (host `aws-0-<region>.pooler.supabase.com`, user `postgres.<ref>`, port 5432) for migrations and local work, never the transaction pooler.
* Separate credentials for: migrations (schema owner), the API runtime (connects, then `SET LOCAL ROLE salonos_app`), and identity (JWKS URL / keys).
* Identity provider: sign-up policy decided (invite-only recommended), email provider configured, password and session settings reviewed, JWKS URL confirmed against the project (the two documented paths differ, see `config.py`), redirect URLs limited to the staging frontend origin.
* A hosted model is **off** in staging unless the owner enables a specific provider (`LLM_EXTERNAL_ENABLED=false` by default).

## 2. Environment variables (names only; values live in the platform secret store)
| Variable | Staging value / source | Secret |
|---|---|---|
| `ENVIRONMENT` | `staging` (selects JSON logs) | no |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `auto` | no |
| `CORS_ORIGINS` | the staging frontend origin only, no wildcard | no |
| `DATABASE_URL` | staging runtime connection (pooler is fine for runtime) | **yes** |
| `DB_APP_ROLE`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `salonos_app`, sized to the plan's connection limit | no |
| `SUPABASE_URL`, `SUPABASE_JWKS_URL`, `SUPABASE_PUBLISHABLE_KEY` | staging project | no (public by design) |
| `SUPABASE_SECRET_KEY`, `SUPABASE_JWT_SECRET` | staging project; only if the API actually needs them | **yes** |
| `AGENTS_KILL_SWITCH` | `false` after the smoke tests, `true` until then | no |
| `LLM_*`, `OLLAMA_*`, `GEMINI_*` | `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL=false`; `GEMINI_API_KEY` only if approved | key is **yes** |
| `RATE_LIMIT_*` | defaults; **`RATE_LIMIT_TRUSTED_PROXY_HOPS` must equal the number of proxies in front of the API**, otherwise every client looks like the proxy | no |
| Frontend build: `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` | staging values, **no `/api/v1` suffix** on the base URL | no (public) |

Run **one** API instance in staging: rate-limit counters are per process (`RATE_LIMITING.md`), so several instances multiply every limit.

## 3. Migration and rollback procedure
1. Backup first (section 7) and record its verification.
2. Run `python -m alembic upgrade head` once, as the schema owner, over a direct or session-pooler connection, **not** from the API start command.
   Current head: 0021. Revisions 0019 (agent proposal execution) and 0020 (branch business hours) are additive; 0021 only adds a role membership option (PostgreSQL 16+).
3. Verify: `alembic current` equals head; run `backend/sql/verify_rls.sql` and confirm every tenant table reports forced RLS; confirm `salonos_app` cannot read across organizations.
4. Deploy the API; wait for `/api/v1/ready` = 200 (`/health` is liveness only).
5. **Rollback:** application = redeploy the previous build. Database = **restore the verified backup into a new database** and repoint; do **not** run `alembic downgrade` on data that matters.
6. Rehearse the rollback once on staging before it is ever needed.

## 4. Tenant-isolation smoke tests (staging, synthetic organizations A and B)
Run with two organizations and one user in each; every row must hold. Local equivalents pass on the developer machine (CI has not run yet) (`test_workflow_j_tenant_isolation.py`, `test_rls_isolation.py`) but they have **not** been run against a hosted database.
- [ ] User A cannot read, update or delete any B resource by id (customers, appointments, invoices, payments, payroll, complaints, agent runs, audit rows): expect 403/404.
- [ ] User A putting B's organization id in the URL gets 403, and a body that names B's branch/customer is rejected.
- [ ] Lists for A never contain B rows; exports and PDFs for A never contain B data.
- [ ] A user with no membership gets nothing; a removed member loses access immediately.
- [ ] Direct database check as `salonos_app` without the organization context returns zero rows.
- [ ] Audit and agent-trail tables reject UPDATE and DELETE.
- [ ] Rate limit: repeated calls with another organization id in the path do not grant a fresh allowance.

## 5. Critical workflow smoke tests (synthetic data)
Mirrors `WORKFLOW_TRACEABILITY.md`; each is a short manual or scripted run:
- [ ] Onboarding: create organization, branch, owner, staff, services.
- [ ] Booking to visit: appointment, check-in, service, invoice, payment, receipt PDF (GST-inclusive math as implemented; **no new rates or limits invented**).
- [ ] Refund path: refund recorded, audited, balance correct.
- [ ] Payroll: attendance to a payroll run, approval and payment status transitions.
- [ ] Complaint lifecycle: submit, review, assign, resolve, audit trail.
- [ ] Agents: one run produces a proposal, a human approves, the executor applies it once, repeating the approval does nothing, the audit trail shows all steps; `AGENTS_KILL_SWITCH=true` stops new runs.
- [ ] Logs: spot-check that staging logs contain request ids and **no** tokens, emails, phone numbers, SQL or bodies (`LOGGING.md`).

## 6. Identity checks
- [ ] Sign in, token refresh, sign out; expired and tampered tokens return 401.
- [ ] Role matrix spot check (owner, manager, front desk, accountant, HR) against `backend/tests/authz/role_matrix.json`.
- [ ] Invitation, password reset and session revocation: **not built in the API** (`DEPLOYMENT_GUIDE.md`); decide how staging handles them.

## 7. Backup and restore validation (`BACKUP_AND_RESTORE.md`)
- [ ] Take a logical backup of the staging database; record size, time and checksum.
- [ ] Restore into a **new, empty** database; run the verification checks listed in that guide (row counts, RLS forced, constraints).
- [ ] Stamp `alembic_version` deliberately after the restore; run the app against the restored copy.
- [ ] Record measured restore time. Retention and off-site copy need an owner decision.

## 8. Monitoring and alerting requirements
What exists: `/api/v1/health` and `/api/v1/ready`, JSON logs with request ids, an access log line per request. What does **not** exist: metrics, tracing, log shipping, alert rules, a shared rate-limit store.
Before staging is called usable, at minimum:
- [ ] Uptime check on `/ready` with a paging or e-mail target.
- [ ] Proxy-level alert on 5xx rate and on 429 spikes.
- [ ] Logs shipped somewhere searchable and access-controlled, with a retention period the owner has chosen.
- [ ] Alert on migration failure and on database connection saturation.
- [ ] An owner-named person who receives alerts and a written first-response note (`DEPLOYMENT_GUIDE.md`, incident notes).

## 9. Exit criteria for staging
All of: section 0 done; 3, 4, 5 and 7 pass on staging; a clean GitHub Actions run is recorded in `TEST_RESULTS_2026-11-26.md`; container scan findings are fixed or accepted in writing; nothing in `PRODUCTION_READINESS.md` is overstated. Production is a separate decision.

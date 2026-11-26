# Test results, 2026-11-26

All runs on the local machine, throw-away embedded PostgreSQL, synthetic data. No hosted database, no real provider.

## Backend (`REQUIRE_DB_TESTS=1 pytest`)
| Run | Tree | Result |
|---|---|---|
| 1 | before this session's changes (a few edits landed while it ran) | exit 0, 8 skipped (pass count not captured: the `-q -q` flags hid it) |
| 2 | with executor, business hours, authz registry | **3 failed, 1650 passed, 8 skipped**, 14 m 58 s |
| 3 | after fixes | **1660 passed, 8 skipped, 0 failed**, 17 m 07 s |

Run 2 failures and their causes (all explained, none hidden):
1. `test_rls_isolation::test_every_table_has_rls_enabled_forced_and_at_least_one_policy` and
2. `test_verify_sql::test_structure_checks_all_pass`: hard-coded table count 93; this session added two tables (migrations
   0019 and 0020), so the expected count is now 95 (test and `sql/verify_rls.sql` updated; not a weakened check, the assertion is still exact).
3. `test_schema_constraints::test_models_match_the_migration`: the new models did not match the migrations (two indexes missing
   from the models, `CHAR(64)` vs `String(64)`, and a missing organization foreign key in migration 0020). Models and migration fixed.

Other findings fixed by new tests during the session: `http_json` leaked a raw `JSONDecodeError` on a non-JSON 200 response;
the executor silently ignored an unknown parameter (now rejected).

Skipped (8): five opt-in live-model tests (`RUN_LIVE_LLM=1`) and three Gemini benchmark tests (need a key and capacity).
The Gemini benchmark has produced no numbers.

New test files: `test_agent_executor.py` (13 test cases), `test_business_hours.py` (20 cases),
`test_workflow_j_tenant_isolation.py` (7), plus 8 Gemini adapter tests in `test_llm_providers.py`.

## Static checks (backend)
`ruff check .` clean; `ruff format --check .` 308 files formatted; `mypy app tests` no issues in 307 files.

## Frontend (run earlier today; no frontend source changed afterwards)
`tsc -b` pass; `vitest` 335 passed; `vite build` succeeded (chunk-size warning only); `oxlint` warnings only. Playwright suites not run.

## Backup and restore drill
8 of 8 checks passed on a disposable database (`BACKUP_AND_RESTORE.md`).

## Not run
Docker builds (no Docker), Playwright, any hosted environment, the Gemini and local-model live benchmarks.

## Addendum: workflow chains, rate limiting, logging, dependency scan (2026-11-26)
* New tests: `test_workflow_c_visit.py` (4), `test_workflow_g_payroll.py` (7 cases), `test_workflow_h_complaints.py` (3),
  `test_rate_limit.py` (35), `test_logging.py` (41). Each passed on its own with ruff and mypy clean.
* Full backend suite, first run on the new tree: **4 failed, 1744 passed, 8 skipped** (exit 1). Three were caused by the new rate
  limiter being stricter than real use (one agent run is two limited calls; report tests loop many exports); defaults raised to
  agent 60 and export 120 per minute, tests parametrised on those defaults. One was a latent test flake (below).
  The same run exposed that the phone-number mask turned ISO dates in log lines into `[number]`; fixed and pinned by a test.
* Second full run: **1 failed, 1749 passed, 8 skipped** (exit 1, 15 min). The single failure,
  `test_billing_api::test_financial_actions_are_audited_with_actor_branch_and_details`, ordered audit rows by `occurred_at`
  although `invoice.created` and `payment.recorded` share one transaction timestamp, so their order was undefined (it passed alone and
  failed in the full run). The test now asserts the unordered pair and the order of the events with distinct timestamps; the file was
  re-run alone afterwards (61 passed). **The full suite has not been re-run after that last test-only edit.**
* Static: `ruff check`, `ruff format --check`, `mypy app tests` (313 files) clean before the last edits and after them for the touched files.
* Frontend (lockfile changed by the npm fix): `tsc -b` clean, `vitest` 20 files / 335 passed, `vite build` ok, `npm audit` 0 vulnerabilities.
  Running vitest under Git Bash fails with "failed to find the runner" (also on the original lockfile); run it from PowerShell or cmd.
* Dependency scan: see `DEPENDENCY_SECURITY_REPORT.md`. Containers were not scanned.

## Addendum: CI preparation and locked dependencies (2026-11-26)
* **Full backend suite, project environment** (after the billing audit test fix): **1750 passed, 8 skipped, exit 0** (991 s).
  Skipped: 3 in `tests/live/test_gemini_benchmark.py` (needs the benchmark script) and 5 in `tests/live/test_live_agents.py` (needs `RUN_LIVE_LLM=1`); all are live-model tests that are skipped by design.
* **Full backend suite, fresh environment built only from `backend/requirements/all.lock`** (`uv venv` + `uv pip install --require-hashes --no-deps`, project installed editable with `--no-deps`):
  **1750 passed, 8 skipped, exit 0** (940 s). Same tests, same skips.
* Static, run with the locked environment's tools (ruff 0.17.5, same as the project environment): `ruff check` clean, `ruff format --check` 315 files already formatted, `mypy` no issues in 313 source files.
* Frontend, from PowerShell: oxlint no errors (existing warnings only); `prettier --check` initially failed on `src/services/agentsService.ts`
  (committed formatting drift that would have failed the existing CI); fixed with a one-line formatting change, then clean; `tsc -b` clean; `vitest` **20 files, 335 passed**;
  `vite build` ok; `npm audit` 0 vulnerabilities.
* Locks: `update_locks.sh` idempotent; every pin equals the version already installed; plain `pip` install with `--require-hashes` of `dev.lock` into a clean venv, then `pip check`: no broken requirements;
  `pip-audit -r requirements/all.lock`: no known vulnerabilities.
* **Not verified:** the GitHub Actions workflow (never run on GitHub), the Docker builds and Trivy scans (no Docker locally), installation of the lock on Linux or inside the image.

## Addendum: Linux validation and pre-push review (2026-11-26)
Environment: Ubuntu under WSL2 (kernel 5.15.167.4-microsoft-standard-WSL2, x86_64) on the developer machine; CPython **3.13.15** (fetched by `uv` 0.12.10, whose release checksum was verified), the same Python minor as CI.
Everything ran from a throw-away copy under `/tmp` (the repository was only read). This is **local Linux validation, not GitHub-hosted CI**: no GitHub Actions run has happened, so there is no run URL and no commit SHA to record.

* **Install from the lock on Linux:** `uv pip install --require-hashes --no-deps -r requirements/dev.lock` (53 packages, including the Linux-only `uvloop`), then the project with `--no-deps`; `pip check` clean.
* **Lock reproducibility on Linux:** `scripts/update_locks.sh` re-run on Linux changed none of `all.lock`, `dev.lock`, `runtime.lock`.
* **Static checks on Linux:** `ruff check` clean, `ruff format --check` 315 files already formatted, `mypy` no issues in 313 source files.
* **Backend start without credentials (what the image's start command does):** `uvicorn app.main:app` with no `DATABASE_URL`/Supabase settings and no env file; `GET /api/v1/health` returned HTTP 200 (`status: ok`). `/ready` correctly answers 503 without a database. (Same result on Windows.)
* **Full backend suite on Linux, from `all.lock` (embedded PostgreSQL), `REQUIRE_DB_TESTS=1`, first attempt:** `4 failed, 1732 passed, 8 skipped, 14 errors` in 833.99 s, **exit 1**.
  Cause, diagnosed from the tracebacks: all 18 were `test_configure_env.py` / `test_environment_variables.py` tests that read repository-root files (`.gitignore`, `scripts/configure_env.py`, `frontend/.env.example`, `frontend/src/vite-env.d.ts`); my copy contained only `backend/`, so those paths did not exist. A defect of the verification harness, not of the product or the tests; no test or code was changed.
  The 18 tests were then run alone in a copy with the real layout: 18 passed.
* **Full backend suite on Linux, second attempt, copy with the repository layout (root files, `frontend/` files, `scripts/`, `backend/`):** **1750 passed, 8 skipped in 824.27 s (0:13:44), exit 0.** The same 8 live-model skips as on Windows (3 Gemini benchmark, 5 `RUN_LIVE_LLM=1`). The embedded PostgreSQL was used, not a PostgreSQL 16 service container, so CI's service configuration remains untested.
* **Pre-push review findings, both fixed:** (1) the `aquasecurity/trivy-action` pin used the SHA of the annotated tag object instead of the commit; now the commit `ed142fd0673e97e23eac54620cfb913e5ce36c25` (v0.36.0); the other three action pins were checked against the remote release tags and match. (2) The frontend image build argument `VITE_API_BASE_URL` had a `/api/v1` suffix; the frontend appends that path itself, so it is now `http://localhost:8000`.
* Secret review: `scripts/check_secrets.py` clean; a separate pattern scan of every modified and untracked file found no key-shaped values, private keys or `.env` files; `.env.example` files hold placeholders only.
* **Still not verified:** the GitHub Actions workflow (**not yet run**), Docker builds, container health checks and Trivy scans (**not yet verified**, Docker is not installed), and the Playwright suite on Linux.

## Addendum: first hosted migration, new Supabase project (2026-11-26)
Target: Supabase project `kszkfcmhjslstkphizia` (new, empty before this run; PostgreSQL 17.12), Session pooler, connecting as `postgres`. Approved explicitly by the owner for this project only. No data other than the migrations' reference data was written; no commit, push or deployment.

* **`alembic upgrade head`, run once: exit 0.** All 20 revisions (0001 to 0020) applied. `alembic current`: `0020_branch_business_hours (head)`. Version table: `salonos_alembic.alembic_version`.
* **`sql/verify_rls.sql` block A (structure): 13 of 13 PASS** on the hosted database (95 tables, RLS enabled and forced, each with at least one policy; Data API roles have no privileges in `salonos`; `salonos_app` NOLOGIN/NOBYPASSRLS, no DELETE/TRUNCATE; 85 SECURITY DEFINER functions pin `search_path`; reference data 111 permissions / 13 roles / 305 links).
* **Block B and C, cross-organization isolation and audit append-only: 28 of 28 PASS**, run inside one transaction that was **rolled back, never committed** (synthetic organizations A/B and eight synthetic people). Counts of organizations, user profiles, memberships and audit rows, the Alembic version and the role grant were identical before and after (checked from a separate connection). Covered: block B; block C for four users and its refusal of a user with no membership; owner A cannot read, update or insert into organization B (RLS violation on insert); owner B symmetric; a branch-scoped staff user and a no-membership user see nothing of B; no identity sees nothing; `salonos_app` has no DELETE; `audit_logs` UPDATE/DELETE/TRUNCATE refused for the schema owner (trigger) and for `salonos_app` (privilege); `salonos_app` cannot write an audit row for another organization.
* **FINDING (open): `salonos_app` cannot be switched to on this hosted database.** On Supabase PostgreSQL 17 the migration role `postgres` is not a superuser. When it creates `salonos_app`, PostgreSQL 16+ records an implicit membership with `ADMIN` but **`SET` disabled** (grantor `supabase_admin`). Migration 0001 only runs its `GRANT salonos_app TO <migration role>` when `pg_has_role(..., 'MEMBER')` is false; that function returns true for the implicit admin grant, so the grant is skipped. Result: `SET LOCAL ROLE salonos_app` fails with "permission denied to set role", which the API issues on every request. `verify_rls.sql` check 3 says PASS because it also tests MEMBER, not SET. The local and CI test databases connect as a superuser, so the test suite cannot see this. Block B failed on the hosted database for exactly this reason before the isolation run, which therefore used a transient `GRANT salonos_app TO postgres WITH SET TRUE` inside the rolled-back transaction only.
  **Fix proposed, not applied (it changes a hosted permission and needs the owner's approval):** run `GRANT salonos_app TO postgres WITH SET TRUE;` once on the project, and fix the migration for fresh databases (a new revision that grants with the SET option when it is missing, and `verify_rls.sql` check 3 changed to test `'SET'`).

## Addendum: hosted grant and migration 0021 (2026-11-26)
* **Hosted fix, applied once with the owner's explicit approval** on `kszkfcmhjslstkphizia` over the Session pooler as `postgres`: `GRANT salonos_app TO postgres WITH SET TRUE;` and nothing else. Before: one membership row (admin true, inherit false, **set false**, grantor `supabase_admin`). After: an additional row granted by `postgres` with **set true** (and inherit true, the member's default). `pg_has_role(current_user, 'salonos_app', 'SET')` is true. The API's exact per-request statements (`SET LOCAL ROLE "salonos_app"`, `SET LOCAL TIME ZONE 'UTC'`, `set_config('app.auth_user_id', ...)`) succeed in a rolled-back transaction; `current_user` was `salonos_app` and an unknown identity saw 0 organizations. The FINDING above is therefore closed on the hosted project. The hosted database is **still at revision 0020**: migration 0021 has not been applied there (not authorised; it would be a no-op now).
* **Migration `0021_app_role_set_option`** (new; historical migrations untouched): on PostgreSQL 16+, grants the migrating role `SET` on `salonos_app` when it lacks it. Idempotent, a no-op for superusers and for a missing role, deliberate no-op downgrade. The pre-16 branch cannot run on this machine (embedded server is PostgreSQL 16.15) and is covered by review only.
* **`sql/verify_rls.sql` check 3** now tests the `SET` option (PostgreSQL 16+) instead of `MEMBER`; it passed on the defective state before.
* **New tests, `tests/test_app_role_set_option.py`: 6 passed.** They use a NON-superuser `CREATEROLE`/`BYPASSRLS` login owning its own scratch database (Supabase's `postgres` attributes): the PostgreSQL 16+ behaviour itself (member, cannot SET ROLE); the full 0001 to 0020 chain as that role reproduces the defect (`Database.transaction` refused with "permission denied to set role", verify check 3 FAIL), then 0021 fixes it (role switch works, RLS applies, check 3 PASS); idempotence and no side effects; missing role ignored; superuser path 0020 to 0021 to 0020 to 0021 unchanged. A fixture mismatch found on the way (the role needed `BYPASSRLS` like Supabase's, or forced RLS blocks the migration's reference-data inserts) was corrected in the fixture.
* **Full backend suite, Windows, project environment, after 0021: 1756 passed, 8 skipped in 1407.92 s (23:27), exit 0.** (1750 + 6 new; same 8 live-model skips.) `ruff check` clean, `ruff format --check` 316 files, `mypy` no issues in 314 files.
* **Not rerun after 0021:** the Linux/WSL suite, the frontend (unchanged), and the hosted `verify_rls.sql` (hosted is at 0020, with its check 3 text unchanged there).


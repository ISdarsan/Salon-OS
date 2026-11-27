# Phase 4: production hardening, local parts (final build)

Measured or checked in this run, on this computer only. Nothing was deployed or run on a hosted service.

| Area | Result | Evidence |
|---|---|---|
| Report reconciliation against source rows | New test recounts invoices and payments with plain SQL and compares the financial summary per branch and in total (and that the branches add up to the whole). Passes with the existing hand-calculation, billing-summary and export-equals-screen tests (18 passed in the file). | `backend/tests/test_reports_financial.py` |
| Authorization and branch isolation | Unchanged and still passing: every route is classified in the authorization registry (a stale or missing entry fails the build), row-level security isolation tests, per-role real-browser denial tests. No new endpoint was added in this run. | `tests/test_authz_registry.py`, `tests/test_rls_isolation.py`, `frontend/e2e-live` |
| Input and upload checks | Unchanged (D-082: streaming size limit, type, re-encoding of photos; request models reject unknown fields). | D-074, D-082 |
| Rate limiting across processes | Built and tested earlier in this run (PostgreSQL-backed, fails open and logs, concurrent hits never exceed the limit). | `docs/engineering/RATE_LIMITING.md`, 14 tests |
| Security headers | New. Strict headers on every API response, HSTS in staging and production, endpoint-set headers kept. 5 tests. The static frontend's headers depend on the host and are not built (checklist item). | `app/core/security_headers.py`, `docs/engineering/OPERATIONS.md` |
| Code scan | No raw SQL built from user text (the only formatted statements use the validated database role name); no shell, eval or unsafe loading in the API; the lint rules for these (bandit set) pass. | ruff, manual search |
| Dependency audit | `pip-audit` on `runtime.lock` and `dev.lock`: no known vulnerabilities. `npm audit` on the frontend: 0 vulnerabilities. Run on 2026-11-27; advisories change, so this must be repeated before go-live. `pip-audit` was installed into the local environment for the run and is not part of the locks. | commands above |
| Indexes | The hot parent-to-child lookups and work queues each have a serving index (tests). Secondary reference columns (for example `branch_id` on a history row) are deliberately unindexed: nothing looks rows up by them and their parents are never deleted. | `backend/tests/test_indexes.py` |
| Pagination | Every list endpoint that takes `limit` refused or capped an absurd value (1,000,000): none returned more than 1,000 rows. | load script |
| Load (measured) | Local demo stack, 8 concurrent clients for 30 s, read endpoints only: 1,650 requests, 0 errors, 54.8 requests per second, p50 135.2 ms, p95 234.3 ms, p99 317.7 ms. Slowest endpoint p95: inventory overview 439.5 ms. This is a small synthetic dataset on a development laptop with an embedded database and one API process; it says nothing about production hardware or data volume. Report endpoints that need parameters were not in the sweep (they returned 422 without them), nor were writes. | `backend/scripts/load_test.py`, `docs/master/load-test-results.json` |
| Logs, health, alerts, scheduled workers | Built and tested (worker run record, alert command with exit codes, readiness check); how to schedule them is in the operations guide. The alert delivery channel is not built (depends on the owner's provider). | `docs/engineering/OPERATIONS.md` |
| Backup and restore drill | 8 of 8 checks passed at the current migration head (111 tables, equal row counts, RLS forced everywhere, 271 policies, append-only trigger and 198 grants intact). | `backend/scripts/backup_restore_drill.py` |
| Docker | Dockerfiles exist; the backend image installs from the hash-pinned runtime lock (now including LangGraph). **Docker is not installed here: never built or run.** | `backend/Dockerfile`, `frontend/Dockerfile` |
| CI | `.github/workflows/ci.yml` updated to also run the scenario tests on the classic engine. **Never run** (no repository host is connected). | `.github/workflows/ci.yml` |

Not done and why: frontend security headers (host unknown); alert delivery (provider unknown); load beyond the small demo data; penetration testing by a person; the owner's hosted-database settings.

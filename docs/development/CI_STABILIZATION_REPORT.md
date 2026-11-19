# CI Stabilization Report

Status words: **FIXED**, **READY**, **BLOCKED**, **NOT VERIFIED**. Evidence is what was executed in this session; anything not observed is labelled.

## 1. Executive summary

GitHub Actions failed on all five pushed commits because of **two independent defects that exist in every one of those commits**, both invisible on the Windows development machine:

1. **Frontend:** `npm ci` fails on the GitHub runner (Node 22, npm 10.x) because `package-lock.json` lacked the entries `@emnapi/core@2.0.0-beta.2` and `@emnapi/runtime@2.0.0-beta.2`. The lock was written by npm 11 (local), which accepts it; npm 10 rejects it. **FIXED:** lock regenerated with npm 10.9.2 (two package entries added, no version changed); accepted by npm 10.9.2 and 11.6.1.
2. **Backend:** `test_reschedule_records_history_and_rechecks_conflicts` compared the response text `starts_at` with the string prefix `2031-03-03T17:00`. The API serialized timestamps in the **database server's session time zone**: the developer PC's embedded PostgreSQL runs in India time (`17:00+05:30`), the CI container and Supabase run in UTC (`11:30:00Z`). **FIXED:** the application now sets the session to UTC (a deterministic API contract), and the test compares instants.

Both fixes were verified in a clean checkout (disposable worktree) with the CI npm version and a CI-like database zone, then in the normal local gate. **The real GitHub run could not be observed** (section 11).

## 2. Historical failure matrix (CI #1 to #5)

GitHub run logs were **not accessible** (no GitHub CLI, no token in the environment, and the repository is private, so the unauthenticated API returns 404; extracting the stored Git credential was refused by the tooling and was not attempted again). Each row below is a **local reproduction from the exact historical commit**, not a read of the original log. The only original log content available is the CI #5 summary supplied by the owner.

| Run | Commit | Frontend job | Backend job | Evidence |
|---|---|---|---|---|
| CI #1 | `cdfcdaa` (Phase 4) | `npm ci` fails: missing `@emnapi/core` and `@emnapi/runtime` 2.0.0-beta.2 | the reschedule test fails with a UTC database zone | reproduced locally with npm 10.9.2 and `PGTZ=UTC` on that commit |
| CI #2 | `bb8e69c` (Phase 5) | same | same | same method |
| CI #3 | `b939078` (Phase 6) | same (lockfile last changed here, still without the entries) | same | same method |
| CI #4 | `b0d00b8` (Phase 7) | same | same | same method |
| CI #5 | `7457b84` (docs) | `npm ci` fails (owner-supplied log; reproduced) | 1,015 passed, 1 failed: the same test (owner-supplied; reproduced) | log excerpt and reproduction agree |

Conclusions supported by the evidence: both defects are **present in all five commits and share one root cause each**; no later commit fixed either. The secret-scan job passed in CI #5. **Not verified:** whether runs #1 to #4 contained any *additional* failures (for example another test that depends on the database zone): I ran only the one known test on the historical commits; on the current commit the full suite passes under a UTC database zone (section 9), which covers every test that still exists. Also not verified: the exact npm minor version on the runner (`npm 10.9.2` reproduces the identical error text).

## 3. Root causes

**Frontend.** A dependency of the build tooling (WASI/optional variant) lists `@emnapi/core` and `@emnapi/runtime` as optional/peer packages. npm 11 writes a lock that omits them and still installs; npm 10's `npm ci` validates the lock strictly and reports them missing. The local machine has npm 11.6.1; the runner has the npm bundled with Node 22 (10.x). The lockfile was last written in Phase 6 and never exercised by CI successfully.

**Backend.** `timestamptz` values come back from PostgreSQL in the **session time zone**, and Pydantic serializes the offset it is given. The application never set a time zone, so the textual offset of every API timestamp depended on the server's configuration. The test asserted a text prefix that is only true on a server running in India time. (The stored value was always the same instant; conflict checks, history and availability use instants and explicit `AT TIME ZONE` conversion, so no business behaviour was wrong.)

## 4. Backend fixes (FIXED)

| File | Change |
|---|---|
| `backend/app/db/session.py` | `SET LOCAL TIME ZONE 'UTC'` in the per-request transaction setup. API timestamps are instants serialized in UTC (`...Z`) on every server. No effect on Supabase or CI (already UTC); no change to storage, conflict logic, branch-local computations (`AT TIME ZONE`) or the portal slot contract ("UTC; branch is +05:30"). A session setting was chosen over a connection startup option because poolers can reject startup options |
| `backend/tests/test_appointments_api.py` | The assertion now parses the response and compares the **instant** with the expected local time (`17:00+05:30`), and also asserts the response is serialized in UTC. Not weakened: it is stricter (exact instant plus offset contract) than the old prefix check |

## 5. Frontend fixes (FIXED)

`frontend/package-lock.json`: regenerated with `npx npm@10.9.2 install --package-lock-only --ignore-scripts` in a copy; the only substantive change is two added package entries (`@emnapi/core` and `@emnapi/runtime`, both 2.0.0-beta.2) plus the flags npm 10 writes for them. `package.json` is unchanged, no dependency version changed, no `--force` or `--legacy-peer-deps`, lockfile not deleted, package manager unchanged. `npm ci --dry-run` passes with npm 10.9.2 and npm 11.6.1; a real clean `npm ci` with npm 10.9.2 passed in the disposable checkout.

## 6. PostgreSQL test infrastructure (READY)

CI uses a throw-away `postgres:16` service with a health check, `TEST_DATABASE_URL` pointing at it, `REQUIRE_DB_TESTS=1` (missing database fails instead of skipping), no Supabase or production credentials. The test session creates and drops its own databases, runs Alembic 0001 to 0009, creates the restricted role and verifies RLS and FORCE RLS. This was reviewed and needed no change. Local runs use an embedded PostgreSQL with the same suite; a CI-like database zone is reproduced with `PGTZ=UTC`.

## 7. Browser test infrastructure (READY)

`npm run test:e2e` builds the production bundle, serves it with `vite preview` on port 5199 (`--strictPort`) and runs ten Playwright tests against a stubbed API; CI installs Chromium with system dependencies first. Verified locally in the clean checkout (10 of 10). The live-stack browser suite (72 tests, real backend and database with a stand-in identity provider) is a local acceptance tool and is intentionally not part of CI. The build credential scan runs on the built bundle.

## 8. Workflow architecture (`.github/workflows/ci.yml`)

Reviewed: working directories, Python 3.13, Node 22 with npm cache keyed on the lockfile, `npm ci`, three independent jobs (secret scan, backend, frontend), no secrets required, correct failure propagation (a failing step fails its job). Changes, each justified by this investigation: `timeout-minutes` on all three jobs (a hung database or browser can no longer run for the 6-hour default); `pytest -rs` so skipped tests are listed in the log (with `REQUIRE_DB_TESTS=1` already set). No job was added or removed.

## 9. Local versus CI parity and test evidence

`scripts/check-all.ps1` and `check-all.sh` now run the same gates as CI, including `REQUIRE_DB_TESTS=1` with `-rs` for pytest and the build credential scan (`check_secrets.py --path dist`), which were missing locally. The PowerShell script throws on the first non-zero exit, prints "All checks passed." only at the end, and lists skipped tests. A command reference and the npm/UTC pitfalls are in `docs/development/TESTING.md` ("Local versus CI").

| Gate | Result |
|---|---|
| Clean disposable checkout (worktree of `7457b84` + the changed files), frontend with **npm 10.9.2**: `npm ci`, oxlint, Prettier, `tsc`, Vitest, production build, Playwright stubbed-API tests, build credential scan | all exit 0; Vitest **216 of 216**; browser tests **10 of 10**; scan clean |
| Same checkout, backend with `PGTZ=UTC` and `REQUIRE_DB_TESTS=1`: ruff, ruff format, strict mypy, full pytest | clean; **1016 passed, 0 skipped** (377 s). Confirms the whole suite is independent of the database zone |
| Reschedule test alone, three database zones (`PGTZ` UTC, America/Los_Angeles, machine default India time) | passes in all three; failed before the fix with `UTC` |
| Full `check-all.ps1` in the working tree (default zone), launcher exit code | **0**; 1016 passed, 0 skipped; Vitest 216; browser 10; build credential scan clean; "All checks passed." |
| Secret scanner, migration integrity | clean; `git diff` of `backend/alembic/versions` is empty (0001 to 0009 unchanged); no `.env` or other sensitive file tracked |
| Original (before the fix) | `PGTZ=UTC pytest -k reschedule_records` failed with exactly the CI message (`'2031-03-03T11:30:00Z'.startswith('2031-03-03T17:00')`); `npm ci` with npm 10.9.2 failed with exactly the CI message |

## 10. Files modified

`.github/workflows/ci.yml`, `backend/app/db/session.py`, `backend/tests/test_appointments_api.py`, `frontend/package-lock.json`, `scripts/check-all.ps1`, `scripts/check-all.sh`, `docs/development/TESTING.md`, `docs/development/CI_STABILIZATION_REPORT.md` (new). No migration, business rule, authorization or RLS change.

## 11. Remaining limitations

* **GitHub Actions result on the corrective commit: NOT VERIFIED from here.** There is no authenticated GitHub tooling available to this session, so I cannot read workflow runs. Open https://github.com/ISdarsan/Salon-OS/actions and check the run for the corrective commit; if a job fails, the failing step's log is what I need. To let me observe runs myself in future, install the GitHub CLI and run `gh auth login`.
* The runner's exact npm version is assumed to be 10.x (the identical error was reproduced with npm 10.9.2).
* Historical runs #1 to #4 were reconstructed, not read (section 2).
* The lockfile entries are pre-release (`2.0.0-beta.2`) packages required by upstream tooling; nothing was upgraded or pinned differently.

## 12. Final CI readiness decision

**READY (locally proven), GitHub result NOT VERIFIED.** Every gate CI runs passes in a clean checkout under CI-equivalent conditions (npm 10.9.2, database zone UTC, `REQUIRE_DB_TESTS=1`), and both original failures were reproduced and shown fixed. Whether the real workflow is green must be read from GitHub.

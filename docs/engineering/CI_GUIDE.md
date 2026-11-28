# Continuous integration

Workflow: `.github/workflows/ci.yml`. Runs on every push to any branch, every pull request and on demand (`workflow_dispatch`).
A pull request branch therefore runs twice (push and pull request); concurrency cancels superseded runs of the same ref.

> **Validation status: NOT VERIFIED IN GITHUB ACTIONS (not yet run).** Local Linux (WSL) validation of the backend steps was done, see `TEST_RESULTS_2026-11-26.md`: locked install, lock freshness, ruff, mypy and the full suite (1750 passed, 8 skipped) all pass there. That does not replace a GitHub run.
> The workflow was written and checked locally (valid YAML, every action
> pinned to a commit SHA, no secret references, the same commands run by hand: see `TEST_RESULTS_2026-11-26.md`), but it has **never
> run on GitHub**. The `containers` job could not be tried at all (no Docker locally). Expect to fix small things on the first run,
> especially the container scan, which may report real findings in the base images.

## Jobs
| Job | What it does | Fails the build when |
|---|---|---|
| `secrets` | `scripts/check_secrets.py` over every file git would include | a credential-shaped value is found |
| `backend` | installs `backend/requirements/dev.lock` with `--require-hashes`, `pip check`, **lock freshness** (`scripts/update_locks.sh` then `git diff --exit-code`), `ruff check`, `ruff format --check`, `mypy`, `pytest -rs` against a throw-away PostgreSQL 16 service with `REQUIRE_DB_TESTS=1` | any step fails, a test is skipped for lack of a database, the lock does not match `pyproject.toml` |
| `frontend` | `npm ci`, oxlint, prettier check, `tsc -b`, vitest, production build, Playwright (stubbed API), build credential scan | any step fails |
| `dependency-scan` | `pip-audit` (2.10.1) on `backend/requirements/all.lock`; `npm audit --audit-level=moderate` | a known advisory of the stated severity exists |
| `containers` | builds both Dockerfiles, starts each image and requests the health page / index, then Trivy scans each image (HIGH and CRITICAL, unfixed ignored) | a build fails, a smoke test fails, a fixable HIGH/CRITICAL finding exists |

## Safety properties
* **No secrets.** No job references `secrets.*`. CI uses placeholder, public-by-design values only (a local PostgreSQL password inside the throw-away service,
  `VITE_*` placeholders for the frontend image). Nothing connects to Supabase, a hosted model or production. Checkout does not persist credentials.
* **Pinned actions.** `actions/checkout` v7.0.1, `actions/setup-python` v7.1.0, `actions/setup-node` v7.1.0 and `aquasecurity/trivy-action` v0.36.0 are pinned to
  full commit SHAs (the Trivy pin is the commit behind the annotated v0.36.0 tag, checked against the remote; an annotated tag's own SHA is not a commit), `pip-audit` and `uv` to exact versions. Re-pin deliberately (look up the SHA of the new release tag and review it) rather than floating on tags.
* **Least privilege.** Workflow permission is `contents: read`.
* Python dependencies come only from the hash-pinned lock; the project itself is installed with `--no-deps`.

## First-run checklist (when the owner approves a push)
* Backend: the PostgreSQL 16 service container and `TEST_DATABASE_URL` are untested; local runs used embedded PostgreSQL.
* Frontend: the Playwright job (`npx playwright install --with-deps chromium`) has not been run on Linux at all.
* Containers: neither image has ever been built; expect first-run fixes. The Trivy step prints a table in the log (no SARIF upload, so no extra permission) and fails on fixable HIGH/CRITICAL findings.
* Record the run URL, commit SHA and per-job result in `TEST_RESULTS_2026-11-26.md`; do not mark anything verified before then.

## Running the same checks locally
```powershell
# backend (Windows, embedded PostgreSQL; do not run two suites at once)
cd backend
.\.venv\Scripts\python.exe -m ruff check . ; .\.venv\Scripts\python.exe -m ruff format --check . ; .\.venv\Scripts\python.exe -m mypy
$env:REQUIRE_DB_TESTS="1"; .\.venv\Scripts\python.exe -m pytest -rs
# frontend (use PowerShell or cmd, not Git Bash: vitest cannot find its runner under Git Bash paths)
cd ..\frontend; npm ci; npm run lint; npm run format:check; npm run typecheck; npm test; npm run build; npm audit
```

## When CI fails
* **Lock freshness:** you edited `backend/pyproject.toml` dependencies; run `backend/scripts/update_locks.sh`, review `git diff backend/requirements`, commit the lock. See `DEPENDENCY_MANAGEMENT.md`.
  A rare false alarm is possible if PyPI added files for an already-locked version (the hash list then grows); regenerate and commit.
* **pip-audit / npm audit:** read the advisory, upgrade the one package (`update_locks.sh <package>` / `npm update <package>`), run the tests, or record an accepted
  risk in `DEPENDENCY_SECURITY_REPORT.md` (and add a documented ignore to the workflow only with an owner decision).
* **Trivy:** prefer a newer base image tag; unfixed findings are already ignored. Pin the base image digest once a build is verified.

## Not covered
Deployment, hosted migrations, hosted end-to-end runs and any release automation are out of scope and are deliberately not in CI.

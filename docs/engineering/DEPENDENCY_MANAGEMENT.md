# Dependency management

## Python (backend)
* **Declared** in `backend/pyproject.toml` as compatible ranges (the intent).
* **Locked** in `backend/requirements/` with `uv pip compile --universal --generate-hashes` (Python 3.13, Windows and Linux in one file, every
  artifact hash recorded):

| File | Contents | Used by |
|---|---|---|
| `runtime.lock` | runtime dependencies only (37 pins) | `backend/Dockerfile` |
| `dev.lock` | runtime + `dev` extra (54 pins) | CI `backend` job |
| `all.lock` | runtime + `dev` + `localdb` (embedded PostgreSQL for Windows/offline work) (58 pins) | developer machines, `pip-audit` |

All three agree on every version (`runtime` and `dev` are resolved with `all.lock` as a constraint). The project package itself is not in the lock; it is installed with `--no-deps`.
The locked versions are **exactly the versions already installed and tested on 2026-11-26**; nothing was upgraded to create the lock.

### Install from the lock
```bash
cd backend
pip install --require-hashes --no-deps -r requirements/dev.lock      # CI / Linux; use all.lock on a Windows dev machine
pip install --no-deps -e .
pip check
```
`--require-hashes` makes pip refuse any file whose hash is not in the lock. `uv pip install --require-hashes --no-deps -r requirements/all.lock` also works.

### Update procedure
1. Install `uv` (`pip install uv==0.12.10`, the version CI uses).
2. Changed a dependency range in `pyproject.toml`, or want one package newer:
   `bash backend/scripts/update_locks.sh` (re-resolve, keep everything locked) or `bash backend/scripts/update_locks.sh <package>` (upgrade only that package and what it forces).
3. Review `git diff backend/requirements`. Upgrade **one package at a time**.
4. Run the backend suite, ruff and mypy; run `pip-audit -r backend/requirements/all.lock --no-deps --disable-pip`.
5. Commit `pyproject.toml` and the three locks together. CI fails if they disagree (lock-freshness step).
Lock files use LF line endings; if `uv` on Windows writes CRLF, convert before committing (`sed -i 's/\r$//' requirements/*.lock`).

### Verified on 2026-11-26
* Fresh environments created from the locks: `uv venv` + `uv pip install --require-hashes --no-deps -r requirements/all.lock` (58 packages) and a plain `python -m venv` + `pip install --require-hashes --no-deps -r requirements/dev.lock`
  (54 packages), both followed by editable install of the project and a clean `pip check`. The test run from the locked set is recorded in `TEST_RESULTS_2026-11-26.md`.
* `update_locks.sh` is idempotent: re-running it changes nothing.
* `pip-audit` on `all.lock`: no known vulnerabilities.
* Not verified: installation on Linux or in the Docker image (no Docker, no Linux here); `uvloop` (Linux only) appears in the lock for that reason and was not installed locally.

## npm (frontend)
`frontend/package.json` ranges, `frontend/package-lock.json` is committed and installed with `npm ci`. Update one package with `npm update <package>`, then run lint, format check,
typecheck, vitest, build and `npm audit`. Run vitest from PowerShell or cmd, not Git Bash.

## Base images
`python:3.13-slim`, `node:22-alpine`, `nginx:1.27-alpine` are tag-pinned, not digest-pinned. Pin digests once the images have been built and scanned in CI.

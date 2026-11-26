#!/usr/bin/env bash
# Regenerate the hash-pinned Python lock files from backend/pyproject.toml.
#
#   scripts/update_locks.sh                 # re-resolve; versions already locked are kept (CI uses this to detect a stale lock)
#   scripts/update_locks.sh <package> ...   # additionally upgrade only the named package(s) (and what they force)
#
# Needs `uv` (pip install uv). Run from anywhere; always works on backend/requirements/.
# Review `git diff requirements/` and run the full test suite before committing.
set -euo pipefail
cd "$(dirname "$0")/.."

upgrades=()
for package in "$@"; do upgrades+=(--upgrade-package "$package"); done

common=(--universal --python-version 3.13 --generate-hashes)

# all.lock = runtime + dev + localdb (the embedded-PostgreSQL helper used on developer machines).
# An existing all.lock is used as a preference, so nothing moves unless asked.
uv pip compile pyproject.toml --extra dev --extra localdb "${common[@]}" "${upgrades[@]}" -o requirements/all.lock
# runtime.lock (Docker image) and dev.lock (CI) are constrained to all.lock so all three agree on every version.
uv pip compile pyproject.toml "${common[@]}" -c requirements/all.lock -o requirements/runtime.lock
uv pip compile pyproject.toml --extra dev "${common[@]}" -c requirements/all.lock -o requirements/dev.lock

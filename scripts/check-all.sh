#!/usr/bin/env bash
# Runs every quality gate for SalonOS (macOS/Linux/Git Bash). Same gates as CI.
# Usage (from repo root):  ./scripts/check-all.sh
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ -x "$root/backend/.venv/bin/python" ]; then py="$root/backend/.venv/bin/python"; else py="$root/backend/.venv/Scripts/python.exe"; fi

echo "=== Secret scan ==="
( cd "$root" && python scripts/check_secrets.py )

echo "=== Backend ==="
( cd "$root/backend" && "$py" -m ruff check . && "$py" -m ruff format --check . && "$py" -m mypy && REQUIRE_DB_TESTS=1 "$py" -m pytest -q -rs )

echo "=== Frontend ==="
( cd "$root/frontend" && npm run typecheck && npm run lint && npm run format:check && npm test && npm run build && npm run test:e2e && python ../scripts/check_secrets.py --path dist )

echo "All checks passed."

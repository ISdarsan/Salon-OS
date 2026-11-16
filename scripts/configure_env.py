#!/usr/bin/env python3
"""Create backend/.env and frontend/.env.local from the root .env, safely.

Reads the root `.env` (git-ignored) and writes ONLY the variables each side needs:

  backend/.env         SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, DATABASE_URL (built from the DB password)
  frontend/.env.local  VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY, VITE_API_BASE_URL

Safety rules enforced here:
  * No value is ever printed - only variable NAMES and OK / problem statuses.
  * The secret key is NOT copied anywhere (the API does not use it); the DB password only goes into the
    backend DATABASE_URL (URL-encoded); the frontend file can never contain either.
  * Public values (project URL, publishable key) never need rotation and are always accepted.
  * Refuses to run while the root .env still holds the DATABASE PASSWORD that was exposed earlier (it is
    the one confidential value this tool uses). An exposed SECRET KEY is never copied anywhere; it only
    produces a warning to revoke it. Fingerprints live in scripts/.exposed_fingerprints (git-ignored).
  * Refuses to overwrite existing files without --force; refuses if a target is not git-ignored.
  * Never touches a database or the network.

Usage (repo root):
    python scripts/configure_env.py --dry-run     # show what would happen (names only)
    python scripts/configure_env.py               # write the two files
Options: --db-host / --db-user / --db-port to use the Session pooler instead of the direct host.
"""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

EXPOSED_FINGERPRINTS = ".exposed_fingerprints"
SERVER_ONLY = ("SUPABASE_SECRET_KEY", "SUPABASE_DB_PASSWORD")
# Public by design: never checked against the exposed list, never needs rotation.
PUBLIC_NAMES = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY")
# Confidential values whose earlier exposure matters. The password is USED (blocks); the secret key is NOT
# used by the app, so an exposed one only warns.
BLOCKING_IF_EXPOSED = ("SUPABASE_DB_PASSWORD",)
WARN_IF_EXPOSED = ("SUPABASE_SECRET_KEY",)
PROJECT_URL = re.compile(r"^https://([a-z0-9]{20})\.supabase\.co/?$")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def exposed_names(root: Path, values: dict[str, str]) -> list[str]:
    """Names of variables whose value matches a credential that was exposed earlier."""
    fingerprint_file = root / "scripts" / EXPOSED_FINGERPRINTS
    if not fingerprint_file.exists():
        return []
    known = read_env(fingerprint_file)
    return [
        name
        for name, digest in known.items()
        if name in values and name not in PUBLIC_NAMES and hashlib.sha256(values[name].encode()).hexdigest() == digest
    ]


def is_git_ignored(root: Path, path: Path) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", str(path)], cwd=root, capture_output=True, check=False
    )
    return result.returncode == 0


def fill_template(template: Path, replacements: dict[str, str]) -> str:
    """Copy an .env.example, filling only the keys in `replacements` (comments are preserved)."""
    lines = []
    for line in template.read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in replacements:
            line = f"{key}={replacements[key]}"
        lines.append(line)
    return "\n".join(lines) + "\n"


def build_database_url(project_url: str, password: str, host: str | None, user: str, port: str) -> str:
    match = PROJECT_URL.match(project_url)
    assert match is not None
    ref = match.group(1)
    host = host or f"db.{ref}.supabase.co"
    return f"postgresql+psycopg://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/postgres"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="overwrite existing target files")
    parser.add_argument("--db-host", help="e.g. the Session pooler host; default is the direct host")
    parser.add_argument("--db-user", default="postgres", help="pooler users look like postgres.<project-ref>")
    parser.add_argument("--db-port", default="5432")
    args = parser.parse_args(argv)

    root: Path = args.root
    source = root / ".env"
    backend_target = root / "backend" / ".env"
    frontend_target = root / "frontend" / ".env.local"

    if not source.exists():
        print("root .env not found")
        return 1
    values = read_env(source)

    problems: list[str] = []
    print("Root .env variables:")
    for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "SUPABASE_DB_PASSWORD"):
        present = bool(values.get(name))
        print(f"  {name:26s} {'set' if present else 'MISSING'}")
        if not present and name != "SUPABASE_SECRET_KEY":  # the secret key is optional: the API never uses it
            problems.append(f"{name} is missing from the root .env")

    url = values.get("SUPABASE_URL", "")
    if url and not PROJECT_URL.match(url):
        problems.append("SUPABASE_URL is not of the form https://<project-ref>.supabase.co")
    publishable = values.get("SUPABASE_PUBLISHABLE_KEY", "")
    if publishable and not publishable.startswith("sb_publishable_"):
        problems.append("SUPABASE_PUBLISHABLE_KEY does not start with sb_publishable_ (is a secret key in that slot?)")
    if publishable.startswith("sb_secret_"):
        problems.append("a SECRET key is in SUPABASE_PUBLISHABLE_KEY - it must never reach the browser")

    exposed = exposed_names(root, values)
    stale = [name for name in exposed if name in BLOCKING_IF_EXPOSED]
    for name in stale:
        problems.append(f"{name} is still the credential that was exposed earlier - rotate it first")
    warnings = [
        f"{name} is still the value that was exposed earlier. It is NOT used or copied by the app; "
        "revoke it in Supabase (API Keys) regardless."
        for name in exposed
        if name in WARN_IF_EXPOSED
    ]

    for target in (backend_target, frontend_target):
        label = target.relative_to(root).as_posix()
        if not is_git_ignored(root, target):
            problems.append(f"{label} is not git-ignored; refusing to create it")
        if target.exists() and not args.force:
            problems.append(f"{label} already exists (use --force to overwrite)")

    print("\nPlan (names only):")
    print("  backend/.env         <- SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, DATABASE_URL (from SUPABASE_DB_PASSWORD)")
    print("  frontend/.env.local  <- VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY, VITE_API_BASE_URL")
    print("  never copied         -> SUPABASE_SECRET_KEY (not needed by the app)")

    if warnings:
        print("\nWarnings:")
        for warning in warnings:
            print(f"  - {warning}")
    if problems:
        print("\nNOT CONFIGURED:")
        for problem in problems:
            print(f"  - {problem}")
        return 3 if stale else 2
    if args.dry_run:
        print("\nDry run: no files written.")
        return 0

    backend_values = {
        "SUPABASE_URL": url.rstrip("/"),
        "SUPABASE_PUBLISHABLE_KEY": publishable,
        "DATABASE_URL": build_database_url(
            url, values["SUPABASE_DB_PASSWORD"], args.db_host, args.db_user, args.db_port
        ),
    }
    frontend_values = {
        "VITE_API_BASE_URL": "http://localhost:8000",
        "VITE_SUPABASE_URL": url.rstrip("/"),
        "VITE_SUPABASE_PUBLISHABLE_KEY": publishable,
    }
    backend_text = fill_template(root / "backend" / ".env.example", backend_values)
    frontend_text = fill_template(root / "frontend" / ".env.example", frontend_values)

    # Final guard: server-side secrets must not be in the frontend file, whatever happened above.
    for name in SERVER_ONLY:
        secret = values.get(name)
        if secret and (secret in frontend_text or quote(secret, safe="") in frontend_text):
            print(f"ABORTED: {name} would have been written to the frontend file")
            return 4

    backend_target.write_text(backend_text, encoding="utf-8")
    frontend_target.write_text(frontend_text, encoding="utf-8")
    print("\nWrote backend/.env and frontend/.env.local (values not shown).")
    print("Next: verify with the read-only steps in docs/development/INTEGRATION_ACCEPTANCE.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

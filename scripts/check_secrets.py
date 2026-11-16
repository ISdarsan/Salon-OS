#!/usr/bin/env python3
"""Fail if anything that looks like a real credential is about to be committed.

Scans every file git would include (tracked + untracked-but-not-ignored), so git-ignored `.env`
files are correctly skipped. Run locally before committing and in CI on every push.

    python scripts/check_secrets.py                       # files git would commit
    python scripts/check_secrets.py --path frontend/dist  # every file under a directory (e.g. a build)
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS: dict[str, re.Pattern[str]] = {
    "Supabase secret key": re.compile(r"sb_secret_[A-Za-z0-9_-]{20,}"),
    "JWT / access token": re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),
    "Private key block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"),
    "Database URL with a password": re.compile(
        r"postgres(?:ql)?(?:\+\w+)?://[^:@\s/<>{}$]+:(?!PASSWORD\b|password\b|\$|<|\{|%7B|\*+)[^@\s<>{}$]{6,}@"
    ),
    "Service-role key assignment": re.compile(r"SERVICE_ROLE[A-Z_]*\s*=\s*['\"]?[A-Za-z0-9._-]{20,}"),
}

# Test fixtures deliberately contain fake credential-shaped strings.
ALLOWED_PREFIXES = ("backend/tests/",)
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".pdf", ".xlsx", ".woff2", ".ico", ".lock"}
SKIP_NAMES = {"package-lock.json", "check_secrets.py"}


def candidate_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8", "replace")
    return [ROOT / name for name in output.split("\0") if name]


def files_under(directory: Path) -> list[Path]:
    return [path for path in directory.rglob("*") if path.is_file()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, help="scan every file under this directory instead of git files")
    args = parser.parse_args()

    if args.path:
        target = args.path.resolve()  # relative to the current directory, like any CLI
        if not target.is_dir():
            print(f"--path {args.path} is not a directory; nothing was scanned.", file=sys.stderr)
            return 2
        files = files_under(target)
        if not files:
            print(f"--path {args.path} contains no files; nothing was scanned.", file=sys.stderr)
            return 2
    else:
        files = candidate_files()

    findings: list[str] = []
    for path in files:
        relative = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()
        if (
            not path.is_file()
            or path.suffix.lower() in SKIP_SUFFIXES
            or path.name in SKIP_NAMES
            or relative.startswith(ALLOWED_PREFIXES)
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            for label, pattern in PATTERNS.items():
                if pattern.search(line):
                    findings.append(f"{relative}:{line_number}: possible {label}")

    if findings:
        print("Potential secrets found (values hidden):", file=sys.stderr)
        for finding in findings:
            print(f"  {finding}", file=sys.stderr)
        return 1
    print("No credentials detected in files that would be committed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

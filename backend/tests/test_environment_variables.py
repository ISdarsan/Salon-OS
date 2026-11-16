"""Environment variable names must match between code, .env.example files and docs; no secrets in examples."""

import re
from pathlib import Path

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
BACKEND_ENV_EXAMPLE = ROOT / "backend" / ".env.example"
FRONTEND_ENV_EXAMPLE = ROOT / "frontend" / ".env.example"
FRONTEND_ENV_TYPES = ROOT / "frontend" / "src" / "vite-env.d.ts"

# Settings that are intentionally not part of the example file.
INTERNAL_SETTINGS = {"APP_NAME", "APP_VERSION", "JWT_AUDIENCE", "JWT_LEEWAY_SECONDS"}
# Must always be blank in the committed example (real values are only ever in git-ignored files).
SECRET_NAMES = {"DATABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_JWT_SECRET"}
FORBIDDEN_IN_FRONTEND = re.compile(r"SECRET|PASSWORD|SERVICE|DATABASE|PRIVATE", re.IGNORECASE)


def _parse(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def test_backend_example_names_match_the_settings_class() -> None:
    declared = {name.upper() for name in Settings.model_fields}
    documented = set(_parse(BACKEND_ENV_EXAMPLE))
    assert documented <= declared, f"documented but not read by the code: {documented - declared}"
    assert declared - INTERNAL_SETTINGS <= documented, (
        f"read by the code but undocumented: {declared - INTERNAL_SETTINGS - documented}"
    )


def test_backend_example_holds_placeholders_only() -> None:
    values = _parse(BACKEND_ENV_EXAMPLE)
    for name in SECRET_NAMES | {"SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_JWKS_URL"}:
        assert values[name] == "", f"{name} must be blank in .env.example"
    joined = BACKEND_ENV_EXAMPLE.read_text(encoding="utf-8")
    assert not re.search(r"sb_secret_[A-Za-z0-9_-]{10,}|eyJ[A-Za-z0-9_-]{20,}\.", joined)


def test_frontend_example_names_match_the_typed_env_and_expose_nothing_secret() -> None:
    documented = set(_parse(FRONTEND_ENV_EXAMPLE))
    typed = set(
        re.findall(r"readonly (VITE_[A-Z_]+)\??:", FRONTEND_ENV_TYPES.read_text(encoding="utf-8"))
    )
    assert documented == typed
    for name in documented:
        assert name.startswith("VITE_")  # only VITE_* is exposed to the browser bundle
        assert not FORBIDDEN_IN_FRONTEND.search(name), f"{name} looks like a server-side secret"
    values = _parse(FRONTEND_ENV_EXAMPLE)
    assert values["VITE_SUPABASE_URL"] == "" and values["VITE_SUPABASE_PUBLISHABLE_KEY"] == ""


def test_env_files_with_real_values_are_git_ignored() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in gitignore and ".env.*" in gitignore and "!.env.example" in gitignore

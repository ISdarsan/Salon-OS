"""scripts/configure_env.py: maps the root .env into backend/.env and frontend/.env.local safely.

All credentials here are fake. The tests run in a throw-away git repository.
"""

import hashlib
import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "configure_env.py"
REPO = SCRIPT.parent.parent

URL = "https://abcdefghijklmnopqrst.supabase.co"
PUBLISHABLE = "sb_publishable_FAKEFAKEFAKEFAKEFAKEFAKE0001"
SECRET = "sb_secret_FAKEFAKEFAKEFAKEFAKEFAKE0002"
PASSWORD = "Fake@Pass#word/with!chars"


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("configure_env", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A mini repository with the real .env.example templates and proper .gitignore rules."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # noqa: S607
    (tmp_path / ".gitignore").write_text(
        ".env\n.env.*\n!.env.example\nscripts/.exposed_fingerprints\n"
    )
    for sub in ("backend", "frontend", "scripts"):
        (tmp_path / sub).mkdir()
    (tmp_path / "backend" / ".env.example").write_text(
        (REPO / "backend" / ".env.example").read_text(encoding="utf-8")
    )
    (tmp_path / "frontend" / ".env.example").write_text(
        (REPO / "frontend" / ".env.example").read_text(encoding="utf-8")
    )
    (tmp_path / ".env").write_text(
        f"SUPABASE_URL={URL}\nSUPABASE_PUBLISHABLE_KEY={PUBLISHABLE}\nSUPABASE_SECRET_KEY={SECRET}\n"
        f"SUPABASE_DB_PASSWORD='{PASSWORD}'\n"
    )
    return tmp_path


def run(tool: ModuleType, repo: Path, *args: str) -> int:
    return int(tool.main(["--root", str(repo), *args]))


def test_maps_variables_to_the_right_files_and_never_prints_values(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(tool, repo) == 0
    output = capsys.readouterr().out
    for value in (URL, PUBLISHABLE, SECRET, PASSWORD, "Fake%40Pass"):
        assert value not in output
    backend = (repo / "backend" / ".env").read_text()
    frontend = (repo / "frontend" / ".env.local").read_text()

    assert f"SUPABASE_URL={URL}" in backend
    assert f"SUPABASE_PUBLISHABLE_KEY={PUBLISHABLE}" in backend
    assert (
        "DATABASE_URL=postgresql+psycopg://postgres:Fake%40Pass%23word%2Fwith%21chars@db.abcdefghijklmnopqrst.supabase.co:5432/postgres"
        in backend
    )
    assert "SUPABASE_SECRET_KEY=\n" in backend  # the secret key is NOT copied
    assert SECRET not in backend

    assert f"VITE_SUPABASE_URL={URL}" in frontend
    assert f"VITE_SUPABASE_PUBLISHABLE_KEY={PUBLISHABLE}" in frontend
    assert "VITE_API_BASE_URL=http://localhost:8000" in frontend


def test_frontend_file_never_contains_server_side_secrets(tool: ModuleType, repo: Path) -> None:
    assert run(tool, repo) == 0
    frontend = (repo / "frontend" / ".env.local").read_text()
    for secret in (SECRET, PASSWORD, "Fake%40Pass", "sb_secret_", "DATABASE_URL", "SECRET_KEY"):
        assert secret not in frontend
    assert all(
        line.split("=")[0].startswith("VITE_")
        for line in frontend.splitlines()
        if "=" in line and not line.startswith("#")
    )


def test_pooler_options_change_only_the_connection_string(tool: ModuleType, repo: Path) -> None:
    assert (
        run(
            tool,
            repo,
            "--db-host",
            "pooler.example.test",
            "--db-user",
            "postgres.abcdefghijklmnopqrst",
        )
        == 0
    )
    backend = (repo / "backend" / ".env").read_text()
    assert "@pooler.example.test:5432/postgres" in backend
    assert "postgres.abcdefghijklmnopqrst:" in backend


def _expose(repo: Path, **values: str) -> None:
    lines = [
        f"{name}={hashlib.sha256(value.encode()).hexdigest()}\n" for name, value in values.items()
    ]
    (repo / "scripts" / ".exposed_fingerprints").write_text("".join(lines))


def test_refuses_the_database_password_that_was_exposed_earlier(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _expose(repo, SUPABASE_DB_PASSWORD=PASSWORD)
    assert run(tool, repo) == 3
    output = capsys.readouterr().out
    assert "SUPABASE_DB_PASSWORD is still the credential that was exposed earlier" in output
    assert PASSWORD not in output
    assert (
        not (repo / "backend" / ".env").exists() and not (repo / "frontend" / ".env.local").exists()
    )


def test_the_publishable_key_never_needs_rotation(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It is public by design, so even if its fingerprint is on the exposed list it is accepted."""
    _expose(repo, SUPABASE_PUBLISHABLE_KEY=PUBLISHABLE, SUPABASE_URL=URL)
    assert run(tool, repo) == 0
    output = capsys.readouterr().out
    assert "exposed" not in output and "Warnings" not in output
    assert (
        f"VITE_SUPABASE_PUBLISHABLE_KEY={PUBLISHABLE}"
        in (repo / "frontend" / ".env.local").read_text()
    )


def test_an_exposed_secret_key_only_warns_because_it_is_never_used(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _expose(repo, SUPABASE_SECRET_KEY=SECRET)
    assert run(tool, repo) == 0
    output = capsys.readouterr().out
    assert "Warnings" in output and "SUPABASE_SECRET_KEY" in output and "revoke" in output
    assert SECRET not in output
    for target in (repo / "backend" / ".env", repo / "frontend" / ".env.local"):
        assert SECRET not in target.read_text()


def test_exposed_secret_key_and_password_together_still_block(tool: ModuleType, repo: Path) -> None:
    _expose(repo, SUPABASE_SECRET_KEY=SECRET, SUPABASE_DB_PASSWORD=PASSWORD)
    assert run(tool, repo) == 3
    assert not (repo / "backend" / ".env").exists()


def test_secret_key_is_not_required_in_the_root_env_or_the_backend(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = [
        line
        for line in (repo / ".env").read_text().splitlines()
        if not line.startswith("SUPABASE_SECRET_KEY")
    ]
    (repo / ".env").write_text("\n".join(lines) + "\n")
    assert run(tool, repo) == 0
    assert "missing" not in capsys.readouterr().out
    backend = (repo / "backend" / ".env").read_text()
    assert "SUPABASE_SECRET_KEY=\n" in backend  # present but blank


def test_rotated_credentials_are_accepted_alongside_old_fingerprints(
    tool: ModuleType, repo: Path
) -> None:
    (repo / "scripts" / ".exposed_fingerprints").write_text(
        f"SUPABASE_SECRET_KEY={hashlib.sha256(b'the-old-secret').hexdigest()}\n"
    )
    assert run(tool, repo) == 0


def test_does_not_overwrite_without_force(tool: ModuleType, repo: Path) -> None:
    assert run(tool, repo) == 0
    (repo / "backend" / ".env").write_text("# hand-edited\n")
    assert run(tool, repo) == 2
    assert (repo / "backend" / ".env").read_text() == "# hand-edited\n"
    assert run(tool, repo, "--force") == 0


def test_refuses_when_a_target_is_not_git_ignored(tool: ModuleType, repo: Path) -> None:
    (repo / ".gitignore").write_text(
        ".env\n"
    )  # .env.local no longer ignored, backend/.env still is via ".env"
    assert run(tool, repo) == 2
    assert not (repo / "frontend" / ".env.local").exists()


def test_rejects_a_secret_key_in_the_publishable_slot(tool: ModuleType, repo: Path) -> None:
    text = (repo / ".env").read_text().replace(PUBLISHABLE, SECRET)
    (repo / ".env").write_text(text)
    assert run(tool, repo) == 2
    assert not (repo / "frontend" / ".env.local").exists()


def test_reports_missing_variables_by_name_only(
    tool: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".env").write_text(f"SUPABASE_URL={URL}\n")
    assert run(tool, repo) == 2
    output = capsys.readouterr().out
    assert (
        "SUPABASE_PUBLISHABLE_KEY is missing" in output
        and "SUPABASE_DB_PASSWORD is missing" in output
    )
    assert URL not in output


def test_dry_run_writes_nothing(tool: ModuleType, repo: Path) -> None:
    assert run(tool, repo, "--dry-run") == 0
    assert not (repo / "backend" / ".env").exists()

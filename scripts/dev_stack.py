"""One command to run the whole SalonOS stack on this computer, for testing every role by hand.

    python scripts/dev_stack.py start     # database, backend, frontend, background worker, Ollama check; keeps running
    python scripts/dev_stack.py reset     # throw the local demo data away and build it again (then starts)
    python scripts/dev_stack.py stop      # ask a running stack to stop (it also stops on Ctrl+C)
    python scripts/dev_stack.py status

On Windows, `scripts\\dev.ps1 start|reset|stop|status` runs this with the backend virtual environment.

What runs (all on 127.0.0.1, nothing leaves this computer):
  * PostgreSQL: an embedded local server whose data lives in `.devdata/` (git-ignored). The same Alembic migrations as
    production run, with forced row-level security, so the roles behave exactly as they will for real.
  * The real FastAPI backend on port 8010 and the real frontend (production build) on port 5199.
  * The background worker (expiry, escalation, churn, review links, event detection, case runs, outbox) every 30 s.
  * A stand-in identity provider on 54409 with a TEST SIGN-IN PAGE: http://127.0.0.1:5199/dev-login.html
  * A one-time-code viewer for the public booking page on http://127.0.0.1:54408/ (no SMS provider exists).
  * A check of the local language model (Ollama); without it the agents still work but write no drafts.

Safety: every part refuses to start unless the environment is development, the database is on this computer and the servers
listen on the loopback address (`scripts/dev_guard.py`, proved by `backend/tests/test_dev_guard.py`). There are no passwords:
the sign-in page signs short-lived tokens with a throw-away key that exists only while the stack runs. The demo data is
synthetic. `reset` deletes only a data folder that carries this tool's own marker file.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "scripts"))

import dev_guard  # noqa: E402

DATA = ROOT / ".devdata"
MARKER = DATA / ".salonos-dev-data"
API_PORT, WEB_PORT, IDP_PORT, CODE_PORT = 8010, 5199, 54409, 54408
HOST = dev_guard.BIND_HOST
ISSUER = f"http://{HOST}:{IDP_PORT}"
STOP_FILE = DATA / "stop"
SEEDING = DATA / "seeding-in-progress"
ACCOUNTS_FILE = DATA / "test-accounts.md"
ROLE_LABELS = {
    "admin": ("Admin", "everything, all branches"),
    "hr": ("HR", "staff, attendance, leave, payroll preparation, advance review (all branches)"),
    "accountant": ("Accountant", "verify and pay expenses and advances, payroll payments, finance reports (all branches)"),
    "manager_d1": ("Manager, Demo Branch One", "own branch only"),
    "manager_d2": ("Manager, Demo Branch Two", "own branch only"),
    "staff_d1_1": ("Staff, Branch One", "own work"),
    "staff_d1_2": ("Staff, Branch One", "own work only (has an approved leave: scenario 2)"),
    "staff_d1_3": ("Staff, Branch One", "own work only"),
    "staff_d2_1": ("Staff, Branch Two", "own work"),
    "staff_d2_2": ("Staff, Branch Two", "own work only"),
    "staff_d2_3": ("Staff, Branch Two", "own work only (has a pending leave request)"),
    "customer": ("Customer (portal)", "own visits, reviews and complaints"),
}


# ------------------------------------------------------------------------------------------------ database
def start_database(fresh: bool) -> tuple[object, str]:
    import pixeltable_pgserver as pgserver
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    server = pgserver.get_server(DATA / "pg", cleanup_mode="stop")  # keeps the data when stopped
    base = make_url(server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1))
    engine = create_engine(base, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        exists = connection.execute(text("SELECT 1 FROM pg_database WHERE datname = 'salonos_dev'")).first()
        if not exists:
            connection.execute(text('CREATE DATABASE "salonos_dev"'))
    engine.dispose()
    url = base.set(database="salonos_dev").render_as_string(hide_password=False)
    dev_guard.assert_local_database(url)
    return server, url


def migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.attributes["database_url"] = url
    config.attributes["skip_logging_config"] = True
    command.upgrade(config, "head")


def has_demo_data(url: str) -> bool:
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    try:
        with engine.connect() as c:
            return bool(c.execute(text("SELECT count(*) FROM salonos.organizations")).scalar_one())
    finally:
        engine.dispose()


# ------------------------------------------------------------------------------------------------ identity stand-in
class Idp(BaseHTTPRequestHandler):
    """The test identity provider: publishes the key set and, for the local sign-in page only, signs a token for a demo account."""

    jwks: dict[str, object] = {}
    accounts: dict[str, dict[str, str]] = {}
    sign = staticmethod(lambda who: "")  # replaced at start

    def _send(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", f"http://{HOST}:{WEB_PORT}")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, {})

    def do_GET(self) -> None:  # noqa: N802
        dev_guard.assert_development()  # refuses if the environment was changed while running
        parsed = urlparse(self.path)
        if parsed.path.endswith("/.well-known/jwks.json"):
            self._send(200, self.jwks)
        elif parsed.path == "/dev/accounts":
            self._send(200, [{"key": k, **v} for k, v in self.accounts.items()])
        elif parsed.path == "/dev/session":
            who = (parse_qs(parsed.query).get("account") or [""])[0]
            if who not in self.accounts:
                self._send(404, {"error": "unknown account"})
                return
            self._send(200, self.sign(who))
        else:
            self._send(404, {"error": "this is the local test identity provider"})

    do_POST = do_GET  # noqa: N815

    def log_message(self, *args: object) -> None:
        pass


class CodeViewer(BaseHTTPRequestHandler):
    """Development only: shows the one-time codes the fake message provider holds (there is no SMS provider)."""

    def do_GET(self) -> None:  # noqa: N802
        dev_guard.assert_development()
        from app.services.notification_provider import fake_provider

        parsed = urlparse(self.path)
        codes = fake_provider().codes
        phone = (parse_qs(parsed.query).get("phone") or [""])[0]
        if phone:
            body, kind = json.dumps({"code": (codes.get(phone) or [None])[-1]}), "application/json"
        else:
            rows = "".join(f"<tr><td>{p}</td><td><b>{v[-1]}</b></td></tr>" for p, v in sorted(codes.items()))
            body = (
                "<!doctype html><meta charset=utf-8><meta http-equiv=refresh content=5><title>One-time codes</title>"
                "<h1>One-time codes (development only)</h1><p>Newest code per phone number. This page does not exist in production.</p>"
                f"<table border=1 cellpadding=6><tr><th>Phone</th><th>Code</th></tr>{rows or '<tr><td colspan=2>none yet</td></tr>'}</table>"
            )
            kind = "text/html; charset=utf-8"
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SalonOS test sign-in</title>
<style>
:root{color-scheme:light;font-family:"Geist Variable",system-ui,sans-serif;background:#f6f1e7;color:#30271f}
*{box-sizing:border-box}body{min-height:100vh;margin:0;background:radial-gradient(circle at 85% 12%,rgba(199,151,86,.14),transparent 22rem),#f6f1e7}
.shell{max-width:72rem;margin:auto;padding:3.5rem 1.25rem}.mast{display:flex;align-items:center;gap:.8rem;margin-bottom:2.5rem}.mark{display:grid;width:3rem;height:3rem;place-items:center;border-radius:1rem;background:#30271f;color:#f5d7a1;font-family:Georgia,serif;font-size:1.35rem}.brand{font-family:"Fraunces Variable",Georgia,serif;font-size:1.35rem}.eyebrow{color:#8b6340;font-size:.72rem;font-weight:700;letter-spacing:.16em;text-transform:uppercase}.hero{max-width:38rem;margin-bottom:1.5rem}h1{margin:.35rem 0;font-family:"Fraunces Variable",Georgia,serif;font-size:clamp(2.2rem,6vw,4.25rem);line-height:1.02;letter-spacing:-.035em}.hero p{color:#756858;line-height:1.6}.notice{display:inline-flex;border:1px solid #d8cbb5;border-radius:999px;background:rgba(255,255,255,.55);padding:.45rem .75rem;font-size:.78rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.75rem;list-style:none;margin:0;padding:0}.card{display:grid;min-height:112px;align-content:space-between;border:1px solid #ded2bf;border-radius:1rem;background:rgba(255,255,255,.82);padding:.9rem;box-shadow:0 12px 30px -20px rgba(74,48,31,.35)}.card strong{font-size:.95rem}.card small{margin-top:.35rem;color:#756858}.card button{width:100%;min-height:44px;margin-top:.75rem;border:1px solid #d1c2a8;border-radius:.75rem;background:#30271f;color:#fff;font:inherit;font-weight:700;cursor:pointer}.card button:hover{background:#483642}.card button:focus-visible{outline:3px solid #c79756;outline-offset:2px}@media(max-width:640px){.shell{padding:2rem 1rem}.mast{margin-bottom:1.5rem}.grid{grid-template-columns:1fr}}
</style></head><body>
<main class="shell"><div class="mast"><span class="mark">S</span><span class="brand">SalonOS</span></div>
<div class="hero"><div class="eyebrow">Presentation workspace</div><h1>Choose a role.</h1><p><b>Development only.</b> These synthetic accounts open the same permissions and route guards as the demo.</p></div>
<p class="notice">Local synthetic data · No password required</p>
<ul id="list" class="grid" aria-live="polite">Loading...</ul>
</main>
<script>
const IDP = "__IDP__";
fetch(IDP + "/dev/accounts").then(r => r.json()).then(list => {
  const ul = document.getElementById("list"); ul.textContent = "";
  for (const a of list) {
    const li = document.createElement("li"); li.className = "card";
    const name = document.createElement("strong"); name.textContent = a.label;
    const small = document.createElement("small"); small.textContent = a.can;
    const b = document.createElement("button"); b.textContent = "Enter workspace"; b.onclick = async () => {
      const s = await (await fetch(IDP + "/dev/session?account=" + a.key)).json();
      localStorage.setItem("sb-127-auth-token", JSON.stringify(s)); location.href = "/";
    };
    li.append(name, small, b); ul.append(li);
  }
}).catch(() => { document.getElementById("list").textContent = "The test identity provider is not running."; });
</script></body></html>"""


# ------------------------------------------------------------------------------------------------ pieces
def check_ollama() -> str:
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as response:  # noqa: S310 (loopback)
            names = {m["name"] for m in json.load(response).get("models", [])}
    except Exception:  # noqa: BLE001
        return "NOT RUNNING: install/start Ollama to get agent drafts. Everything else works without it."
    have = [m for m in ("gemma3:4b", "llama3.1:8b") if m in names]
    missing = [m for m in ("gemma3:4b", "llama3.1:8b") if m not in names]
    return f"running; models present: {', '.join(have) or 'none'}" + (f"; missing: {', '.join(missing)}" if missing else "")


def worker_loop(url: str, stop: threading.Event) -> None:
    from app.core.config import get_settings
    from app.db.session import get_database
    from app.services.notification_provider import get_provider
    from app.services.vision.detector import build_detector
    from app.services.worker_ops import run_guarded_cycle

    settings = get_settings()
    provider = get_provider(settings)
    try:
        detector = build_detector(settings)
    except Exception as error:
        detector = None
        print(f"Vision: OFF (detector failed: {error.__class__.__name__})", flush=True)
    else:
        print(
            f"Vision: ON ({detector.version})" if detector is not None
            else "Vision: OFF (model files or VISION_* settings are missing)",
            flush=True,
        )
    try:
        while not stop.is_set():
            try:
                report = run_guarded_cycle(get_database(), settings, provider, detector=detector)
                if report is not None:
                    done = {k: v for k, v in vars(report).items() if k != "errors" and v}
                    if done or report.errors:
                        print(f"worker: {done}" + (f" errors: {report.errors}" if report.errors else ""), flush=True)
            except Exception as error:
                print(f"worker: cycle failed safely: {error.__class__.__name__}", flush=True)
            stop.wait(3)
    finally:
        if detector is not None:
            detector.close()


def stop_running() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    STOP_FILE.write_text("stop", encoding="utf-8")
    print("Stop requested; the running stack will shut down within a few seconds.")


def reset_data() -> None:
    if DATA.exists():
        if not MARKER.exists():
            raise SystemExit(f"Refusing to delete {DATA}: it was not created by this tool (marker file missing).")
        stop_own_database()
        for attempt in range(30):  # Windows releases file handles a little after a process ends
            try:
                shutil.rmtree(DATA)
                break
            except PermissionError:
                if attempt == 29:
                    raise SystemExit(
                        f"Could not remove {DATA}: a file is still in use. Run `dev_stack.py stop`, wait, and run reset again."
                    ) from None
                time.sleep(2)
        print("Local demo data removed.")


def stop_own_database() -> None:
    """Stop the embedded PostgreSQL of THIS demo data folder if it is still running (and no other server)."""
    cluster = DATA / "pg"
    if not (cluster / "postmaster.pid").exists():
        return
    import pixeltable_pgserver as pgserver

    pg_ctl = Path(pgserver.__file__).resolve().parent / "pginstall" / "bin" / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")
    subprocess.run([str(pg_ctl), "-D", str(cluster), "-m", "fast", "-w", "stop"], check=False, capture_output=True)


def run(fresh: bool) -> None:
    dev_guard.assert_safe_to_start("postgresql://localhost/salonos_dev", HOST)  # environment + loopback, before anything starts
    DATA.mkdir(parents=True, exist_ok=True)
    MARKER.write_text("created by scripts/dev_stack.py; safe to delete with `dev_stack.py reset`\n", encoding="utf-8")
    STOP_FILE.unlink(missing_ok=True)
    print("Starting the database ...", flush=True)
    server, url = start_database(fresh)
    migrate(url)
    people = None
    if SEEDING.exists():  # a previous start died half way through loading the demo data: start that part over
        print("The last demo-data load did not finish; rebuilding the demo data.", flush=True)
        server.cleanup()  # type: ignore[attr-defined]
        reset_data()
        DATA.mkdir(parents=True, exist_ok=True)
        MARKER.write_text("created by scripts/dev_stack.py", encoding="utf-8")
        server, url = start_database(True)
        migrate(url)
    if not has_demo_data(url):
        from dev_seed import seed_people

        print("Creating the synthetic organization and people ...", flush=True)
        SEEDING.write_text("x", encoding="utf-8")
        people = seed_people(url)

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    kid = uuid.uuid4().hex[:12]
    jwk = jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update({"kid": kid, "alg": "ES256", "use": "sig"})

    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT p.full_name, p.email, p.auth_user_id, r.key FROM salonos.memberships m "
                "JOIN salonos.user_profiles p ON p.id = m.user_id JOIN salonos.roles r ON r.id = m.role_id "
                "WHERE r.key IN ('owner','hr','accountant','branch_manager','staff','customer') ORDER BY p.full_name"
            )
        ).all()
    engine.dispose()
    by_label = {row.full_name: row for row in rows}

    def person_for(key_: str):  # type: ignore[no-untyped-def]
        wanted = {
            "admin": "Demo Admin", "hr": "Demo Hr", "accountant": "Demo Accountant", "manager_d1": "Demo Manager One",
            "manager_d2": "Demo Manager Two", "customer": "Demo Customer",
        }.get(key_)
        if wanted:
            return by_label[wanted]
        code, n = key_.split("_")[1], int(key_.split("_")[2])
        from dev_seed import STAFF_NAMES

        return by_label[STAFF_NAMES[code.upper()][n - 1]]

    accounts = {k: person_for(k) for k in ROLE_LABELS}

    def sign(who: str) -> dict[str, object]:
        row = accounts[who]
        now = int(time.time())
        token = jwt.encode(
            {"sub": str(row.auth_user_id), "aud": "authenticated", "iss": f"{ISSUER}/auth/v1", "iat": now, "exp": now + 12 * 3600,
             "role": "authenticated", "email": row.email},
            key, algorithm="ES256", headers={"kid": kid},
        )  # fmt: skip
        return {
            "access_token": token, "refresh_token": "dev-stack-refresh", "token_type": "bearer", "expires_in": 43_000,
            "expires_at": now + 43_000,
            "user": {"id": str(row.auth_user_id), "aud": "authenticated", "role": "authenticated", "email": row.email,
                     "app_metadata": {}, "user_metadata": {"full_name": row.full_name}, "created_at": "2026-01-01T00:00:00Z"},
        }  # fmt: skip

    Idp.jwks = {"keys": [jwk]}
    Idp.accounts = {k: {"label": ROLE_LABELS[k][0], "can": ROLE_LABELS[k][1]} for k in ROLE_LABELS}
    Idp.sign = staticmethod(sign)
    idp = ThreadingHTTPServer((HOST, IDP_PORT), Idp)
    threading.Thread(target=idp.serve_forever, daemon=True).start()

    os.environ.update(
        {
            "SALONOS_ENV_FILE": os.devnull, "ENVIRONMENT": "local", "DATABASE_URL": url, "SUPABASE_URL": ISSUER,
            "CORS_ORIGINS": f"http://{HOST}:{WEB_PORT},http://localhost:{WEB_PORT}",
            "PUBLIC_BOOKING_ENABLED": "true", "PUBLIC_LINK_SECRET": uuid.uuid4().hex + uuid.uuid4().hex,
            "PUBLIC_OTP_COOLDOWN_SECONDS": "0", "PUBLIC_OTP_PHONE_PER_HOUR": "100", "PUBLIC_OTP_IP_PER_HOUR": "1000",
            "RATE_LIMIT_BACKEND": "postgres", "RATE_LIMIT_IP_PER_MINUTE": "20000",  # one address, many tabs: a test stack
        }
    )  # fmt: skip
    vision_python = os.environ.get("VISION_PYTHON") or str(ROOT / "datasets" / ".venv-cv" / "Scripts" / "python.exe")
    vision_dir = os.environ.get("VISION_DETECTOR_DIR") or str(ROOT / "datasets" / "phase11")
    vision_checkpoint = os.environ.get("VISION_CHECKPOINT") or str(
        ROOT / "datasets" / "shelf_v1" / "detector_v1" / "runs" / "baseline2" / "final.pt"
    )
    vision_storage = os.environ.get("VISION_STORAGE_DIR") or str(DATA / "vision")
    os.environ.setdefault("VISION_PYTHON", vision_python)
    os.environ.setdefault("VISION_DETECTOR_DIR", vision_dir)
    os.environ.setdefault("VISION_CHECKPOINT", vision_checkpoint)
    os.environ.setdefault("VISION_STORAGE_DIR", vision_storage)
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    for name in ("SUPABASE_SECRET_KEY", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL"):
        os.environ.pop(name, None)
    import uvicorn

    from app.main import app

    api = uvicorn.Server(uvicorn.Config(app, host=HOST, port=API_PORT, log_level="warning"))
    threading.Thread(target=api.run, daemon=True).start()
    for _ in range(100):
        if api.started:
            break
        time.sleep(0.2)
    codes = ThreadingHTTPServer((HOST, CODE_PORT), CodeViewer)
    threading.Thread(target=codes.serve_forever, daemon=True).start()

    if people is not None:
        from dev_seed import seed_domain

        print("Loading the demo business data through the real application ...", flush=True)
        tokens = {k: sign(k)["access_token"] for k in ("admin", "hr", "accountant", "manager_d1", "manager_d2",
                                                       "staff_d1_2", "staff_d2_2")}  # type: ignore[misc]
        seed_domain(url, f"http://{HOST}:{API_PORT}", tokens, people)  # type: ignore[arg-type]
        SEEDING.unlink(missing_ok=True)

    env = {**os.environ, "VITE_API_BASE_URL": f"http://{HOST}:{API_PORT}", "VITE_SUPABASE_URL": ISSUER,
           "VITE_SUPABASE_PUBLISHABLE_KEY": "dev-stack-not-a-real-key"}  # fmt: skip
    npx = shutil.which("npx.cmd") or shutil.which("npx") or "npx"
    out = FRONTEND / "dist-dev"
    print("Building the frontend ...", flush=True)
    subprocess.run([npx, "vite", "build", "--outDir", "dist-dev", "--emptyOutDir"], cwd=FRONTEND, env=env, check=True,
                   stdout=subprocess.DEVNULL)  # fmt: skip
    (out / "dev-login.html").write_text(LOGIN_PAGE.replace("__IDP__", ISSUER), encoding="utf-8")
    preview = subprocess.Popen(
        [npx, "vite", "preview", "--outDir", "dist-dev", "--port", str(WEB_PORT), "--strictPort", "--host", HOST],
        cwd=FRONTEND, env=env, stdout=subprocess.DEVNULL,
    )  # fmt: skip

    stop = threading.Event()
    threading.Thread(target=worker_loop, args=(url, stop), daemon=True).start()
    write_accounts_file()
    print(f"\nOllama: {check_ollama()}")
    print(f"\nREADY\n  App:            http://{HOST}:{WEB_PORT}/\n  Test sign-in:   http://{HOST}:{WEB_PORT}/dev-login.html"
          f"\n  One-time codes: http://{HOST}:{CODE_PORT}/\n  Accounts list:  {ACCOUNTS_FILE}\n  Stop:           Ctrl+C, or `dev_stack.py stop`",
          flush=True)  # fmt: skip
    try:
        while not STOP_FILE.exists():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        preview.terminate()
        api.should_exit = True
        idp.shutdown()
        codes.shutdown()
        server.cleanup()  # type: ignore[attr-defined]
        STOP_FILE.unlink(missing_ok=True)
        print("Stopped. Demo data is kept in .devdata/ (use `reset` to rebuild it).")


def write_accounts_file() -> None:
    lines = [
        "# Local test accounts (synthetic; git-ignored; no passwords exist)",
        "",
        f"Open http://{HOST}:{WEB_PORT}/dev-login.html and press the button for the person you want to be.",
        "Switching person: open the page again. Each role sees only what its permissions allow.",
        "",
        "| Account | What it should be able to do |", "|---|---|",
        *[f"| {label} | {can} |" for label, can in ROLE_LABELS.values()],
        "",
        f"Public booking page (no sign-in): http://{HOST}:{WEB_PORT}/b/demo-salon  (one-time codes: http://{HOST}:{CODE_PORT}/)",
    ]  # fmt: skip
    ACCOUNTS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(prog="dev_stack.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("start", "reset", "stop", "status"))
    command = parser.parse_args().command
    if command == "stop":
        stop_running()
    elif command == "status":
        up = STOP_FILE.parent.exists() and not STOP_FILE.exists()
        print("data folder:", DATA, "(present)" if DATA.exists() else "(none yet)")
        try:
            import urllib.request

            urllib.request.urlopen(f"http://{HOST}:{API_PORT}/api/v1/health", timeout=2)  # noqa: S310
            print("backend: running")
        except Exception:  # noqa: BLE001
            print("backend: not running", "" if up else "")
        print("ollama:", check_ollama())
    else:
        if command == "reset":
            reset_data()
        run(fresh=command == "reset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

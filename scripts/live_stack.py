"""Start a LOCAL live stack for the browser acceptance tests (frontend + backend + PostgreSQL).

Nothing here touches Supabase or any hosted service:
  * PostgreSQL is an embedded, throw-away server (pixeltable-pgserver) in a temp folder.
  * The real Alembic migrations are applied and a synthetic organization is seeded (no real data).
  * The real FastAPI backend runs against it, enforcing row-level security as in production.
  * The only stand-in is the identity provider: a tiny local server publishes a JWKS and the script signs test
    tokens with a throw-away key, so the backend verifies them exactly as it would verify Supabase tokens.
  * The real frontend (production bundle) is served by `vite preview`.

Usage (from the repo root, with the backend virtualenv):
    backend\\.venv\\Scripts\\python.exe scripts\\live_stack.py --state <path-to-state.json> [--pg-port N]
Then run:  cd frontend; $env:LIVE_STATE='<path-to-state.json>'; npx playwright test -c playwright.live.config.ts

The script prints READY once everything is up and stops everything when interrupted or when the file
<state>.stop is created. The state file holds
synthetic people and short-lived test tokens only; keep it outside the repository.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
sys.path.insert(0, str(BACKEND))

IDP_PORT = 54399
API_PORT = 8000
WEB_PORT = 5188
ISSUER_BASE = f"http://127.0.0.1:{IDP_PORT}"


def start_database() -> tuple[object, str]:
    import pixeltable_pgserver as pgserver

    data_dir = Path(tempfile.mkdtemp(prefix="salonos-live-pg-")) / "data"
    server = pgserver.get_server(data_dir, cleanup_mode="delete")
    uri = server.get_uri()
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    base = make_url(uri.replace("postgresql://", "postgresql+psycopg://", 1))
    engine = create_engine(base, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text('CREATE DATABASE "salonos_live"'))
    engine.dispose()
    return server, base.set(database="salonos_live").render_as_string(hide_password=False)


def migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.attributes["database_url"] = url
    config.attributes["skip_logging_config"] = True
    command.upgrade(config, "head")


def seed(url: str) -> dict[str, object]:
    from sqlalchemy import create_engine, text

    from tests.helpers import _grant, _person

    engine = create_engine(url)
    with engine.begin() as c:
        org = c.execute(
            text("INSERT INTO salonos.organizations (name, slug) VALUES ('Live Test Salon', 'live-test') RETURNING id")
        ).scalar_one()

        def branch(name: str, code: str) -> uuid.UUID:
            return c.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code, city, timezone) "
                    "VALUES (:o, :n, :c, 'Testville', 'Asia/Kolkata') RETURNING id"
                ),
                {"o": org, "n": name, "c": code},
            ).scalar_one()

        a1, a2 = branch("Live Branch One", "L1"), branch("Live Branch Two", "L2")
        people = {
            "owner": (_person(c, "live_owner"), "owner", None),
            "manager_a1": (_person(c, "live_manager_one"), "branch_manager", a1),
            "manager_a2": (_person(c, "live_manager_two"), "branch_manager", a2),
            "reception": (_person(c, "live_reception"), "receptionist", a1),
            "accountant": (_person(c, "live_accountant"), "accountant", a1),
            "stylist_login": (_person(c, "live_stylist"), "staff", a1),
            # signed in once, no access yet: the people Users & access gives access to
            "newcomer_one": (_person(c, "live_newcomer_one"), "none", None),
            "newcomer_two": (_person(c, "live_newcomer_two"), "none", None),
            # used only by the access-management live tests, so the other flows keep their personas unchanged
            "delegate_candidate": (_person(c, "live_delegate_candidate"), "branch_manager", a1),
            "legacy_reception": (_person(c, "live_legacy_reception"), "receptionist", a1),
            "legacy_accountant": (_person(c, "live_legacy_accountant"), "accountant", None),
            # a Manager of BOTH branches (second grant added below): the multi-branch switcher
            "manager_both": (_person(c, "live_manager_both"), "branch_manager", a1),
            # role consolidation (migration 0014): reception duties are STAFF plus technical add-ons at one branch
            "desk_staff": (_person(c, "live_desk_staff"), "staff", a1),
            # HR and Accountant profiles (migration 0015): Staff plus a branch-scoped technical add-on
            "hr_staff": (_person(c, "live_hr"), "staff", a1),
            "accountant_staff": (_person(c, "live_accountant_profile"), "staff", a1),
            # a Manager who has NOT been granted the financial reports add-on (the add-on rollout tests)
            "manager_reports": (_person(c, "live_manager_reports"), "branch_manager", a1),
            # a customer with a login, a linked customer record and completed visits (Phase 9 complaints and reviews)
            "customer_login": (_person(c, "live_customer"), "customer", None),
        }
        for person, role, scope in people.values():
            if role != "none":
                _grant(c, person, org, role, scope)
        _grant(c, people["manager_both"][0], org, "branch_manager", a2)
        _grant(c, people["desk_staff"][0], org, "addon_billing_desk", a1)
        _grant(c, people["desk_staff"][0], org, "addon_booking_desk", a1)
        _grant(c, people["manager_reports"][0], org, "addon_financial_reports", a1)
        _grant(c, people["hr_staff"][0], org, "addon_hr", a1)
        _grant(c, people["accountant_staff"][0], org, "addon_accountant", a1)
        stylist = c.execute(
            text(
                "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) "
                "VALUES (:o, 'Live Test Stylist', NULL) RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        c.execute(
            text("INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"),
            {"o": org, "s": stylist, "b": a1},
        )
        # Phase 10: the signed-in staff persona has its OWN staff record (so "My performance" has something to show)
        own_staff = c.execute(
            text(
                "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id) "
                "VALUES (:o, 'Live Login Stylist', :p) RETURNING id"
            ),
            {"o": org, "p": people["stylist_login"][0].profile_id},
        ).scalar_one()
        c.execute(
            text("INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) VALUES (:o, :s, :b)"),
            {"o": org, "s": own_staff, "b": a1},
        )
        # the Phase 9 customer: a signed-in account linked to its own record, with two COMPLETED visits at branch One
        portal_customer = c.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name, user_profile_id) "
                "VALUES (:o, 'Live Portal Customer', :p) RETURNING id"
            ),
            {"o": org, "p": people["customer_login"][0].profile_id},
        ).scalar_one()
        c.execute(
            text("INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"),
            {"c": portal_customer, "b": a1, "o": org},
        )
        cut = c.execute(
            text(
                "INSERT INTO salonos.services (organization_id, name, status, duration_minutes) "
                "VALUES (:o, 'Live Cut', 'active', 60) RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        for day in ("2026-02-02", "2026-02-03"):
            visit = c.execute(
                text(
                    "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
                    "starts_at, ends_at, confirmed_at) VALUES (:o, :b, :c, :s, 'COMPLETED', 'internal', :t, :e, now()) "
                    "RETURNING id"
                ),
                {"o": org, "b": a1, "c": portal_customer, "s": stylist, "t": f"{day}T10:00:00+00", "e": f"{day}T11:00:00+00"},
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id) "
                    "VALUES (:o, :a, :s)"
                ),
                {"o": org, "a": visit, "s": cut},
            )
        customer = c.execute(
            text("INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'Live Test Customer') RETURNING id"),
            {"o": org},
        ).scalar_one()
        # Customers are branch-limited (D-07): the seeded customer is a branch One customer.
        c.execute(
            text("INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"),
            {"c": customer, "b": a1, "o": org},
        )
    engine.dispose()
    return {"org": str(org), "a1": str(a1), "a2": str(a2), "stylist": str(stylist), "customer": str(customer), "people": people}


def make_keys():
    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    kid = uuid.uuid4().hex[:12]
    jwk = jwt.algorithms.ECAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update({"kid": kid, "alg": "ES256", "use": "sig"})
    return key, kid, {"keys": [jwk]}


class Idp(BaseHTTPRequestHandler):
    jwks: dict[str, object] = {}

    def _send(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, {})

    def do_GET(self) -> None:  # noqa: N802
        if self.path.endswith("/.well-known/jwks.json"):
            self._send(200, self.jwks)
        else:
            self._send(404, {"error": "this is a local test identity provider; it only publishes keys"})

    do_POST = do_GET  # noqa: N815

    def log_message(self, *args: object) -> None:
        pass


def make_import_workbook(path: Path) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "LIVE STOCK"
    ws.append(["PRODUCTS", "O.QTY"])
    ws.append(["Live Import Product A", 120])
    ws.append(["Live Import Product B", -3])  # negative: must be excluded
    ws.append(["Unknown Live Item", 5])  # no such product
    ws.append(["SECTION HEADING"])
    wb.save(path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    state_path = Path(args.state)

    server, url = start_database()
    migrate(url)
    seeded = seed(url)

    import jwt

    key, kid, jwks = make_keys()
    Idp.jwks = jwks
    idp = ThreadingHTTPServer(("127.0.0.1", IDP_PORT), Idp)
    threading.Thread(target=idp.serve_forever, daemon=True).start()

    def token(person) -> str:
        now = int(time.time())
        payload = {
            "sub": str(person.auth_user_id), "aud": "authenticated", "iss": f"{ISSUER_BASE}/auth/v1",
            "iat": now, "exp": now + 12 * 3600, "role": "authenticated", "email": person.email,
        }  # fmt: skip
        return jwt.encode(payload, key, algorithm="ES256", headers={"kid": kid})

    os.environ.update(
        {
            "SALONOS_ENV_FILE": os.devnull,
            "ENVIRONMENT": "local",
            "DATABASE_URL": url,
            "SUPABASE_URL": ISSUER_BASE,
            "CORS_ORIGINS": f"http://127.0.0.1:{WEB_PORT},http://localhost:{WEB_PORT}",
        }
    )
    for name in ("SUPABASE_SECRET_KEY", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL"):
        os.environ.pop(name, None)
    import uvicorn

    from app.main import app

    api = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=API_PORT, log_level="warning"))
    threading.Thread(target=api.run, daemon=True).start()

    env = {
        **os.environ,
        "VITE_API_BASE_URL": f"http://127.0.0.1:{API_PORT}",
        "VITE_SUPABASE_URL": ISSUER_BASE,
        "VITE_SUPABASE_PUBLISHABLE_KEY": "live-test-not-a-real-key",
    }
    npx = shutil.which("npx.cmd") or shutil.which("npx") or "npx"
    subprocess.run([npx, "vite", "build", "--outDir", "dist-live", "--emptyOutDir"], cwd=FRONTEND, env=env, check=True)
    preview = subprocess.Popen(
        [npx, "vite", "preview", "--outDir", "dist-live", "--port", str(WEB_PORT), "--strictPort", "--host", "127.0.0.1"],
        cwd=FRONTEND,
        env=env,
    )

    import_file = state_path.parent / "live-stock.xlsx"
    make_import_workbook(import_file)
    people = {
        name: {"email": p.email, "profile_id": str(p.profile_id), "auth_user_id": str(p.auth_user_id), "token": token(p), "role": role}
        for name, (p, role, _scope) in seeded["people"].items()  # type: ignore[union-attr]
    }
    state = {
        "api": f"http://127.0.0.1:{API_PORT}",
        "web": f"http://127.0.0.1:{WEB_PORT}",
        "idp": ISSUER_BASE,
        "org": seeded["org"],
        "a1": seeded["a1"],
        "a2": seeded["a2"],
        "stylist": seeded["stylist"],
        "customer": seeded["customer"],
        "people": people,
        "dsn": url,
        "import_file": str(import_file),
    }
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print("READY", flush=True)
    stop_file = state_path.with_suffix(".stop")  # create this file to shut the stack down cleanly
    stop_file.unlink(missing_ok=True)
    try:
        while not stop_file.exists():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        preview.terminate()
        api.should_exit = True
        idp.shutdown()
        server.cleanup()  # type: ignore[attr-defined]


if __name__ == "__main__":
    main()

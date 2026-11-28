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
CODE_PORT = 54398  # harness-only lookup of the one-time codes the fake provider holds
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
        # one active Manager per branch (migration 0023): the extra Manager personas each get their own branch
        a3, a4 = branch("Live Branch Three", "L3"), branch("Live Branch Four", "L4")
        a5, a6 = branch("Live Branch Five", "L5"), branch("Live Branch Six", "L6")
        a7 = branch("Live Branch Seven", "L7")  # no Manager yet: the access test gives the first one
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
            "delegate_candidate": (_person(c, "live_delegate_candidate"), "branch_manager", a3),
            "legacy_reception": (_person(c, "live_legacy_reception"), "receptionist", a1),
            "legacy_accountant": (_person(c, "live_legacy_accountant"), "accountant", None),
            # a Manager of BOTH branches (second grant added below): the multi-branch switcher
            "manager_both": (_person(c, "live_manager_both"), "branch_manager", a5),
            # role consolidation (migration 0014): reception duties are STAFF plus technical add-ons at one branch
            "desk_staff": (_person(c, "live_desk_staff"), "staff", a1),
            # HR and Accountant profiles (migration 0015): Staff plus a branch-scoped technical add-on
            "hr_staff": (_person(c, "live_hr"), "staff", a1),
            "accountant_staff": (_person(c, "live_accountant_profile"), "staff", a1),
            # a Manager who has NOT been granted the financial reports add-on (the add-on rollout tests)
            "manager_reports": (_person(c, "live_manager_reports"), "branch_manager", a4),
            # a customer with a login, a linked customer record and completed visits (Phase 9 complaints and reviews)
            "customer_login": (_person(c, "live_customer"), "customer", None),
            # the role model of migration 0023: one organization-wide HR (here) and one organization-wide Accountant (`legacy_accountant`)
            "hr_role": (_person(c, "live_hr_role"), "hr", None),
        }
        for person, role, scope in people.values():
            if role != "none":
                _grant(c, person, org, role, scope)
        _grant(c, people["manager_both"][0], org, "branch_manager", a6)
        _grant(c, people["desk_staff"][0], org, "addon_billing_desk", a1)
        _grant(c, people["desk_staff"][0], org, "addon_booking_desk", a1)
        _grant(c, people["manager_reports"][0], org, "addon_financial_reports", a4)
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
    return {"org": str(org), "a1": str(a1), "a2": str(a2), "a7": str(a7), "stylist": str(stylist), "customer": str(customer), "people": people}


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


class CodeLookup(BaseHTTPRequestHandler):
    """HARNESS ONLY (never part of the product): the live stack runs the API in this process, so the one-time codes the
    fake notification provider "sent" can be read here. A browser test asks for the latest code of a phone number."""

    def do_GET(self) -> None:  # noqa: N802
        from urllib.parse import parse_qs, urlparse

        from app.services.notification_provider import fake_provider

        phone = (parse_qs(urlparse(self.path).query).get("phone") or [""])[0]
        codes = fake_provider().codes.get(phone, [])
        body = json.dumps({"code": codes[-1] if codes else None}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def seed_public(url: str, seeded: dict[str, object]) -> dict[str, object]:
    """Synthetic data for the public pages: opening hours and a stylist schedule at branch One (so the slots endpoint has
    free times), three held bookings with their private manage links and two completed visits with their review links."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import create_engine, text

    from app.core.config import get_settings
    from app.services import public_security as sec

    settings = get_settings()
    engine = create_engine(url)
    org, a1, stylist, customer = seeded["org"], seeded["a1"], seeded["stylist"], seeded["customer"]
    now = datetime.now(UTC)
    out: dict[str, object] = {"slug": "live-test"}
    with engine.begin() as c:
        for weekday in range(7):
            c.execute(
                text(
                    "INSERT INTO salonos.branch_business_hours (organization_id, branch_id, weekday, is_open, opens_at, "
                    "closes_at) VALUES (:o, :b, :w, true, '08:00', '22:00')"
                ),
                {"o": org, "b": a1, "w": weekday},
            )
            c.execute(
                text(
                    "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, "
                    "end_time, effective_from) VALUES (:o, :s, :b, :w, '09:00', '20:00', '2000-01-01')"
                ),
                {"o": org, "s": stylist, "b": a1, "w": weekday + 1},
            )
        service = c.execute(
            text("SELECT id FROM salonos.services WHERE organization_id = :o AND name = 'Live Cut'"), {"o": org}
        ).scalar_one()

        def visit(status: str, start: datetime, held_until: datetime | None) -> uuid.UUID:
            appointment = c.execute(
                text(
                    "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
                    "starts_at, ends_at, expires_at, confirmed_at) VALUES (:o, :b, :c, :s, cast(:st AS varchar), 'customer', :t, :e, :x, "
                    "CASE WHEN cast(:st AS varchar) IN ('CONFIRMED', 'COMPLETED') THEN now() END) RETURNING id"
                ),
                {"o": org, "b": a1, "c": customer, "s": stylist, "st": status, "t": start, "e": start + timedelta(hours=1), "x": held_until},
            ).scalar_one()
            c.execute(
                text("INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id) VALUES (:o, :a, :s)"),
                {"o": org, "a": appointment, "s": service},
            )
            return appointment

        for name, days in (("booking_view", 5), ("booking_change", 6), ("booking_cancel", 7)):
            start = (now + timedelta(days=days)).replace(hour=11, minute=0, second=0, microsecond=0)
            appointment = visit("PENDING", start, now + timedelta(days=days - 1))
            out[name] = sec.sign_manage_token(settings, appointment, start)
        for name, days in (("review_high", 3), ("review_low", 4)):
            start = (now - timedelta(days=days)).replace(hour=11, minute=0, second=0, microsecond=0)
            appointment = visit("COMPLETED", start, None)
            # a review link is only for a completed AND billed visit (database rule): an issued invoice, as billing makes it
            number = f"LIVE-RV-{name}"
            c.execute(
                text(
                    "INSERT INTO salonos.invoices (organization_id, branch_id, kind, status, invoice_number, customer_id, "
                    "appointment_id, currency, subtotal, discount_total, total, taxable_total, tax_total, tax_rate_percent, "
                    "tax_treatment, seller_snapshot, customer_snapshot, idempotency_key, request_hash, issued_by) "
                    "SELECT a.organization_id, a.branch_id, 'service', 'issued', :n, a.customer_id, a.id, 'INR', 500, 0, 500, "
                    "446.43, 53.57, 12, 'inclusive', '{}'::jsonb, '{}'::jsonb, :n, repeat('a', 64), :p "
                    "FROM salonos.appointments a WHERE a.id = :a"
                ),
                {"n": number, "a": appointment, "p": seeded["people"]["owner"][0].profile_id},  # type: ignore[index]
            )
            c.execute(
                text(
                    "INSERT INTO salonos.invoice_lines (organization_id, branch_id, invoice_id, line_type, service_id, "
                    "variant_id, description, quantity, price_basis, unit_price, gross_amount, discount_amount, net_amount, "
                    "tax_rate_percent, taxable_amount, tax_amount) SELECT i.organization_id, i.branch_id, i.id, 'service', "
                    ":s, NULL, 'Synthetic service', 1, 'regular', 500, 500, 0, 500, 12, 446.43, 53.57 "
                    "FROM salonos.invoices i WHERE i.appointment_id = :a"
                ),
                {"s": service, "a": appointment},
            )
            expires = now + timedelta(days=20)
            invite = c.execute(
                text(
                    "INSERT INTO salonos.review_invites (organization_id, branch_id, appointment_id, customer_id, expires_at, "
                    "created_by) VALUES (:o, :b, :a, :c, :e, NULL) RETURNING id"
                ),
                {"o": org, "b": a1, "a": appointment, "c": customer, "e": expires},
            ).scalar_one()
            out[name] = sec.sign_review_token(settings, invite, expires)
    engine.dispose()
    return out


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
            # the public booking pages (Stage 13): a throw-away signing secret, limits high enough for a test run
            "PUBLIC_BOOKING_ENABLED": "true",
            "PUBLIC_LINK_SECRET": uuid.uuid4().hex + uuid.uuid4().hex,
            "PUBLIC_OTP_COOLDOWN_SECONDS": "0",
            "PUBLIC_OTP_PHONE_PER_HOUR": "100",
            "PUBLIC_OTP_IP_PER_HOUR": "1000",
            # the shared (PostgreSQL) limiter runs here, so the real-stack suite also exercises it. The per-address limit is
            # raised only because every browser test comes from one address and a full sweep makes thousands of calls a minute.
            "RATE_LIMIT_BACKEND": "postgres",
            "RATE_LIMIT_IP_PER_MINUTE": "20000",
        }
    )
    for name in ("SUPABASE_SECRET_KEY", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL"):
        os.environ.pop(name, None)
    import uvicorn

    from app.main import app

    api = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=API_PORT, log_level="warning"))
    threading.Thread(target=api.run, daemon=True).start()
    codes = ThreadingHTTPServer(("127.0.0.1", CODE_PORT), CodeLookup)
    threading.Thread(target=codes.serve_forever, daemon=True).start()
    public = seed_public(url, seeded)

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
        "a7": seeded["a7"],
        "stylist": seeded["stylist"],
        "customer": seeded["customer"],
        "people": people,
        "dsn": url,
        "public": public,
        "codes": f"http://127.0.0.1:{CODE_PORT}",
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
        codes.shutdown()
        server.cleanup()  # type: ignore[attr-defined]


if __name__ == "__main__":
    main()

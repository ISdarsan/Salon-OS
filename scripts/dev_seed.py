"""Synthetic demo data for the local test stack (`scripts/dev_stack.py`). Nothing here is real: every name, phone number,
e-mail (`@example.test`), GST number and amount is invented, and the data only ever goes into the local database.

Two steps, because some things must go through the real application (so every rule, ledger and number sequence is the
real one) and some are history that the application would refuse to create (past visits, attendance, shelf counts):

* `seed_people` (direct SQL): the organization, two branches, one login per role and person, staff records and schedules.
* `seed_domain` (the running API as the Admin, Managers, HR and Accountant, plus SQL for history): services and rates,
  products, stock, mappings, invoices, expenses, advances, payroll inputs, and facts for all five agent scenarios.

Every function is safe to read as documentation of what the demo contains: see `docs/master/TEST_GUIDE.md`.
"""

from __future__ import annotations

import os
import random
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx2 as httpx
from sqlalchemy import Connection, create_engine, text

ORG_NAME, ORG_SLUG = "Demo Salon (synthetic)", "demo-salon"
BRANCHES = (("Demo Branch One", "D1"), ("Demo Branch Two", "D2"))
STAFF_NAMES = {
    "D1": ("Asha Rao", "Bina Shah", "Chitra Nair"),
    "D2": ("Deepa Menon", "Esha Kulkarni", "Farah Khan"),
}
rng = random.Random(20261127)  # the demo is the same every time it is reset


def _phone() -> str:
    return f"+9198{rng.randint(10**7, 10**8 - 1)}"


def seed_people(url: str) -> dict[str, Any]:
    from tests.helpers import _grant, _person  # the same helpers the backend tests use

    engine = create_engine(url)
    out: dict[str, Any] = {"accounts": {}, "staff": {}}
    with engine.begin() as c:
        org = c.execute(
            text("INSERT INTO salonos.organizations (name, slug) VALUES (:n, :s) RETURNING id"),
            {"n": ORG_NAME, "s": ORG_SLUG},
        ).scalar_one()
        branch_ids: dict[str, uuid.UUID] = {}
        for name, code in BRANCHES:
            branch_ids[code] = c.execute(
                text(
                    "INSERT INTO salonos.branches (organization_id, name, branch_code, city, timezone) "
                    "VALUES (:o, :n, :c, 'Testville', 'Asia/Kolkata') RETURNING id"
                ),
                {"o": org, "n": name, "c": code},
            ).scalar_one()
        out.update(org=org, branches=branch_ids)

        def account(key: str, label: str, role: str, branch: uuid.UUID | None, *addons: str) -> Any:
            person = _person(c, label)
            _grant(c, person, org, role, branch)
            for addon in addons:
                _grant(c, person, org, addon, branch)
            out["accounts"][key] = {"person": person, "role": role, "branch": branch}
            return person

        account("admin", "demo_admin", "owner", None)
        account("hr", "demo_hr", "hr", None)
        account("accountant", "demo_accountant", "accountant", None)
        account("manager_d1", "demo_manager_one", "branch_manager", branch_ids["D1"])
        account("manager_d2", "demo_manager_two", "branch_manager", branch_ids["D2"])
        for code, names in STAFF_NAMES.items():
            for n, full in enumerate(names, start=1):
                key = f"staff_{code.lower()}_{n}"
                person = account(key, full.lower().replace(" ", "_"), "staff", branch_ids[code])
                staff_id = c.execute(
                    text(
                        "INSERT INTO salonos.staff_members (organization_id, full_name, user_profile_id, phone, "
                        "joined_on) VALUES (:o, :n, :p, :ph, '2025-04-01') RETURNING id"
                    ),
                    {"o": org, "n": full, "p": person.profile_id, "ph": _phone()},
                ).scalar_one()
                c.execute(
                    text(
                        "INSERT INTO salonos.staff_branch_assignments (organization_id, staff_id, branch_id) "
                        "VALUES (:o, :s, :b)"
                    ),
                    {"o": org, "s": staff_id, "b": branch_ids[code]},
                )
                for weekday in range(1, 7):  # Mon-Sat (1-6) 10:00-19:00; Sunday (7) is off
                    c.execute(
                        text(
                            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, "
                            "start_time, end_time, effective_from) VALUES (:o, :s, :b, :w, '10:00', '19:00', "
                            "'2025-04-01')"
                        ),
                        {"o": org, "s": staff_id, "b": branch_ids[code], "w": weekday},
                    )
                out["staff"][key] = {"id": staff_id, "name": full, "branch": code}
        customer_person = _person(c, "demo_customer")
        _grant(c, customer_person, org, "customer", None)
        out["accounts"]["customer"] = {"person": customer_person, "role": "customer", "branch": None}
        portal = c.execute(
            text(
                "INSERT INTO salonos.customers (organization_id, full_name, phone, user_profile_id) "
                "VALUES (:o, 'Meera Iyer', :p, :u) RETURNING id"
            ),
            {"o": org, "p": _phone(), "u": customer_person.profile_id},
        ).scalar_one()
        out["portal_customer"] = portal
        c.execute(
            text(
                "INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) "
                "VALUES (:c, :b, :o)"
            ),
            {"c": portal, "b": branch_ids["D1"], "o": org},
        )
        for code, bid in branch_ids.items():
            for weekday in range(7):
                c.execute(
                    text(
                        "INSERT INTO salonos.branch_business_hours (organization_id, branch_id, weekday, is_open, "
                        "opens_at, closes_at) VALUES (:o, :b, :w, :open, :a, :z)"
                    ),
                    {"o": org, "b": bid, "w": weekday, "open": weekday != 6,
                     "a": "10:00" if weekday != 6 else None, "z": "19:00" if weekday != 6 else None},
                )
    engine.dispose()
    return out


class ApiClient:
    def __init__(self, base: str, org: uuid.UUID, token: str) -> None:
        self.http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=60)
        self.prefix = f"/api/v1/organizations/{org}"

    def call(self, method: str, path: str, ok: tuple[int, ...] = (200, 201), **kw: Any) -> Any:
        headers = {"Idempotency-Key": uuid.uuid4().hex} if method == "POST" else {}
        response = self.http.request(method, self.prefix + path, headers=headers, **kw)
        if response.status_code not in ok:
            raise RuntimeError(f"{method} {path} -> {response.status_code}: {response.text[:300]}")
        return response.json() if response.content else None

    def get(self, path: str, **params: Any) -> Any:
        return self.call("GET", path, params=params)

    def post(self, path: str, body: Any = None, ok: tuple[int, ...] = (200, 201)) -> Any:
        return self.call("POST", path, ok=ok, json=body if body is not None else {})

    def put(self, path: str, body: Any) -> Any:
        return self.call("PUT", path, json=body)


SERVICES = (
    ("Haircut", "500.00", 45),
    ("Hair colour", "2500.00", 120),
    ("Beard trim", "200.00", 20),
    ("Facial", "1200.00", 60),
    ("Head massage", "400.00", 30),
)


def seed_domain(url: str, api_base: str, tokens: dict[str, str], people: dict[str, Any]) -> dict[str, Any]:
    org: uuid.UUID = people["org"]
    d1, d2 = people["branches"]["D1"], people["branches"]["D2"]
    admin = ApiClient(api_base, org, tokens["admin"])
    mgr = {"D1": ApiClient(api_base, org, tokens["manager_d1"]), "D2": ApiClient(api_base, org, tokens["manager_d2"])}
    accountant = ApiClient(api_base, org, tokens["accountant"])
    hr = ApiClient(api_base, org, tokens["hr"])
    result: dict[str, Any] = {}

    # --- the owner opts the agents in (the demo does what an owner would do on the Agents screen). Until this is done no agent
    # runs and the worker starts no case by itself (final build Phase 3). Proposals still wait for a person to approve.
    for agent_key in ("orchestrator", "inventory", "scheduling", "quality", "customer_experience"):
        admin.put(f"/agents/{agent_key}/enablement", {"enabled": True})

    # --- billing prerequisites: a synthetic seller identity (an invented GST number, shown as such) --------------------
    for bid in (d1, d2):
        admin.put(
            f"/branches/{bid}/billing/tax-settings",
            {
                "legal_name": "Demo Salon Pvt Ltd (synthetic)",
                "address": "1 Demo Road, Testville",
                "gst_registration_number": "29ABCDE1234F1Z5",
                "tax_rate_percent": "12.00",
            },
        )

    # --- services and rates ---------------------------------------------------------------------------------------
    variants: dict[str, str] = {}
    service_ids: dict[str, str] = {}
    for name, price, minutes in SERVICES:
        created = admin.post(
            "/services",
            {"name": name, "status": "active", "variants": [{"regular_price": price, "duration_minutes": minutes}]},
        )
        service_ids[name] = created["id"]
        variants[name] = created["variants"][0]["id"]

    # --- products, stock and the service-to-product mapping ------------------------------------------------------
    def product(name: str, kind: str, unit: str, **extra: Any) -> str:
        return admin.post("/products", {"name": name, "kind": kind, "base_unit": unit, "status": "active", **extra})["id"]

    colour = product("Colour tube 60 g", "consumable", "g")
    developer = product("Developer 1000 ml", "consumable", "ml")
    shampoo = product("Anti-dandruff shampoo", "retail", "piece")
    serum = product("Hair serum", "retail", "piece")
    conditioner = product("Daily conditioner", "retail", "piece")
    for pid, price in ((shampoo, "249.00"), (serum, "599.00"), (conditioner, "329.00")):
        admin.put(f"/inventory/products/{pid}/profile", {"retail_price": price})
    result["products"] = {"colour": colour, "shampoo": shampoo, "serum": serum}
    for bid, code in ((d1, "D1"), (d2, "D2")):
        mgr[code].post(
            f"/branches/{bid}/stock/entries",
            {
                "movement_type": "opening",
                "reason": "demo opening stock",
                "lines": [
                    {"product_id": colour, "quantity": "600" if code == "D1" else "300", "unit": "g"},
                    {"product_id": developer, "quantity": "2000", "unit": "ml"},
                    {"product_id": shampoo, "quantity": "40" if code == "D1" else "25", "unit": "piece"},
                    {"product_id": serum, "quantity": "20", "unit": "piece"},
                    {"product_id": conditioner, "quantity": "30", "unit": "piece"},
                ],
            },
        )
    mapping = admin.post(
        "/service-mappings",
        {"service_id": service_ids["Hair colour"], "product_id": colour, "quantity_mode": "fixed", "quantity": "60", "unit": "g"},
    )
    admin.post(f"/service-mappings/{mapping['id']}/approve")

    # --- salaries (inputs for payroll) ---------------------------------------------------------------------------------
    for key, info in people["staff"].items():
        admin.post(
            "/salaries",
            {
                "staff_id": str(info["id"]),
                "branch_id": str(people["branches"][info["branch"]]),
                "monthly_salary": "18000.00" if key.endswith("_1") else "15000.00",
                "effective_from": "2026-01-01",
            },
        )

    engine = create_engine(url)
    today = datetime.now(UTC).date()
    with engine.begin() as c:
        customers = _customers(c, org, d1, d2)
        _history(c, org, people, customers, service_ids, variants, today)
        _attendance(c, org, people, today)
        leave = _leave_and_scenarios(c, org, people, customers, service_ids, variants, today, colour, shampoo)
    engine.dispose()
    result["leave"] = leave

    # --- bills through the real billing flow (a mix of services and retail, cash/UPI/card) -------------------------------
    for i in range(10):
        code = "D1" if i % 2 == 0 else "D2"
        bid = d1 if code == "D1" else d2
        who = f"staff_{code.lower()}_{1 + i % 3}"
        lines = [{"variant_id": variants[SERVICES[i % 5][0]], "quantity": 1, "staff_id": str(people["staff"][who]["id"])}]
        body: dict[str, Any] = {
            "walk_in": {"full_name": f"Walk-in guest {i + 1}", "phone": _phone()},
            "lines": lines,
            "payments": [],
        }
        if i % 3 == 0:
            body["sales"] = [{"description": "Anti-dandruff shampoo", "quantity": 1, "unit_price": "249.00", "product_id": shampoo}]
        preview = mgr[code].post(f"/branches/{bid}/invoices/preview", {**body, "payments": []})
        body["payments"] = [{"method": ("cash", "upi", "card")[i % 3], "amount": str(preview.get("total", preview.get("grand_total")))}]
        mgr[code].post(f"/branches/{bid}/invoices", body)

    # --- one billed VISIT (an invoice tied to a completed appointment), so a review link can be created and the review page tried
    found = mgr["D1"].get(f"/appointments?branch_id={d1}&status=COMPLETED&limit=100")
    rows = found.get("items", found) if isinstance(found, dict) else found
    done = [a for a in rows if str(a["status"]).upper() == "COMPLETED" and a.get("staff") and a["services"]]
    if not done:
        raise RuntimeError(f"no completed visit to bill; statuses seen: {sorted({a['status'] for a in rows})}")
    visits = sorted(done, key=lambda a: a["starts_at"], reverse=True)
    visit = visits[0]
    service = visit["services"][0]
    billed: dict[str, Any] = {
        "appointment_id": visit["id"],
        "customer_id": visit["customer"]["id"],
        "lines": [{"variant_id": service.get("variant_id") or service.get("service_variant_id") or service["variant"]["id"],
                   "quantity": 1, "staff_id": visit["staff"]["id"]}],
        "payments": [],
    }
    preview = mgr["D1"].post(f"/branches/{d1}/invoices/preview", billed)
    billed["payments"] = [{"method": "upi", "amount": str(preview.get("total", preview.get("grand_total")))}]
    mgr["D1"].post(f"/branches/{d1}/invoices", billed)

    # --- expenses: one waiting, one verified, one paid, one above-limit candidate --------------------------------------
    categories = admin.get("/expense-categories")
    category = (categories if isinstance(categories, list) else categories.get("items", categories))[0]["id"]
    ids = []
    for title, amount, code in (("Salon towels", "1200.00", "D1"), ("Cleaning supplies", "850.00", "D1"), ("Mirror repair", "4200.00", "D2")):
        bid = d1 if code == "D1" else d2
        exp = mgr[code].post(
            "/expenses",
            {
                "branch_id": str(bid),
                "category_id": category,
                "title": title,
                "amount": amount,
                "expense_date": today.isoformat(),
                "receipt_reference": "Demo folder",
                "submit": True,
            },
        )
        ids.append(exp["id"])
    accountant.post(f"/expenses/{ids[1]}/verify")
    accountant.post(f"/expenses/{ids[1]}/pay", {"payment_method": "upi", "payment_date": today.isoformat()})

    # --- salary advances: one asked, one reviewed by HR ------------------------------------------------------------------
    for key, amount, reason in (("staff_d1_2", "3000.00", "Family function"), ("staff_d2_2", "2000.00", "Medical bill")):
        asker = ApiClient(api_base, org, tokens[key])
        asker.post("/advances", {"amount": amount, "reason": reason, "target_period": today.strftime('%Y-%m')})
    listed = hr.get("/advances", status="REQUESTED")
    for adv in (listed if isinstance(listed, list) else listed.get("items", []))[:1]:
        hr.post(f"/advances/{adv['id']}/review", {"note": "Attendance checked (demo)"})
    result["variants"] = variants
    return result


def _customers(c: Connection, org: uuid.UUID, d1: uuid.UUID, d2: uuid.UUID) -> list[uuid.UUID]:
    names = (
        "Anita Desai", "Bharat Joshi", "Charu Mehta", "Dev Patel", "Eshani Rao", "Farhan Ali", "Gita Pillai",
        "Hari Om", "Isha Verma", "Jai Singh", "Kavya Reddy", "Lata Bose", "Manoj Das", "Nisha Gupta", "Om Prakash",
    )
    out = []
    for i, name in enumerate(names):
        cid = c.execute(
            text("INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, :p) RETURNING id"),
            {"o": org, "n": name, "p": _phone()},
        ).scalar_one()
        c.execute(
            text("INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"),
            {"c": cid, "b": d1 if i % 2 == 0 else d2, "o": org},
        )
        out.append(cid)
    return out


def _appointment(
    c: Connection, org: uuid.UUID, branch: uuid.UUID, customer: uuid.UUID, staff: uuid.UUID, service: str,
    variant: str, start: datetime, status: str, minutes: int = 60,
) -> uuid.UUID:
    row = c.execute(
        text(
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
            "starts_at, ends_at, confirmed_at, completed_at) VALUES (:o, :b, :c, :s, cast(:st as varchar), 'internal', :t, :e, "
            "CASE WHEN cast(:st as varchar) IN ('CONFIRMED','COMPLETED') THEN now() END, "
            "CASE WHEN cast(:st as varchar) = 'COMPLETED' THEN cast(:e as timestamptz) END) "
            "RETURNING id"
        ),
        {"o": org, "b": branch, "c": customer, "s": staff, "st": status, "t": start, "e": start + timedelta(minutes=minutes)},
    ).scalar_one()
    c.execute(
        text(
            "INSERT INTO salonos.appointment_services (organization_id, appointment_id, service_id, variant_id, "
            "duration_minutes) VALUES (:o, :a, :s, :v, :m)"
        ),
        {"o": org, "a": row, "s": service, "v": variant, "m": minutes},
    )
    return row  # type: ignore[no-any-return]


def _at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 0, tzinfo=UTC)


def _history(c, org, people, customers, service_ids, variants, today):  # type: ignore[no-untyped-def]
    """Three months of completed visits (reports, churn and the rating flow have something to read)."""
    staff = list(people["staff"].values())
    names = [s[0] for s in SERVICES]
    d = people["branches"]
    for i, customer in enumerate(customers[:12]):
        for k in range(1, 5):
            day = today - timedelta(days=k * 21 + i)
            member = staff[(i + k) % len(staff)]
            name = names[(i + k) % 5]
            _appointment(
                c, org, d[member["branch"]], customer, member["id"], service_ids[name], variants[name],
                _at(day, 11 + (k % 5)), "COMPLETED",
            )
    # the portal customer has two completed visits at branch One (so the review and complaint screens have something)
    first = people["staff"]["staff_d1_1"]
    for day in (today - timedelta(days=9), today - timedelta(days=3)):
        _appointment(
            c, org, d["D1"], people["portal_customer"], first["id"], service_ids["Haircut"], variants["Haircut"],
            _at(day, 12), "COMPLETED", 45,
        )


def _attendance(c, org, people, today):  # type: ignore[no-untyped-def]
    for key, info in people["staff"].items():
        for back in range(1, 15):
            day = today - timedelta(days=back)
            if day.weekday() == 6:
                continue
            late = rng.random() < 0.15
            absent = rng.random() < 0.05
            c.execute(
                text(
                    "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, "
                    "punched_in_at, punched_out_at, status, source) VALUES (:o, :s, :b, :d, :i, :u, :st, 'manual')"
                ),
                {
                    "o": org, "s": info["id"], "b": people["branches"][info["branch"]], "d": day,
                    "i": None if absent else _at(day, 10).replace(minute=40 if late else 0),
                    "u": None if absent else _at(day, 19),
                    "st": "ABSENT" if absent else ("LATE" if late else "PRESENT"),
                },
            )


def _leave_and_scenarios(c, org, people, customers, service_ids, variants, today, colour, shampoo):  # type: ignore[no-untyped-def]
    d1, d2 = people["branches"]["D1"], people["branches"]["D2"]
    admin_profile = people["accounts"]["admin"]["person"].profile_id
    leave_type = c.execute(
        text("INSERT INTO salonos.leave_types (organization_id, name, is_paid) VALUES (:o, 'Casual leave', true) RETURNING id"),
        {"o": org},
    ).scalar_one()
    soon = today + timedelta(days=2)
    while soon.weekday() == 6:
        soon += timedelta(days=1)
    s_a = people["staff"]["staff_d1_2"]  # S2: approved leave over a confirmed booking
    _appointment(
        c, org, d1, customers[0], s_a["id"], service_ids["Haircut"], variants["Haircut"], _at(soon, 12), "CONFIRMED", 45
    )
    c.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, reason, "
            "status, requested_by, decided_by, decided_at, first_decided_by, first_decided_at) VALUES (:o, :s, :t, :d, :d, "
            "'Family event (demo)', 'APPROVED', :rb, :ap, now(), :ap, now())"
        ),
        {"o": org, "s": s_a["id"], "t": leave_type, "d": soon, "rb": people["accounts"]["staff_d1_2"]["person"].profile_id, "ap": admin_profile},
    )
    pending = people["staff"]["staff_d2_3"]  # a pending request for the Manager to decide
    c.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, reason, "
            "status, requested_by) VALUES (:o, :s, :t, :a, :b, 'Wedding (demo)', 'PENDING', :rb)"
        ),
        {"o": org, "s": pending["id"], "t": leave_type, "a": today + timedelta(days=10), "b": today + timedelta(days=11), "rb": people["accounts"]["staff_d2_3"]["person"].profile_id},
    )
    # S1: every reset has a Branch One shelf zone. The real photo flow is the only S1 source when vision is ON.
    c.execute(
        text(
            "INSERT INTO salonos.shelf_zones (organization_id, branch_id, product_id, name, x0, y0, x1, y1, status, created_by) "
            "VALUES (:o, :b, :p, 'Shampoo shelf', 0.05, 0.10, 0.95, 0.90, 'active', :u)"
        ),
        {"o": org, "b": d1, "p": shampoo, "u": admin_profile},
    )
    vision_on = all(
        os.environ.get(name)
        and os.path.isfile(os.environ[name])
        for name in ("VISION_PYTHON", "VISION_DETECTOR_DIR", "VISION_CHECKPOINT")
        if name != "VISION_DETECTOR_DIR"
    ) and os.path.isdir(os.environ.get("VISION_DETECTOR_DIR", ""))
    if not vision_on:
        c.execute(
            text(
                "INSERT INTO salonos.shelf_observations (organization_id, branch_id, product_id, counted_units, source, "
                "observed_at, created_by) VALUES (:o, :b, :p, 31, 'manual', now() - interval '1 hour', :u)"
            ),
            {"o": org, "b": d1, "p": shampoo, "u": admin_profile},
        )
    # S4: branch Two holds 300 g of colour; seven colour bookings in the next days need 420 g
    # five different working days: moving a Sunday onto Monday would double-book a stylist
    working_days = [d for d in (today + timedelta(days=i) for i in range(1, 8)) if d.weekday() != 6][:5]
    for n in range(7):
        day = working_days[n % 5]
        member = people["staff"][f"staff_d2_{1 + n % 3}"]
        _appointment(
            c, org, d2, customers[1 + n], member["id"], service_ids["Hair colour"], variants["Hair colour"],
            _at(day, 10 + n % 6), "CONFIRMED", 120,
        )
    # S3: a 2-star review of a completed visit and the complaint the system opened for it
    category = c.execute(
        text("SELECT id FROM salonos.complaint_categories WHERE organization_id = :o ORDER BY name LIMIT 1"),
        {"o": org},
    ).scalar_one()
    visit = c.execute(
        text("SELECT id FROM salonos.appointments WHERE organization_id = :o AND customer_id = :c AND status = 'COMPLETED' LIMIT 1"),
        {"o": org, "c": people["portal_customer"]},
    ).scalar_one()
    review = c.execute(
        text(
            "INSERT INTO salonos.reviews (organization_id, branch_id, customer_id, appointment_id, rating, feedback, "
            "original_rating, original_feedback, status) VALUES (:o, :b, :c, :a, 2, 'Waited too long (demo)', 2, "
            "'Waited too long (demo)', 'published') RETURNING id"
        ),
        {"o": org, "b": d1, "c": people["portal_customer"], "a": visit},
    ).scalar_one()
    c.execute(
        text(
            "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, appointment_id, category_id, review_id, "
            "subject, description, submitted_via) VALUES (:o, :b, :c, :a, :k, :r, 'Low rating: waited too long', "
            "'Opened automatically for a rating of 2 (demo).', 'system')"
        ),
        {"o": org, "b": d1, "c": people["portal_customer"], "a": visit, "k": category, "r": review},
    )
    # S5: customers whose last visit is long ago, one with marketing consent and one without
    version = c.execute(
        text(
            "INSERT INTO salonos.consent_versions (organization_id, purpose, version, title, body, status, published_at, "
            "published_by, created_by) VALUES (:o, 'marketing', 1, 'Demo wording (synthetic)', 'Synthetic wording for "
            "the demo only; the real text needs the owner and a lawyer.', 'published', now(), :p, :p) RETURNING id"
        ),
        {"o": org, "p": admin_profile},
    ).scalar_one()
    lapsed = []
    for n, name in enumerate(("Priya Lapsed", "Rohan Lapsed", "Sana Lapsed")):
        cid = c.execute(
            text("INSERT INTO salonos.customers (organization_id, full_name, phone) VALUES (:o, :n, :p) RETURNING id"),
            {"o": org, "n": name, "p": _phone()},
        ).scalar_one()
        c.execute(
            text("INSERT INTO salonos.customer_branch_links (customer_id, branch_id, organization_id) VALUES (:c, :b, :o)"),
            {"c": cid, "b": d1, "o": org},
        )
        for ago in (200, 190, 180):
            _appointment(
                c, org, d1, cid, people["staff"]["staff_d1_3"]["id"], service_ids["Facial"], variants["Facial"],
                _at(today - timedelta(days=ago), 11 + 2 * n), "COMPLETED",
            )
        lapsed.append(cid)
    for cid in lapsed[:2]:
        c.execute(
            text(
                "INSERT INTO salonos.customer_consents (organization_id, customer_id, version_id, decision, source, "
                "recorded_by, recorded_at) VALUES (:o, :c, :v, 'granted', 'staff', :p, clock_timestamp())"
            ),
            {"o": org, "c": cid, "v": version, "p": admin_profile},
        )
    c.execute(text("SELECT salonos_private.refresh_churn(:o, now())"), {"o": org})
    return {"approved_leave_on": soon.isoformat(), "lapsed_customers": [str(x) for x in lapsed]}

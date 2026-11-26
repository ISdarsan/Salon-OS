"""Phase 6 at the database: row-level security, ledger immutability, totals, caps, and the history-policy fix.

Everything here runs as the restricted application role (SET LOCAL ROLE salonos_app + a signed-in user), so it
proves what PostgreSQL itself refuses even if the application code were wrong.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database
from tests.api_helpers import Api
from tests.helpers import Person, World
from tests.phase4_helpers import P4
from tests.phase6_helpers import P6, configure_tax, inv_body, issue, line, pay


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


def run(database: Database, who: Person | None, sql: str, **params: Any) -> list[Any]:
    with database.transaction(who.auth_user_id if who else None) as session:
        result: Any = session.execute(text(sql), params)
        return list(result.all()) if result.returns_rows else [result.rowcount]


def denied(database: Database, who: Person | None, sql: str, **params: Any) -> bool:
    """True when the statement is refused outright or touches no rows."""
    try:
        out = run(database, who, sql, **params)
    except DBAPIError:
        return True
    return out == [0]


@pytest.fixture
def issued(api: Api, world: World, p4: P4, p6: P6) -> dict[str, Any]:
    configure_tax(api, world)
    configure_tax(api, world, world.branch_a2)
    # Role consolidation (T-96): limits bind everyone but the Owner; generous ones keep these scenarios about mechanics.
    api.put(
        world.owner_a,
        "/billing/settings",
        {"discount_limit_percent": "100.00", "refund_limit_amount": "100000.00"},
    )
    return dict(
        issue(
            api,
            p4.reception,
            world.branch_a1,
            inv_body(p4.customer, [line(p6.short)], [pay("cash", "1500.00")]),
        ).json()
    )


def test_every_billing_table_has_forced_rls_and_no_delete(admin: Connection) -> None:
    tables = [
        "billing_settings",
        "branch_tax_settings",
        "invoice_counters",
        "invoices",
        "invoice_lines",
        "payments",
        "membership_cards",
        "cash_reconciliations",
    ]
    for table in tables:
        enabled, forced = admin.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"
            ),
            {"t": f"salonos.{table}"},
        ).one()
        assert enabled and forced, table
        assert not admin.execute(
            text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), 'DELETE')"),
            {"t": f"salonos.{table}"},
        ).scalar_one()
        assert not admin.execute(
            text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), 'TRUNCATE')"),
            {"t": f"salonos.{table}"},
        ).scalar_one()
    # ledger rows can never be updated at all
    for table in ("payments", "invoice_lines", "cash_reconciliations"):
        assert not admin.execute(
            text("SELECT has_table_privilege('salonos_app', CAST(:t AS regclass), 'UPDATE')"),
            {"t": f"salonos.{table}"},
        ).scalar_one()
        assert not admin.execute(
            text(
                "SELECT count(*) > 0 FROM information_schema.column_privileges WHERE grantee = 'salonos_app' AND table_name = :t AND privilege_type = 'UPDATE'"
            ),
            {"t": table},
        ).scalar_one()


def test_an_issued_invoice_cannot_be_edited_by_anyone_with_database_access(
    database: Database, world: World, p4: P4, issued: dict[str, Any], admin: Connection
) -> None:
    for who in (p4.reception, world.manager_a1, world.owner_a):
        assert denied(
            database,
            who,
            "UPDATE salonos.invoices SET total = 1.00, subtotal = 1.00 WHERE id = :i",
            i=issued["id"],
        )
        assert denied(
            database,
            who,
            "UPDATE salonos.invoices SET invoice_number = 'X-1' WHERE id = :i",
            i=issued["id"],
        )
        assert denied(database, who, "DELETE FROM salonos.invoices WHERE id = :i", i=issued["id"])
        assert denied(
            database,
            who,
            "UPDATE salonos.payments SET amount = 1.00 WHERE invoice_id = :i",
            i=issued["id"],
        )
        assert denied(
            database, who, "DELETE FROM salonos.payments WHERE invoice_id = :i", i=issued["id"]
        )
        assert denied(
            database,
            who,
            "UPDATE salonos.invoice_lines SET unit_price = 1.00 WHERE invoice_id = :i",
            i=issued["id"],
        )
    # even the table owner cannot rewrite an issued invoice: the guard trigger refuses it
    with pytest.raises(DBAPIError):
        admin.execute(
            text("UPDATE salonos.invoices SET total = 1.00, subtotal = 1.00 WHERE id = :i"),
            {"i": issued["id"]},
        )
    admin.rollback()
    with pytest.raises(DBAPIError):
        admin.execute(
            text(
                "UPDATE salonos.invoices SET status = 'cancelled', cancelled_at = now(), cancelled_by = :p, cancel_reason = 'try' WHERE id = :i"
            ),
            {"i": issued["id"], "p": world.owner_a.profile_id},
        )
    admin.rollback()  # still refused: the invoice has a net payment


def test_a_cancelled_invoice_is_final(
    database: Database, world: World, p4: P4, issued: dict[str, Any], admin: Connection, api: Api
) -> None:
    api.client.post(
        api.url(f"/invoices/{issued['id']}/refunds"),
        headers={
            **__import__("tests.api_helpers", fromlist=["auth"]).auth(api.keys, p4.reception),
            "Idempotency-Key": uuid.uuid4().hex,
        },
        json={"method": "cash", "amount": "1500.00", "reason": "full return"},
    )
    assert (
        api.post(
            world.manager_a1, f"/invoices/{issued['id']}/cancel", {"reason": "full return"}
        ).status_code
        == 200
    )
    for who in (world.owner_a, world.manager_a1):
        assert denied(
            database,
            who,
            "UPDATE salonos.invoices SET status = 'issued', cancelled_at = NULL, cancelled_by = NULL, cancel_reason = NULL WHERE id = :i",
            i=issued["id"],
        )
    with pytest.raises(DBAPIError):
        admin.execute(
            text("UPDATE salonos.invoices SET note = 'x' WHERE id = :i"), {"i": issued["id"]}
        )
    admin.rollback()


def test_the_ledger_rejects_overpayment_and_over_refund_and_forged_actors(
    database: Database, world: World, p4: P4, issued: dict[str, Any]
) -> None:
    base = {"o": world.org_a, "b": world.branch_a1, "i": issued["id"], "u": p4.reception.profile_id}
    insert = (
        "INSERT INTO salonos.payments (organization_id, branch_id, invoice_id, kind, method, amount, reason, idempotency_key, request_hash, recorded_by) "
        "VALUES (:o, :b, :i, :k, 'cash', :a, :r, :key, 'h', :u)"
    )
    assert denied(
        database, p4.reception, insert, **base, k="payment", a=0.01, r=None, key=uuid.uuid4().hex
    )  # invoice is fully paid
    assert denied(
        database,
        p4.reception,
        insert,
        **base,
        k="refund",
        a=1500.01,
        r="more than received",
        key=uuid.uuid4().hex,
    )
    assert denied(
        database, p4.reception, insert, **base, k="refund", a=10, r=None, key=uuid.uuid4().hex
    )  # a refund needs a reason
    assert not denied(
        database,
        p4.reception,
        insert,
        **base,
        k="refund",
        a=10,
        r="small return",
        key=uuid.uuid4().hex,
    )
    # someone else's name cannot be recorded
    forged = {**base, "u": world.manager_a1.profile_id}
    assert denied(
        database,
        p4.reception,
        insert,
        **forged,
        k="refund",
        a=5,
        r="forged actor",
        key=uuid.uuid4().hex,
    )
    # no right to refund at all
    assert denied(
        database,
        world.accountant_a_all,
        insert,
        **{**base, "u": world.accountant_a_all.profile_id},
        k="refund",
        a=5,
        r="not allowed",
        key=uuid.uuid4().hex,
    )
    assert denied(
        database,
        world.staff_a1,
        insert,
        **{**base, "u": world.staff_a1.profile_id},
        k="payment",
        a=5,
        r=None,
        key=uuid.uuid4().hex,
    )


def test_payments_in_another_branch_or_organization_are_refused(
    database: Database, world: World, p4: P4, issued: dict[str, Any]
) -> None:
    other_branch = (
        "INSERT INTO salonos.payments (organization_id, branch_id, invoice_id, kind, method, amount, reason, idempotency_key, request_hash, recorded_by) "
        "VALUES (:o, :b, :i, 'refund', 'cash', 5, 'wrong branch', :key, 'h', :u)"
    )
    # the composite foreign key ties a payment to the invoice's own branch
    assert denied(
        database,
        p4.reception_a2,
        other_branch,
        o=world.org_a,
        b=world.branch_a2,
        i=issued["id"],
        key=uuid.uuid4().hex,
        u=p4.reception_a2.profile_id,
    )
    assert denied(
        database,
        p4.reception,
        other_branch,
        o=world.org_b,
        b=world.branch_a1,
        i=issued["id"],
        key=uuid.uuid4().hex,
        u=p4.reception.profile_id,
    )


def test_lines_can_only_be_added_while_the_invoice_is_being_issued(
    database: Database, world: World, p4: P4, issued: dict[str, Any], p6: P6
) -> None:
    sql = (
        "INSERT INTO salonos.invoice_lines (organization_id, branch_id, invoice_id, description, price_basis, unit_price, gross_amount, net_amount, "
        "tax_rate_percent, taxable_amount, tax_amount, service_id, variant_id) VALUES (:o, :b, :i, 'late addition', 'regular', 100, 100, 100, 12.00, 89.29, 10.71, :s, :v)"
    )
    for who in (p4.reception, world.owner_a):
        assert denied(
            database,
            who,
            sql,
            o=world.org_a,
            b=world.branch_a1,
            i=issued["id"],
            s=p6.short_service,
            v=p6.short,
        )


def test_invoice_totals_must_match_their_lines(
    database: Database, world: World, p4: P4, p6: P6
) -> None:
    with pytest.raises(DBAPIError), database.transaction(p4.reception.auth_user_id) as session:
        session.execute(text("SET CONSTRAINTS ALL DEFERRED"))
        invoice = uuid.uuid4()
        session.execute(
            text(
                "INSERT INTO salonos.invoices (id, organization_id, branch_id, invoice_number, customer_id, subtotal, total, taxable_total, tax_total, tax_rate_percent, "
                "seller_snapshot, customer_snapshot, idempotency_key, request_hash, issued_by) "
                "VALUES (:id, :o, :b, 'TEST-1', :c, 200, 200, 178.57, 21.43, 12, '{}', '{}', :k, 'h', :u)"
            ),
            {
                "id": invoice,
                "o": world.org_a,
                "b": world.branch_a1,
                "c": p4.customer,
                "k": uuid.uuid4().hex,
                "u": p4.reception.profile_id,
            },
        )
        session.execute(
            text(
                "INSERT INTO salonos.invoice_lines (organization_id, branch_id, invoice_id, description, price_basis, unit_price, gross_amount, net_amount, "
                "tax_rate_percent, taxable_amount, tax_amount, service_id, variant_id) VALUES (:o, :b, :i, 'one line', 'regular', 100, 100, 100, 12, 89.29, 10.71, :s, :v)"
            ),
            {
                "o": world.org_a,
                "b": world.branch_a1,
                "i": invoice,
                "s": p6.short_service,
                "v": p6.short,
            },
        )
        session.execute(
            text("SET CONSTRAINTS ALL IMMEDIATE")
        )  # the deferred totals check fires here: 200 != 100


def test_money_checks_reject_inconsistent_rows(admin: Connection, world: World, p4: P4) -> None:
    bad = (
        "INSERT INTO salonos.invoices (organization_id, branch_id, invoice_number, customer_id, subtotal, total, taxable_total, tax_total, tax_rate_percent, "
        "seller_snapshot, customer_snapshot, idempotency_key, request_hash, issued_by) "
        "VALUES (:o, :b, :n, :c, :sub, :tot, :tx, :tax, :rate, '{}', '{}', :k, 'h', :u)"
    )
    base = {"o": world.org_a, "b": world.branch_a1, "c": p4.customer, "u": p4.reception.profile_id}
    cases = [
        {
            "sub": 100,
            "tot": 90,
            "tx": 80,
            "tax": 10,
            "rate": 12,
        },  # subtotal - discount_total != total
        {"sub": 100, "tot": 100, "tx": 80, "tax": 10, "rate": 12},  # taxable + tax != total
        {"sub": 100, "tot": 100, "tx": 100, "tax": 0, "rate": 120},  # rate out of range
        {"sub": -1, "tot": -1, "tx": -1, "tax": 0, "rate": 0},  # negative
    ]
    for case in cases:
        with pytest.raises(DBAPIError):
            admin.execute(
                text(bad), {**base, **case, "n": f"T-{uuid.uuid4().hex[:6]}", "k": uuid.uuid4().hex}
            )
        admin.rollback()


def test_invoice_counters_are_not_reachable_directly(
    database: Database, world: World, p4: P4, issued: dict[str, Any]
) -> None:
    assert denied(
        database, p4.reception, "SELECT 1 FROM salonos.invoice_counters"
    )  # no privilege at all
    assert denied(database, world.owner_a, "UPDATE salonos.invoice_counters SET last_number = 0")
    assert denied(
        database,
        p4.reception,
        "INSERT INTO salonos.invoice_counters (organization_id, branch_id, last_number) VALUES (:o, :b, 0)",
        o=world.org_a,
        b=world.branch_a1,
    )
    # the function refuses people who cannot issue invoices, and other branches
    assert denied(
        database,
        world.accountant_a_all,
        "SELECT salonos_private.next_invoice_number(:o, :b)",
        o=world.org_a,
        b=world.branch_a1,
    )
    assert denied(
        database,
        p4.reception_a2,
        "SELECT salonos_private.next_invoice_number(:o, :b)",
        o=world.org_a,
        b=world.branch_a1,
    )
    assert denied(
        database,
        None,
        "SELECT salonos_private.next_invoice_number(:o, :b)",
        o=world.org_a,
        b=world.branch_a1,
    )


def test_billing_rows_follow_branch_scope_for_the_restricted_role(
    database: Database, world: World, p4: P4, issued: dict[str, Any]
) -> None:
    sql = "SELECT count(*) FROM salonos.{t}"
    for table in ("invoices", "invoice_lines", "payments"):
        assert run(database, p4.reception, sql.format(t=table))[0][0] >= 1
        assert run(database, world.accountant_a_all, sql.format(t=table))[0][0] >= 1
        for outsider in (
            p4.reception_a2,
            world.accountant_a_a2,
            world.owner_b,
            world.staff_a1,
            world.customer_a,
            world.no_access,
        ):
            assert run(database, outsider, sql.format(t=table))[0][0] == 0, (table, outsider.email)
        assert run(database, None, sql.format(t=table))[0][0] == 0  # not signed in


def test_membership_cards_allow_one_active_card_and_no_expiry(
    admin: Connection, database: Database, world: World, p4: P4
) -> None:
    columns = {
        r[0]
        for r in admin.execute(
            text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'membership_cards' AND table_schema = 'salonos'"
            )
        )
    }
    assert not {c for c in columns if "expir" in c or "valid" in c or "until" in c}
    assert any(
        "'active'" in str(r[0]) and "UNIQUE" in str(r[0])
        for r in admin.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ux_membership_cards_active'")
        )
    )


def test_the_settings_tables_are_owner_controlled(database: Database, world: World, p4: P4) -> None:
    ins = "INSERT INTO salonos.billing_settings (organization_id, membership_fee) VALUES (:o, 1.00)"
    assert denied(database, p4.reception, ins, o=world.org_a)
    assert denied(database, world.manager_a1, ins, o=world.org_a)
    assert not denied(database, world.owner_a, ins, o=world.org_a)
    tax = "INSERT INTO salonos.branch_tax_settings (organization_id, branch_id, tax_rate_percent) VALUES (:o, :b, 5)"
    assert denied(database, p4.reception, tax, o=world.org_a, b=world.branch_a1)
    assert denied(database, world.accountant_a_all, tax, o=world.org_a, b=world.branch_a1)
    assert not denied(database, world.owner_a, tax, o=world.org_a, b=world.branch_a1)


# --------------------------------------------------------------------------- the Phase 4 history-policy finding
@pytest.fixture
def booking(admin: Connection, world: World, p4: P4) -> uuid.UUID:
    appointment = uuid.uuid4()
    admin.execute(
        text(
            "INSERT INTO salonos.appointments (id, organization_id, branch_id, customer_id, staff_id, source, status, starts_at) "
            "VALUES (:a, :o, :b, :c, :s, 'customer', 'PENDING', now() + interval '2 days')"
        ),
        {
            "a": appointment,
            "o": world.org_a,
            "b": world.branch_a1,
            "c": p4.customer_login,
            "s": p4.self_staff,
        },
    )
    admin.commit()
    return appointment


def _history(
    database: Database,
    who: Person,
    world: World,
    appointment: uuid.UUID,
    event: str,
    to_status: str | None = None,
) -> bool:
    return not denied(
        database,
        who,
        "INSERT INTO salonos.appointment_status_history (organization_id, branch_id, appointment_id, event_type, to_status, changed_by) "
        "VALUES (:o, :b, :a, :e, :t, :u)",
        o=world.org_a,
        b=world.branch_a1,
        a=appointment,
        e=event,
        t=to_status,
        u=who.profile_id,
    )


def test_history_rows_can_only_be_written_by_someone_entitled_to_that_change(
    database: Database, world: World, p4: P4, booking: uuid.UUID
) -> None:
    # entitled: front desk and the appointment's own customer (only the customer-side events)
    assert _history(database, p4.reception, world, booking, "edited")
    assert _history(database, world.customer_a, world, booking, "change_requested")
    assert _history(database, world.customer_a, world, booking, "status_changed", "CANCELLED")
    # the finding: a customer used to be able to write any row, including a forged confirmation
    assert not _history(database, world.customer_a, world, booking, "confirmed", "CONFIRMED")
    assert not _history(database, world.customer_a, world, booking, "status_changed", "COMPLETED")
    assert not _history(database, world.customer_a, world, booking, "edited")
    # people who can see nothing about the booking, or have no appointment right, cannot write either
    assert not _history(database, p4.other_customer_login, world, booking, "change_requested")
    assert not _history(database, world.accountant_a_all, world, booking, "edited")
    assert not _history(database, p4.reception_a2, world, booking, "edited")
    assert not _history(database, world.no_access, world, booking, "edited")
    # the stylist assigned to the booking may only record progress; another stylist may not touch it
    assert _history(database, world.staff_a1, world, booking, "status_changed", "IN_PROGRESS")
    assert not _history(database, p4.other_staff, world, booking, "status_changed", "IN_PROGRESS")


@pytest.mark.usefixtures("ready_a1")
def test_the_phase_5_and_4_customer_flows_still_write_history(
    api: Api, world: World, p4: P4, p6: P6
) -> None:
    created = api.post(
        world.customer_a,
        "/portal/bookings",
        {
            "branch_id": str(world.branch_a1),
            "services": [{"service_id": str(p4.svc_known)}],
            "starts_at": "2031-03-03T11:00:00+05:30",
        },
    )
    assert created.status_code == 201, created.text
    ident = created.json()["id"]
    assert api.post(
        world.customer_a,
        f"/portal/appointments/{ident}/change-requests",
        {"kind": "cancel", "message": "please"},
    ).status_code in (200, 201, 204)
    assert api.post(world.customer_a, f"/portal/appointments/{ident}/withdraw", {}).status_code in (
        200,
        204,
    )
    assert api.post(
        p4.reception, f"/appointments/{ident}/confirm", {"staff_id": str(p4.stylist1)}
    ).status_code in (200, 409)


def test_product_sale_lines_are_constrained_and_the_sellable_check_is_scoped(
    database: Database, admin: Connection, world: World, p4: P4
) -> None:
    retail, consumable, draft = (uuid.uuid4() for _ in range(3))
    for pid, kind, status in (
        (retail, "retail", "active"),
        (consumable, "consumable", "active"),
        (draft, "retail", "draft"),
    ):
        admin.execute(
            text(
                "INSERT INTO salonos.products (id, organization_id, name, kind, base_unit, status) "
                "VALUES (:i, :o, :n, :k, 'piece', :s)"
            ),
            {"i": pid, "o": world.org_a, "n": f"Test {kind} {status}", "k": kind, "s": status},
        )
    admin.commit()
    sql = "SELECT salonos_private.sellable_product(:o, :p)"
    ask = {"o": world.org_a}
    # only an active retail product is sellable, and only for someone who can create invoices
    assert run(database, p4.reception, sql, p=retail, **ask)[0][0] is True
    assert run(database, p4.reception, sql, p=consumable, **ask)[0][0] is False
    assert run(database, p4.reception, sql, p=draft, **ask)[0][0] is False
    assert run(database, world.accountant_a_all, sql, p=retail, **ask)[0][0] is False
    assert run(database, None, sql, p=retail, **ask)[0][0] is False
    # the database itself ties the product line shape together
    rules: dict[str, str] = dict(
        admin.execute(
            text(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'salonos.invoice_lines'::regclass AND conname IN "
                "('ck_invoice_lines_type', 'ck_invoice_lines_basis', 'ck_invoice_lines_product')"
            )
        ).all()
    )
    assert (
        "'product'" in rules["ck_invoice_lines_type"]
        and "'sale'" in rules["ck_invoice_lines_basis"]
    )
    assert "product_id IS NULL" in rules["ck_invoice_lines_product"]

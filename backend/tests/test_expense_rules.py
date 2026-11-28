"""Stage 8 (master prompt 3.7, F13): the Manager enters, the Accountant verifies and pays, the Admin approves above the
limit, nobody decides on their own expense, and receipts are private files with type and size checks."""

import hashlib
import uuid
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.api_helpers import Api
from tests.finance_helpers import Fin
from tests.helpers import World
from tests.test_finance_api import TODAY, _expense, _h
from tests.test_phase4_migration import _config, scratch_url  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.4\n" + b"0" * 64
DAY = TODAY.isoformat()
PAY = {"payment_date": DAY, "payment_method": "bank_transfer"}


def upload(api: Api, who: Any, expense_id: str, body: bytes, name: str = "bill.png") -> Any:
    return api.client.post(
        api.url(f"/expenses/{expense_id}/receipts"),
        headers={**_h(api, who), "Content-Type": "application/octet-stream"},
        params={"filename": name},
        content=body,
    )


def new_expense(api: Api, world: World, fin: Fin, amount: str = "900.00") -> dict[str, Any]:
    created = _expense(api, fin.submitter, world.branch_a1, amount)
    assert created.status_code == 201, created.text
    return dict(created.json())


# --------------------------------------------------------------------------- the F13 workflow
def test_the_manager_enters_the_accountant_verifies_and_pays(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api, acct = fapi, world.accountant_a_all
    exp = new_expense(api, world, fin)
    assert exp["status"] == "SUBMITTED"
    # the Manager (who enters expenses) can neither verify nor reject nor pay
    for step in ("verify", "pay"):
        body = PAY if step == "pay" else {}
        assert api.post(world.manager_a1, f"/expenses/{exp['id']}/{step}", body).status_code == 403
    assert (
        api.post(world.manager_a1, f"/expenses/{exp['id']}/reject", {"reason": "no"}).status_code
        == 403
    )
    # not payable before it is verified
    assert api.post(acct, f"/expenses/{exp['id']}/pay", PAY).status_code == 409
    verified = api.post(acct, f"/expenses/{exp['id']}/verify").json()
    assert verified["status"] == "VERIFIED" and verified["decided_by"] == str(acct.profile_id)
    paid = api.post(acct, f"/expenses/{exp['id']}/pay", PAY).json()
    assert paid["status"] == "PAID" and paid["paid_by"] == str(acct.profile_id)
    # verified and paid expenses reach the reports (the only counted states besides SUBMITTED, shown apart)
    summary = api.get(acct, "/finance/summary", month=DAY[:7]).json()
    assert summary["expenses"]["paid"] == "900.00"


def test_a_returned_expense_comes_back_with_its_reason_and_goes_through_again(
    fapi: Api, world: World, fin: Fin
) -> None:
    api, acct = fapi, world.accountant_a_all
    exp = new_expense(api, world, fin)
    rejected = api.post(acct, f"/expenses/{exp['id']}/reject", {"reason": "bill is unreadable"})
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["rejection_reason"] == "bill is unreadable"
    assert api.post(acct, f"/expenses/{exp['id']}/verify").status_code == 409
    body = {
        "category_id": exp["category_id"],
        "title": "Towels (clear bill)",
        "amount": "900.00",
        "expense_date": DAY,
    }
    assert api.put(fin.submitter, f"/expenses/{exp['id']}", body).json()["status"] == "DRAFT"
    assert api.post(fin.submitter, f"/expenses/{exp['id']}/submit").json()["status"] == "SUBMITTED"
    assert api.post(acct, f"/expenses/{exp['id']}/verify").json()["status"] == "VERIFIED"


def test_nobody_decides_on_their_own_expense_except_the_admin_with_a_reason(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api, owner = fapi, world.owner_a
    exp = _expense(api, owner, world.branch_a1, "200.00").json()
    assert api.post(owner, f"/expenses/{exp['id']}/verify").status_code == 403
    ok = api.post(owner, f"/expenses/{exp['id']}/verify", {"override_reason": "Only Admin on duty"})
    assert ok.status_code == 200 and ok.json()["override_reason"] == "Only Admin on duty"
    assert api.post(owner, f"/expenses/{exp['id']}/pay", PAY).status_code == 403
    assert (
        api.post(
            owner, f"/expenses/{exp['id']}/pay", {**PAY, "override_reason": "Only Admin on duty"}
        ).status_code
        == 200
    )
    rows = admin.execute(
        text(
            "SELECT count(*) FROM salonos.audit_logs WHERE organization_id = :o AND action = 'expense.separation_override'"
        ),
        {"o": world.org_a},
    ).scalar_one()
    assert rows == 2  # verify and pay, each audited with its reason


def test_the_database_refuses_a_self_decision_without_an_override_reason(
    admin: Connection, world: World, fin: Fin
) -> None:
    cat = admin.execute(
        text("SELECT id FROM salonos.expense_categories WHERE organization_id = :o LIMIT 1"),
        {"o": world.org_a},
    ).scalar_one()
    eid = admin.execute(
        text(
            "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, "
            "status, created_by, submitted_at) VALUES (:o, :b, :c, 'x', 10, CURRENT_DATE, 'SUBMITTED', :p, now()) "
            "RETURNING id"
        ),
        {"o": world.org_a, "b": world.branch_a1, "c": cat, "p": world.owner_a.profile_id},
    ).scalar_one()
    admin.commit()
    with pytest.raises(DBAPIError, match="ck_expenses_no_self_decision"):
        admin.execute(
            text(
                "UPDATE salonos.expenses SET status = 'VERIFIED', decided_by = created_by, decided_at = now() "
                "WHERE id = :e"
            ),
            {"e": eid},
        )
    admin.rollback()


def test_the_self_approval_switch_is_gone(fapi: Api, world: World, admin: Connection) -> None:
    api = fapi
    settings = api.get(world.owner_a, "/finance/settings").json()["organization"]
    assert settings["allow_self_approval"] is False
    exists = admin.execute(
        text(
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'salonos' "
            "AND table_name = 'finance_settings' AND column_name = 'allow_self_approval'"
        )
    ).scalar_one()
    assert exists == 0


# --------------------------------------------------------------------------- receipts
def test_receipts_are_private_checked_files(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api, acct = fapi, world.accountant_a_all
    exp = new_expense(api, world, fin)
    ok = upload(api, fin.submitter, exp["id"], PNG, "../../etc/bill?.png")
    assert ok.status_code == 201, ok.text
    receipt = ok.json()
    assert receipt["content_type"] == "image/png" and receipt["size_bytes"] == len(PNG)
    assert receipt["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert "/" not in receipt["filename"] and "?" not in receipt["filename"]
    assert (
        upload(api, fin.submitter, exp["id"], JPEG, "x.jpg").json()["content_type"] == "image/jpeg"
    )
    assert (
        upload(api, fin.submitter, exp["id"], PDF, "x.pdf").json()["content_type"]
        == "application/pdf"
    )
    # the file's own signature decides: a text file renamed .png and a script are refused
    assert upload(api, fin.submitter, exp["id"], b"hello", "bill.png").status_code == 422
    assert (
        upload(api, fin.submitter, exp["id"], b"<script>alert(1)</script>", "a.pdf").status_code
        == 422
    )
    assert upload(api, fin.submitter, exp["id"], b"", "empty.png").status_code == 422
    # 5 MB is the limit
    assert (
        upload(api, fin.submitter, exp["id"], PNG + b"0" * (5 * 1024 * 1024), "big.png").status_code
        == 422
    )
    # only the creator attaches; others who can see it can read the list and download
    assert upload(api, world.manager_a1, exp["id"], PNG).status_code in (403, 404)
    listed = api.get(acct, f"/expenses/{exp['id']}/receipts").json()
    assert len(listed) == 3 and all("content" not in r for r in listed)
    shown = api.client.get(
        api.url(f"/expenses/{exp['id']}/receipts/{receipt['id']}"), headers=_h(api, acct)
    )
    assert shown.status_code == 200 and shown.content == PNG
    assert shown.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in shown.headers["cache-control"]
    assert api.get(acct, "/expenses").json()[0]["receipt_count"] == 3


def test_receipts_follow_the_expense_visibility_and_stop_after_verification(
    fapi: Api, world: World, fin: Fin
) -> None:
    api, acct = fapi, world.accountant_a_all
    exp = new_expense(api, world, fin)
    receipt = upload(api, fin.submitter, exp["id"], PNG).json()
    # an accountant limited to another branch, another organization and a stranger see nothing
    other = api.client.get(
        api.url(f"/expenses/{exp['id']}/receipts/{receipt['id']}"),
        headers=_h(api, world.accountant_a_a2),
    )
    assert other.status_code == 404
    for blocked in (world.owner_b, world.no_access, world.customer_a, world.staff_a1):
        assert api.get(blocked, f"/expenses/{exp['id']}/receipts").status_code in (403, 404)
    assert api.get(acct, f"/expenses/{uuid.uuid4()}/receipts").status_code == 404
    assert api.post(acct, f"/expenses/{exp['id']}/verify").status_code == 200
    assert (
        upload(api, fin.submitter, exp["id"], PNG).status_code == 409
    )  # no change after verification


def test_at_most_five_receipts_per_expense(fapi: Api, world: World, fin: Fin) -> None:
    api = fapi
    exp = new_expense(api, world, fin)
    for _ in range(5):
        assert upload(api, fin.submitter, exp["id"], PNG).status_code == 201
    assert upload(api, fin.submitter, exp["id"], PNG).status_code == 422


def test_the_database_refuses_a_wrong_type_or_a_mismatched_size(
    admin: Connection, world: World, fin: Fin
) -> None:
    cat = admin.execute(
        text("SELECT id FROM salonos.expense_categories WHERE organization_id = :o LIMIT 1"),
        {"o": world.org_a},
    ).scalar_one()
    eid = admin.execute(
        text(
            "INSERT INTO salonos.expenses (organization_id, branch_id, category_id, title, amount, expense_date, status, "
            "created_by) VALUES (:o, :b, :c, 'x', 10, CURRENT_DATE, 'DRAFT', :p) RETURNING id"
        ),
        {"o": world.org_a, "b": world.branch_a1, "c": cat, "p": fin.submitter.profile_id},
    ).scalar_one()
    admin.commit()
    insert = (
        "INSERT INTO salonos.expense_receipts (organization_id, branch_id, expense_id, filename, content_type, "
        "size_bytes, sha256, content, uploaded_by) VALUES (:o, :b, :e, 'f', :t, :n, 'x', :c, :p)"
    )
    base = {"o": world.org_a, "b": world.branch_a1, "e": eid, "p": fin.submitter.profile_id}
    with pytest.raises(DBAPIError, match="ck_expense_receipts_type"):
        admin.execute(text(insert), {**base, "t": "text/html", "n": 3, "c": b"abc"})
    admin.rollback()
    with pytest.raises(DBAPIError, match="ck_expense_receipts_size"):
        admin.execute(text(insert), {**base, "t": "image/png", "n": 5, "c": b"abc"})
    admin.rollback()
    with pytest.raises(DBAPIError, match="ck_expense_receipts_size"):
        admin.execute(text(insert), {**base, "t": "image/png", "n": 5242881, "c": b"abc"})
    admin.rollback()


# --------------------------------------------------------------------------- migration
def test_0029_converts_approved_to_verified_and_round_trips(scratch_url: str) -> None:  # noqa: F811
    config = _config(scratch_url)
    command.upgrade(config, "0028_workforce_payroll")
    engine = create_engine(scratch_url)
    command.upgrade(config, "0029_expense_verification")
    with engine.connect() as c:
        holders = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT r.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE p.key = 'expense.verify'"
                )
            )
        }
        assert {"accountant", "owner"} <= holders
        assert not c.execute(
            text("SELECT 1 FROM salonos.permissions WHERE key = 'expense.approve'")
        ).first()
        pay_holders = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT r.key FROM salonos.roles r JOIN salonos.role_permissions rp ON rp.role_id = r.id "
                    "JOIN salonos.permissions p ON p.id = rp.permission_id WHERE p.key = 'expense.pay'"
                )
            )
        }
        assert "branch_manager" not in pay_holders and "accountant" in pay_holders
    command.downgrade(config, "0028_workforce_payroll")
    with engine.connect() as c:
        assert c.execute(
            text("SELECT to_regclass('salonos.expense_receipts') IS NULL")
        ).scalar_one()
        assert c.execute(
            text("SELECT 1 FROM salonos.permissions WHERE key = 'expense.approve'")
        ).first()
    command.upgrade(config, "head")
    engine.dispose()

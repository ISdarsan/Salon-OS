"""C4 fixes, item 4 (D-055 completed, D-067 a and b): who may prepare, resolve, draft, approve and pay.

The Manager has no payroll or advance rights; HR prepares payroll and drafts salaries; the Admin approves salary drafts
and advances HR has not reviewed. Synthetic data only."""

from typing import Any

from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.finance_helpers import Fin
from tests.helpers import World

PERIOD = "2031-03"


def _body(world: World, fin: Fin, salary: str, start: str) -> dict[str, Any]:
    return {
        "staff_id": str(fin.emp),
        "branch_id": str(world.branch_a1),
        "monthly_salary": salary,
        "effective_from": start,
    }


def test_the_manager_can_no_longer_resolve_a_day_generate_or_submit_payroll_or_decide_advances(
    fapi: Api, world: World, fin: Fin
) -> None:
    api, manager = fapi, world.manager_a1
    path = f"/branches/{world.branch_a1}/payroll"
    resolve = {
        "staff_id": str(fin.plain_emp),
        "work_date": "2026-01-26",
        "resolution": "absent",
        "reason": "Synthetic",
    }
    assert api.post(manager, f"{path}/resolve-day", resolve).status_code == 403
    assert api.post(manager, f"{path}/runs", {"period": PERIOD}).status_code == 403
    run = api.post(fin.hr_a1, f"{path}/runs", {"period": PERIOD})
    assert run.status_code == 200, run.text  # HR prepares payroll
    assert api.post(manager, f"/payroll/runs/{run.json()['id']}/submit").status_code == 403
    assert api.get(manager, "/payroll/runs").status_code == 403
    assert api.get(manager, "/advances").status_code == 403
    requested = api.post(fin.emp_login, "/advances", {"amount": "500.00", "reason": "need"}).json()
    for verb, body in (("review", {"note": "x"}), ("approve", {}), ("reject", {"reason": "no"})):
        assert api.post(manager, f"/advances/{requested['id']}/{verb}", body).status_code == 403
    # HR may resolve a day; the Manager keeps attendance correction and leave approval (first step)
    hr_answer = api.post(fin.hr_a1, f"{path}/resolve-day", resolve).status_code
    assert hr_answer in (
        204,
        409,
    )  # allowed; 409 only because this synthetic day is not an open one


def test_hr_drafts_a_salary_and_only_the_admin_makes_it_count(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    body = _body(world, fin, "31000.00", "2031-05-01")
    assert api.post(world.manager_a1, "/salaries", body).status_code == 403
    draft = api.post(fin.hr_a1, "/salaries", body)
    assert draft.status_code == 201, draft.text
    assert draft.json()["status"] == "draft"
    salary_id = draft.json()["id"]
    # a draft changes nothing: the current salary is still open, and it is not what payroll or advances read
    current = [
        s
        for s in api.get(world.owner_a, "/salaries", staff_id=str(fin.emp)).json()
        if s["status"] == "active"
    ]
    assert [(s["monthly_salary"], s["effective_to"]) for s in current] == [("25000.00", None)]
    # HR cannot approve its own draft, nobody without salary.manage can, and the Manager cannot even see it
    assert api.post(fin.hr_a1, f"/salaries/{salary_id}/approve").status_code == 403
    assert api.post(world.manager_a1, f"/salaries/{salary_id}/approve").status_code == 403
    assert api.post(world.accountant_a_all, f"/salaries/{salary_id}/approve").status_code == 403
    # the Admin approves: it becomes active and the previous salary closes the day before
    approved = api.post(world.owner_a, f"/salaries/{salary_id}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "active"
    history = api.get(world.owner_a, "/salaries", staff_id=str(fin.emp)).json()
    assert [(h["monthly_salary"], h["status"], h["effective_to"]) for h in history] == [
        ("31000.00", "active", None),
        ("25000.00", "active", "2031-04-30"),
    ]
    row = admin.execute(
        text("SELECT approved_by, created_by FROM salonos.salary_structures WHERE id = :i"),
        {"i": salary_id},
    ).one()
    assert row[0] == world.owner_a.profile_id and row[0] != row[1]
    assert api.post(world.owner_a, f"/salaries/{salary_id}/approve").status_code == 409  # final


def test_a_rejected_draft_never_applies_and_the_database_refuses_self_approval(
    fapi: Api, world: World, fin: Fin, admin: Connection
) -> None:
    api = fapi
    draft = api.post(fin.hr_a1, "/salaries", _body(world, fin, "99000.00", "2031-07-01")).json()
    rejected = api.post(world.owner_a, f"/salaries/{draft['id']}/reject")
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert api.post(world.owner_a, f"/salaries/{draft['id']}/approve").status_code == 409
    active = [
        s["monthly_salary"]
        for s in api.get(world.owner_a, "/salaries", staff_id=str(fin.emp)).json()
        if s["status"] == "active"
    ]
    assert "99000.00" not in active
    import pytest
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError, match="not_self_approved"):
        admin.execute(
            text("UPDATE salonos.salary_structures SET approved_by = created_by WHERE id = :i"),
            {"i": draft["id"]},
        )
    admin.rollback()


def test_hr_cannot_draft_for_another_branch_and_the_admin_creates_active_salaries_directly(
    fapi: Api, world: World, fin: Fin
) -> None:
    api = fapi
    other_branch = {
        "staff_id": str(fin.emp_a2),
        "branch_id": str(world.branch_a2),
        "monthly_salary": "21000.00",
        "effective_from": "2031-08-01",
    }
    assert api.post(fin.hr_a1, "/salaries", other_branch).status_code == 403  # HR of A1 only
    direct = api.post(world.owner_a, "/salaries", other_branch)
    assert direct.status_code == 201 and direct.json()["status"] == "active"

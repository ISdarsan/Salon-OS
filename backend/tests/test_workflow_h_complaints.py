"""Workflow H: complaint, branch and staff assignment, investigation, resolution, customer history, analytics.

Analytics are checked against counts taken straight from the persisted `complaints` rows, so a report that drifts from
the ledger (or counts an invalid or duplicate event) fails here."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.feedback_helpers import Fb, submit_complaint
from tests.helpers import World
from tests.phase4_helpers import P4, TZ_NAME
from tests.reports_helpers import local_today, metrics, rep, table_rows


@pytest.fixture
def zoned(admin: Connection, world: World) -> None:
    admin.execute(
        text("UPDATE salonos.branches SET timezone = :tz WHERE organization_id = :o"),
        {"tz": TZ_NAME, "o": world.org_a},
    )
    admin.commit()


def status_of(api: Api, who: Any, cid: str, to: str, **extra: Any) -> Any:
    return api.post(who, f"/complaints/{cid}/status", {"to_status": to, **extra})


def db_counts(admin: Connection, org: Any) -> dict[str, int]:
    return {
        r[0]: r[1]
        for r in admin.execute(
            text(
                "SELECT status, count(*) FROM salonos.complaints WHERE organization_id = :o GROUP BY status"
            ),
            {"o": org},
        )
    }


def window() -> tuple[date, date]:
    today = local_today()
    return today - timedelta(days=1), today + timedelta(days=1)


def experience(api: Api, who: Any, key: str, **params: Any) -> dict[str, Any]:
    result = rep(api, who, key, *window(), **params)
    assert result.status_code == 200, result.text
    body: dict[str, Any] = result.json()
    return body


def test_complaints_flow_into_analytics_that_match_the_ledger(
    fapi: Api, admin: Connection, world: World, p4: P4, fb: Fb, zoned: None
) -> None:
    owner, manager, customer = world.owner_a, world.manager_a1, world.customer_a
    a1 = str(world.branch_a1)
    resolved = submit_complaint(fapi, customer, world, fb, subject="Resolved one")["id"]
    working = submit_complaint(fapi, customer, world, fb, subject="In progress one")["id"]
    fresh = submit_complaint(fapi, customer, world, fb, subject="Untouched one")["id"]

    # investigation: review, assign to a staff member at the branch, work, resolve with notes
    assert status_of(fapi, manager, resolved, "UNDER_REVIEW").status_code == 200
    assigned = fapi.post(
        manager,
        f"/complaints/{resolved}/assign",
        {"staff_id": str(p4.self_staff), "note": "please check"},
    )
    assert assigned.status_code == 200, assigned.text
    assert status_of(fapi, manager, resolved, "IN_PROGRESS").status_code == 200
    done = status_of(fapi, manager, resolved, "RESOLVED", resolution_notes="Redone free of charge.")
    assert done.status_code == 200, done.text
    assert status_of(fapi, manager, working, "UNDER_REVIEW").status_code == 200
    second = fapi.post(manager, f"/complaints/{working}/assign", {"staff_id": str(p4.self_staff)})
    assert second.status_code == 200, second.text
    assert status_of(fapi, manager, working, "IN_PROGRESS").status_code == 200

    # persisted state
    rows = {
        str(r[0]): (r[1], r[2])
        for r in admin.execute(
            text(
                "SELECT id, status, assigned_staff_id FROM salonos.complaints WHERE organization_id = :o"
            ),
            {"o": world.org_a},
        )
    }
    assert rows[resolved][0] == "RESOLVED" and rows[working][0] == "IN_PROGRESS"
    assert rows[fresh] == ("SUBMITTED", None) and str(rows[working][1]) == str(p4.self_staff)
    trail = [
        r[0]
        for r in admin.execute(
            text(
                "SELECT to_status FROM salonos.complaint_status_history WHERE complaint_id = :c ORDER BY created_at"
            ),
            {"c": resolved},
        )
    ]
    assert trail[-4:] == ["UNDER_REVIEW", "ASSIGNED", "IN_PROGRESS", "RESOLVED"]

    # the customer's own history lists all three
    mine = fapi.get(customer, "/portal/complaints").json()
    items = mine["items"] if isinstance(mine, dict) else mine
    assert {i["id"] for i in items} >= {resolved, working, fresh}

    # analytics equal the ledger
    ledger = db_counts(admin, world.org_a)
    assert ledger == {"RESOLVED": 1, "IN_PROGRESS": 1, "SUBMITTED": 1}
    summary = fapi.get(owner, "/complaints/summary").json()
    assert summary["by_status"].get("RESOLVED", 0) == 1
    assert summary["by_status"].get("IN_PROGRESS", 0) == 1
    assert summary["by_status"].get("SUBMITTED", 0) == 1
    assert summary["open_total"] == 2 and summary["unassigned"] == 1

    result = experience(fapi, owner, "experience-complaints", branch_id=a1)
    cats = {r["category"]: r["count"] for r in table_rows(result, "by_category")}
    assert cats == {"Service quality": "3"}
    assert (
        metrics(experience(fapi, owner, "experience-summary", branch_id=a1))["complaint_volume"]
        == "3"
    )
    monthly = table_rows(experience(fapi, owner, "experience-trends", branch_id=a1), "monthly")
    assert sum(int(r["complaints"]) for r in monthly) == 3

    # a duplicate or invalid event is refused and changes neither the ledger nor any analytic
    for target, to in ((resolved, "RESOLVED"), (working, "SUBMITTED")):
        bad = status_of(fapi, manager, target, to, resolution_notes="again")
        assert bad.status_code in (409, 422), bad.text
    assert db_counts(admin, world.org_a) == ledger
    assert fapi.get(owner, "/complaints/summary").json()["by_status"] == summary["by_status"]
    assert (
        metrics(experience(fapi, owner, "experience-summary", branch_id=a1))["complaint_volume"]
        == "3"
    )

    # reopening moves a complaint between statuses; it never adds one
    reopened = fapi.post(customer, f"/portal/complaints/{resolved}/reopen", {"reason": "Still bad"})
    assert reopened.status_code == 200 and reopened.json()["status"] == "REOPENED"
    after = db_counts(admin, world.org_a)
    assert after.get("REOPENED") == 1 and after.get("RESOLVED", 0) == 0
    assert sum(after.values()) == 3
    assert fapi.get(owner, "/complaints/summary").json()["by_status"].get("REOPENED") == 1
    rate = metrics(experience(fapi, owner, "experience-summary", branch_id=a1))[
        "complaint_reopen_rate"
    ]
    assert float(rate) == pytest.approx(100 / 3, abs=0.1)


def test_a_failed_transition_changes_nothing(
    fapi: Api, admin: Connection, world: World, fb: Fb, zoned: None
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    before = db_counts(admin, world.org_a)
    sql = "SELECT count(*) FROM salonos.complaint_status_history WHERE complaint_id = :c"
    history = admin.execute(text(sql), {"c": cid}).scalar_one()
    # resolving without notes, asking for information without the question, and an unknown status are refused whole
    assert status_of(fapi, world.manager_a1, cid, "RESOLVED").status_code == 422
    assert status_of(fapi, world.manager_a1, cid, "WAITING_FOR_CUSTOMER").status_code == 422
    assert status_of(fapi, world.manager_a1, cid, "NOT_A_STATUS").status_code == 422
    assert db_counts(admin, world.org_a) == before
    assert admin.execute(text(sql), {"c": cid}).scalar_one() == history
    assert fapi.get(world.owner_a, "/complaints/summary").json()["open_total"] == 1


def test_branch_and_organization_scope_of_complaints_and_analytics(
    fapi: Api, world: World, fb: Fb, zoned: None
) -> None:
    cid = submit_complaint(fapi, world.customer_a, world, fb)["id"]
    other_branch = fb.manager_a2
    # a manager at another branch sees nothing; a write is a 404, not a 403 (no existence oracle)
    assert fapi.get(other_branch, "/complaints/summary").json()["open_total"] == 0
    assert fapi.get(other_branch, f"/complaints/{cid}").status_code == 404
    assert status_of(fapi, other_branch, cid, "UNDER_REVIEW").status_code == 404
    # another organization sees nothing, and a real id looks exactly like an unknown one
    other = Api(fapi.client, fapi.keys, world.org_b)
    assert other.get(world.owner_b, "/complaints/summary").json()["open_total"] == 0
    unknown = other.get(world.owner_b, "/complaints/00000000-0000-0000-0000-000000000000")
    foreign = other.get(world.owner_b, f"/complaints/{cid}")
    assert foreign.status_code == unknown.status_code in (403, 404)
    # the customer, the front desk and a stranger cannot read management analytics
    for who in (world.customer_a, world.no_access):
        assert fapi.get(who, "/complaints/summary").status_code in (403, 404)
        assert rep(fapi, who, "experience-complaints", *window()).status_code in (403, 404)

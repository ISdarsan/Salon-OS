"""Stage 10.5: staff performance, customer experience and the personal report. Synthetic data; hand-calculated.

Staff attribution comes ONLY from invoice_lines.staff_id (see tests/reports_helpers.py for the ledger):
  stylist1 1339.29 ex-GST (1 service) - self_staff 1160.71 (1 service) - unassigned 89.29 - stylist_a2 (A2) 1271.19
"""

import uuid
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Connection, text

from app.db.session import Database
from tests.api_helpers import Api
from tests.feedback_helpers import one
from tests.helpers import World
from tests.phase4_helpers import P4
from tests.reports_helpers import Rp, local_today, metrics, rep, table_rows
from tests.test_reports_appointments import appt


def run_as(database: Database, who: Any, sql: str, **params: Any) -> Any:
    """Run one statement as the restricted application role and return its rows (fetched inside the transaction)."""
    with database.transaction(who.auth_user_id) as session:
        return _Rows(session.execute(text(sql), params).fetchall())


class _Rows(list):  # type: ignore[type-arg]
    def fetchall(self) -> list[Any]:
        return list(self)


W1 = (date(2026, 2, 2), date(2026, 2, 6))  # attendance, leave, schedule week
W2 = (date(2026, 2, 9), date(2026, 2, 20))  # reviews and complaints


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


def _review(
    admin: Connection,
    world: World,
    p4: P4,
    staff: uuid.UUID,
    rating: int,
    status: str,
    day: str,
    withdrawn: bool = False,
) -> None:
    a = appt(admin, world, p4.customer_login, staff, "COMPLETED", f"{day} 10:00:00+00")
    admin.execute(text("ALTER TABLE salonos.reviews DISABLE TRIGGER USER"))
    admin.execute(
        text(
            "INSERT INTO salonos.reviews (organization_id, branch_id, customer_id, appointment_id, staff_id, rating, feedback, "
            "original_rating, original_feedback, status, withdrawn_at, created_by, created_at) "
            "VALUES (:o, :b, :c, :a, :s, :r, 'SECRET REVIEW TEXT', :r, 'SECRET REVIEW TEXT', :st, :w, :p, CAST(:t AS timestamptz))"
        ),
        {
            "o": world.org_a,
            "b": world.branch_a1,
            "c": p4.customer_login,
            "a": a,
            "s": staff,
            "r": rating,
            "st": status,
            "w": "2026-02-18 08:00:00+00" if withdrawn else None,
            "p": world.customer_a.profile_id,
            "t": f"{day} 12:00:00+00",
        },
    )
    admin.execute(text("ALTER TABLE salonos.reviews ENABLE TRIGGER USER"))


def _complaint(
    admin: Connection,
    world: World,
    p4: P4,
    *,
    staff: uuid.UUID | None = None,
    appointment: uuid.UUID | None = None,
    category: str = "Service quality",
    status: str = "SUBMITTED",
    day: str = "2026-02-10",
    resolved: str | None = None,
    reopen: int = 0,
) -> None:
    cat = one(
        admin,
        "SELECT id FROM salonos.complaint_categories WHERE organization_id = :o AND name = :n",
        o=world.org_a,
        n=category,
    )
    admin.execute(text("ALTER TABLE salonos.complaints DISABLE TRIGGER USER"))
    admin.execute(
        text(
            "INSERT INTO salonos.complaints (organization_id, branch_id, customer_id, category_id, subject, description, status, "
            "resolution_notes, resolved_at, assigned_staff_id, appointment_id, reopen_count, created_by, submitted_at) "
            "VALUES (:o, :b, :c, :cat, 'SECRET SUBJECT', 'SECRET DESCRIPTION', :st, :n, CAST(:ra AS timestamptz), :s, :a, :ro, :p, "
            "CAST(:t AS timestamptz))"
        ),
        {
            "o": world.org_a,
            "b": world.branch_a1,
            "c": p4.customer_login,
            "cat": cat,
            "st": status,
            "n": "Done" if resolved else None,
            "ra": resolved,
            "s": staff,
            "a": appointment,
            "ro": reopen,
            "p": world.customer_a.profile_id,
            "t": f"{day} 06:00:00+00",
        },
    )
    admin.execute(text("ALTER TABLE salonos.complaints ENABLE TRIGGER USER"))


@pytest.fixture
def sx(admin: Connection, world: World, p4: P4, rp: Rp) -> dict[str, Any]:
    me, other = p4.self_staff, p4.stylist1
    # attendance and leave of self_staff in the week of Feb 2-6 (Mon-Fri schedule, Wed Feb 4 is a day off)
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedules (organization_id, staff_id, branch_id, weekday, start_time, end_time, effective_from) "
            "SELECT :o, :s, :b, d, '09:00', '17:00', '2026-01-01' FROM generate_series(1, 5) d"
        ),
        {"o": world.org_a, "s": me, "b": world.branch_a1},
    )
    admin.execute(
        text(
            "INSERT INTO salonos.staff_schedule_overrides (organization_id, staff_id, branch_id, on_date, kind, reason) "
            "VALUES (:o, :s, :b, '2026-02-04', 'day_off', 'synthetic day off')"
        ),
        {"o": world.org_a, "s": me, "b": world.branch_a1},
    )
    for day, status in (
        ("2026-02-02", "PRESENT"),
        ("2026-02-03", "PRESENT"),
        ("2026-02-05", "LATE"),
        ("2026-02-06", "ABSENT"),
    ):
        punched = status != "ABSENT"
        admin.execute(
            text(
                "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at, "
                "punched_out_at, status, source) VALUES (:o, :s, :b, :d, CAST(:i AS timestamptz), CAST(:u AS timestamptz), :st, 'manual')"
            ),
            {
                "o": world.org_a,
                "s": me,
                "b": world.branch_a1,
                "d": day,
                "st": status,
                "i": f"{day} 03:30:00+00" if punched else None,
                "u": f"{day} 11:30:00+00" if punched else None,
            },
        )
    admin.execute(
        text(
            "INSERT INTO salonos.attendance_records (organization_id, staff_id, branch_id, attendance_date, punched_in_at, punched_out_at, "
            "status, source) VALUES (:o, :s, :b, '2026-02-02', '2026-02-02 03:30:00+00', '2026-02-02 07:30:00+00', 'PRESENT', 'manual')"
        ),
        {"o": world.org_a, "s": other, "b": world.branch_a1},
    )
    leave_type = one(
        admin,
        "INSERT INTO salonos.leave_types (organization_id, name, is_paid) VALUES (:o, 'Rp Leave', true) RETURNING id",
        o=world.org_a,
    )
    admin.execute(
        text(
            "INSERT INTO salonos.leave_requests (organization_id, staff_id, leave_type_id, start_date, end_date, status, requested_by, "
            "decided_by, decided_at) VALUES (:o, :s, :t, '2026-02-03', '2026-02-04', 'APPROVED', :r, :d, now())"
        ),
        {
            "o": world.org_a,
            "s": me,
            "t": leave_type,
            "r": world.staff_a1.profile_id,
            "d": world.owner_a.profile_id,
        },
    )
    appt(admin, world, p4.customer_login, me, "COMPLETED", "2026-02-02 10:00:00+00")
    appt(admin, world, p4.customer_login, me, "COMPLETED", "2026-02-03 10:00:00+00")
    # reviews (Feb 10-17): self_staff has 8 rows; the management population is the 6 that are neither withdrawn nor rejected
    for i, (rating, status, wd) in enumerate(
        [
            (5, "PUBLISHED", False),
            (5, "PUBLISHED", False),
            (4, "PUBLISHED", False),
            (4, "HIDDEN", False),
            (3, "PUBLISHED", False),
            (1, "PENDING", False),
            (1, "PUBLISHED", True),
            (1, "REJECTED", False),
        ]
    ):
        _review(admin, world, p4, me, rating, status, f"2026-02-{10 + i}", wd)
    for i, rating in enumerate((5, 4, 3)):  # stylist1: three reviews only (fewer than five)
        _review(admin, world, p4, other, rating, "PUBLISHED", f"2026-02-{10 + i}")
    # complaints: two assigned to self_staff, one tied to their appointment, one to nobody
    _complaint(admin, world, p4, staff=me)
    _complaint(
        admin,
        world,
        p4,
        staff=me,
        category="Staff behaviour",
        status="RESOLVED",
        resolved="2026-02-11 06:00:00+00",
        reopen=1,
    )
    own_appt = appt(admin, world, p4.customer_login, me, "COMPLETED", "2026-02-12 10:00:00+00")
    _complaint(
        admin, world, p4, appointment=own_appt, category="Appointment delays", day="2026-02-12"
    )
    _complaint(admin, world, p4, category="Billing issues", day="2026-02-13")
    admin.commit()
    return {}


def _staff_rows(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["staff"]: r for r in table_rows(result, "staff")}


# ---------------------------------------------------------------------------------------------- management view
def test_revenue_is_attributed_only_through_invoice_line_staff_and_unassigned_stays_separate(
    api: Api, world: World, rp: Rp
) -> None:
    result = rep(api, world.owner_a, "staff-performance").json()
    rows = _staff_rows(result)
    assert (rows["Test Stylist One"]["revenue"], rows["Test Stylist One"]["services"]) == (
        "1339.29",
        "1",
    )
    assert (rows["Staff Login A1"]["revenue"], rows["Staff Login A1"]["avg_service_value"]) == (
        "1160.71",
        "1160.71",
    )
    assert rows["Test Stylist A2"]["revenue"] == "1271.19"
    unassigned = rows["Unassigned (no staff on the invoice line)"]
    assert unassigned["revenue"] == "89.29"  # I3 has no staff and is NOT spread over anyone
    assert metrics(result)["staff_unassigned_revenue"] == "89.29"
    assert any(c["code"] == "unassigned_revenue" for c in result["completeness"])


def test_there_is_no_ranking_or_score_and_the_list_is_alphabetical(
    api: Api, world: World, rp: Rp
) -> None:
    result = rep(api, world.owner_a, "staff-performance").json()
    names = [r["staff"] for r in table_rows(result, "staff")]
    people = [n for n in names if not n.startswith("Unassigned")]
    assert people == sorted(people, key=str.lower)
    columns = {c["key"] for t in result["tables"] for c in t["columns"]}
    assert not columns & {"rank", "score", "position", "rating_score", "leaderboard"}
    assert any(c["code"] == "no_ranking" for c in result["completeness"])


def test_attendance_rate_exists_only_where_a_schedule_exists(
    api: Api, world: World, p4: P4, sx: Any
) -> None:
    result = rep(
        api, world.owner_a, "staff-performance", *W1, branch_id=str(world.branch_a1)
    ).json()
    rows = _staff_rows(result)
    me, other = rows["Staff Login A1"], rows["Test Stylist One"]
    # Mon-Fri schedule minus the Wednesday day off = 4 scheduled days; present, present, late = 3 -> 75.0%
    assert (
        me["days_present"],
        me["days_late"],
        me["absent"],
        me["hours"],
        me["attendance_rate"],
    ) == ("3", "1", "1", "24.0", "75.0")
    assert me["leave_days"] == "2" and me["appointments"] == "2"
    # a staff member without a schedule shows counts only, never an invented rate
    assert (other["days_present"], other["attendance_rate"]) == ("1", None)


def test_ratings_use_the_management_population_and_are_suppressed_below_five_reviews(
    api: Api, world: World, sx: Any
) -> None:
    result = rep(
        api, world.owner_a, "staff-performance", *W2, branch_id=str(world.branch_a1)
    ).json()
    rows = _staff_rows(result)
    me, other = rows["Staff Login A1"], rows["Test Stylist One"]
    # non-withdrawn, non-rejected: 5,5,4,4,3,1 = 22 / 6 = 3.67 (the hidden and the pending one count; withdrawn/rejected do not)
    assert (me["reviews"], me["avg_rating"]) == ("6", "3.67")
    assert (me["r1"], me["r2"], me["r3"], me["r4"], me["r5"]) == ("1", "0", "1", "2", "2")
    # three reviews: the count and distribution are shown, the average is not
    assert (other["reviews"], other["avg_rating"], other["r5"], other["r4"], other["r3"]) == (
        "3",
        None,
        "1",
        "1",
        "1",
    )
    assert any(c["code"] == "rating_suppressed" for c in result["completeness"])
    assert any(c["code"] == "review_population" for c in result["completeness"])


def test_complaints_involving_staff_count_each_complaint_once_and_are_management_only(
    api: Api, world: World, sx: Any
) -> None:
    result = rep(
        api, world.owner_a, "staff-performance", *W2, branch_id=str(world.branch_a1)
    ).json()
    assert (
        _staff_rows(result)["Staff Login A1"]["complaints"] == "3"
    )  # two assigned + one through their appointment
    assert any(c["code"] == "complaint_meaning" for c in result["completeness"])
    assert rep(api, world.staff_a1, "staff-performance", *W2).status_code == 403


def test_no_salary_customer_or_text_appears_in_staff_reports(
    api: Api, world: World, sx: Any, rp: Rp
) -> None:
    for key in ("staff-performance", "staff-trends"):
        body = rep(api, world.owner_a, key, date(2026, 1, 1), local_today()).text
        for forbidden in (
            "SECRET",
            "Customer Login",
            "salary",
            "net_payable",
            "gross_earnings",
            "payroll",
        ):
            assert forbidden.lower() not in body.lower(), (key, forbidden)


def test_staff_trends_show_services_per_attended_day_as_context(
    api: Api, world: World, sx: Any, rp: Rp
) -> None:
    result = rep(
        api,
        world.owner_a,
        "staff-trends",
        date(2026, 2, 1),
        local_today(),
        branch_id=str(world.branch_a1),
    ).json()
    rows = table_rows(result, "monthly")
    feb = next(r for r in rows if r["month"] == "2026-02" and r["staff"] == "Staff Login A1")
    assert (feb["services"], feb["attended_days"], feb["services_per_day"]) == ("0", "3", "0.00")
    assert any(c["code"] == "not_a_score" for c in result["completeness"])


def test_staff_performance_is_branch_scoped_and_denied_to_other_roles(
    api: Api, world: World, rp: Rp, p4: P4
) -> None:
    mine = rep(api, world.manager_a1, "staff-performance")
    assert mine.status_code == 200 and [b["name"] for b in mine.json()["branches"]] == [
        "Test Branch A1"
    ]
    names = {r["staff"] for r in table_rows(mine.json(), "staff")}
    assert "Test Stylist A2" not in names
    assert (
        rep(api, world.manager_a1, "staff-performance", branch_id=str(world.branch_a2)).status_code
        == 403
    )
    for who in (world.accountant_a_all, p4.reception, world.customer_a, world.no_access):
        assert rep(api, who, "staff-performance").status_code == 403


# ---------------------------------------------------------------------------------------------- customer experience
def test_experience_summary_ratings_distribution_and_complaints(
    api: Api, world: World, sx: Any
) -> None:
    result = rep(
        api, world.owner_a, "experience-summary", *W2, branch_id=str(world.branch_a1)
    ).json()
    m = metrics(result)
    # 6 (self) + 3 (stylist1) = 9 reviews: 5,5,4,4,3,1 and 5,4,3 -> 34 / 9 = 3.78
    assert m["avg_rating"] == "3.78" and m["complaint_volume"] == "4"
    dist = {r["rating"]: r["reviews"] for r in table_rows(result, "distribution")}
    assert dist == {"1": "1", "2": "0", "3": "2", "4": "3", "5": "3"}
    assert m["complaint_reopen_rate"] == "25.0"  # 1 of 4
    # completed visits in the window: 8 (self) + 3 (stylist1) review visits + 1 complaint visit = 12; 9 reviews = 75.0%
    assert table_rows(result, "by_branch")[0]["review_rate"] == "75.0"


def test_complaint_report_volume_resolution_time_and_reopens(
    api: Api, world: World, sx: Any
) -> None:
    result = rep(
        api, world.owner_a, "experience-complaints", *W2, branch_id=str(world.branch_a1)
    ).json()
    cats = {r["category"]: r["count"] for r in table_rows(result, "by_category")}
    assert cats == {
        "Service quality": "1",
        "Staff behaviour": "1",
        "Appointment delays": "1",
        "Billing issues": "1",
    }
    resolution = next(m for m in result["metrics"] if m["key"] == "complaint_resolution")
    assert resolution["value"] == "24.0"  # submitted 06:00 on Feb 10, resolved 06:00 on Feb 11
    assert any(c["code"] == "no_text" for c in result["completeness"])


def test_experience_trends_by_month(api: Api, world: World, sx: Any) -> None:
    result = rep(
        api,
        world.owner_a,
        "experience-trends",
        date(2026, 2, 1),
        date(2026, 2, 28),
        branch_id=str(world.branch_a1),
    ).json()
    row = table_rows(result, "monthly")[0]
    assert (row["month"], row["reviews"], row["complaints"]) == ("2026-02", "9", "4")


def test_no_review_or_complaint_text_ever_appears(api: Api, world: World, sx: Any) -> None:
    for key in (
        "experience-summary",
        "experience-complaints",
        "experience-trends",
        "staff-performance",
    ):
        body = rep(api, world.owner_a, key, *W2).text
        assert "SECRET" not in body and "Customer Login" not in body, key


def test_experience_needs_review_and_complaint_access(
    api: Api, world: World, p4: P4, sx: Any
) -> None:
    assert rep(api, world.manager_a1, "experience-summary", *W2).status_code == 200
    # Stage 3 rule (2.1): the organization-wide Accountant views complaints and reviews
    assert rep(api, world.accountant_a_all, "experience-summary", *W2).status_code == 200
    for who in (world.staff_a1, p4.reception, world.customer_a):
        assert rep(api, who, "experience-summary", *W2).status_code == 403, who


# ---------------------------------------------------------------------------------------------- personal report
def test_my_performance_is_the_callers_own_activity_only(
    api: Api, world: World, p4: P4, sx: Any
) -> None:
    mine = api.get(
        world.staff_a1,
        "/reports/me/performance",
        **{"from": W1[0].isoformat(), "to": W1[1].isoformat()},
    )
    assert mine.status_code == 200, mine.text
    m = metrics(mine.json())
    assert (m["my_appointments"], m["my_attendance"], m["my_leave"]) == ("2", "3", "2")
    status = {r["status"]: r["count"] for r in table_rows(mine.json(), "my_attendance")}
    assert status == {"ABSENT": "1", "LATE": "1", "PRESENT": "2"}
    reviews = api.get(
        world.staff_a1,
        "/reports/me/performance",
        **{"from": W2[0].isoformat(), "to": W2[1].isoformat()},
    ).json()
    assert metrics(reviews)["my_reviews"] == "4"  # published, non-withdrawn only: 5, 5, 4, 3
    note = next(x["note"] for x in reviews["metrics"] if x["key"] == "my_reviews")
    assert "from 5 reviews" in note  # no average under five reviews
    body = mine.text + str(reviews)
    for forbidden in (
        "Test Stylist One",
        "Customer Login",
        "SECRET",
        "1160.71",
        "1339.29",
        "salary",
        "net_payable",
    ):
        assert forbidden.lower() not in body.lower(), forbidden


def test_my_service_counts_come_from_the_own_data_function_and_carry_no_amounts(
    api: Api, world: World, p4: P4, rp: Rp
) -> None:
    today = local_today().isoformat()
    result = api.get(
        world.staff_a1, "/reports/me/performance", **{"from": today, "to": today}
    ).json()
    assert metrics(result)["my_services"] == "1"  # only I2's line is theirs
    assert table_rows(result, "my_services") == [{"service": "Test Colour", "count": "1"}]
    assert "1160.71" not in str(result) and "1300.00" not in str(result)
    other = api.get(
        p4.other_staff, "/reports/me/performance", **{"from": today, "to": today}
    ).json()
    assert metrics(other)["my_services"] == "0"  # another staff member sees nothing of it


def test_the_personal_report_is_not_a_way_to_read_other_people(
    api: Api, world: World, p4: P4, rp: Rp
) -> None:
    today = local_today().isoformat()
    # a manager without a staff record has no personal report; a customer and the accountant have no right to it
    assert (
        api.get(
            world.manager_a1, "/reports/me/performance", **{"from": today, "to": today}
        ).status_code
        == 404
    )
    for who in (world.customer_a, world.accountant_a_all, p4.reception, world.no_access):
        assert (
            api.get(who, "/reports/me/performance", **{"from": today, "to": today}).status_code
            == 403
        )
    # no staff id can be supplied: the route has no such parameter and unknown ones change nothing
    other = api.get(
        world.staff_a1,
        "/reports/me/performance",
        **{"from": today, "to": today, "staff_id": str(p4.stylist1)},
    ).json()
    assert metrics(other)["my_services"] == "1"


# ---------------------------------------------------------------------------------------------- the SECURITY DEFINER helper
def test_own_service_counts_is_restricted_to_the_callers_own_rows(
    database: Database, world: World, p4: P4, rp: Rp
) -> None:
    today = local_today()
    sql = "SELECT branch_id, service_id, month, line_count FROM salonos_private.own_service_counts(:o, :d1, :d2)"
    own = run_as(database, world.staff_a1, sql, o=world.org_a, d1=today, d2=today).fetchall()
    assert len(own) == 1 and own[0][3] == 1 and own[0][0] == world.branch_a1
    for who in (
        p4.other_staff,
        world.manager_a1,
        world.owner_a,
        world.customer_a,
        world.accountant_a_all,
        world.owner_b,
    ):
        assert run_as(database, who, sql, o=world.org_a, d1=today, d2=today).fetchall() == [], who
    # another organization's id returns nothing even for the right person
    assert run_as(database, world.staff_a1, sql, o=world.org_b, d1=today, d2=today).fetchall() == []
    with pytest.raises(Exception, match="invalid period"):
        run_as(database, world.staff_a1, sql, o=world.org_a, d1=date(2020, 1, 1), d2=today)


def test_own_service_counts_has_a_fixed_search_path_and_only_the_application_role_may_run_it(
    admin: Connection,
) -> None:
    row = admin.execute(
        text(
            "SELECT p.prosecdef, p.proconfig, pg_get_function_result(p.oid), has_function_privilege('public', p.oid, 'EXECUTE'), "
            "has_function_privilege('salonos_app', p.oid, 'EXECUTE') FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'salonos_private' AND p.proname = 'own_service_counts'"
        )
    ).one()
    assert row[0] is True and any("search_path" in c for c in row[1])
    assert (
        row[2] == "TABLE(branch_id uuid, service_id uuid, month date, line_count bigint)"
    )  # counts only: no amounts or ids
    assert row[3] is False and row[4] is True

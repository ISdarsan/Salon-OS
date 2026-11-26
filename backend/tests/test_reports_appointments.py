"""Stage 10.3: appointment and customer reports. All data is synthetic and dated in the past (Feb-Mar 2026)."""

import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Connection, text

from tests.api_helpers import Api
from tests.feedback_helpers import one
from tests.helpers import World, legacy_overlaps
from tests.phase4_helpers import P4, TZ_NAME
from tests.reports_helpers import Rp, local_today, metrics, rep, table_rows

FEB = (date(2026, 2, 1), date(2026, 2, 28))


def appt(
    admin: Connection,
    world: World,
    customer: uuid.UUID,
    staff: uuid.UUID | None,
    status: str,
    start_utc: str,
    *,
    source: str = "internal",
    branch: uuid.UUID | None = None,
) -> uuid.UUID:
    with legacy_overlaps(admin):  # report fixtures include old, overlapping rows on purpose
        return one(
            admin,
            "INSERT INTO salonos.appointments (organization_id, branch_id, customer_id, staff_id, status, source, "
            "starts_at, ends_at, confirmed_at) VALUES (:o, :b, :c, :s, :st, :src, :t, CAST(:t AS timestamptz) + interval '1 hour', now()) "
            "RETURNING id",
            o=world.org_a,
            b=branch or world.branch_a1,
            c=customer,
            s=staff,
            st=status,
            src=source,
            t=start_utc,
        )


def history(
    admin: Connection,
    world: World,
    appointment: uuid.UUID,
    event: str,
    to_status: str | None,
    changed_by: uuid.UUID | None,
    created_at: str,
    branch: uuid.UUID | None = None,
) -> None:
    admin.execute(
        text(
            "INSERT INTO salonos.appointment_status_history (organization_id, branch_id, appointment_id, event_type, "
            "to_status, changed_by, created_at) VALUES (:o, :b, :a, :e, :s, :u, :t)"
        ),
        {
            "o": world.org_a,
            "b": branch or world.branch_a1,
            "a": appointment,
            "e": event,
            "s": to_status,
            "u": changed_by,
            "t": created_at,
        },
    )


@pytest.fixture
def api(api6: Api) -> Api:
    return api6


@pytest.fixture
def ap(admin: Connection, world: World, p4: P4, rp: Rp) -> dict[str, uuid.UUID]:
    c1, c2, c3 = p4.customer_login, p4.other_customer_record, p4.customer
    s = p4.stylist1
    out: dict[str, uuid.UUID] = {}
    out["c1_jan"] = appt(admin, world, c1, s, "COMPLETED", "2026-01-10 10:00:00+00")
    out["c1_feb"] = appt(
        admin, world, c1, s, "COMPLETED", "2026-02-02 10:00:00+00"
    )  # Monday 15:30 IST
    out["c2_feb"] = appt(
        admin, world, c2, s, "COMPLETED", "2026-02-02 10:00:00+00", source="customer"
    )
    out["c1_cancel"] = appt(admin, world, c1, s, "CANCELLED", "2026-02-03 10:00:00+00")
    out["c2_noshow"] = appt(
        admin, world, c2, s, "NO_SHOW", "2026-02-03 10:00:00+00", source="walk_in"
    )
    out["c2_cancel_salon"] = appt(admin, world, c2, s, "CANCELLED", "2026-02-04 10:00:00+00")
    out["cancel_unknown"] = appt(admin, world, c3, s, "CANCELLED", "2026-02-04 10:00:00+00")
    out["pending_past"] = appt(admin, world, c3, s, "PENDING", "2026-02-05 10:00:00+00")
    out["confirmed_past"] = appt(admin, world, c3, s, "CONFIRMED", "2026-02-05 10:00:00+00")
    out["c2_mar"] = appt(admin, world, c2, s, "COMPLETED", "2026-03-01 10:00:00+00")
    out["c3_feb"] = appt(admin, world, c3, s, "COMPLETED", "2026-02-20 10:00:00+00")
    history(
        admin,
        world,
        out["c1_cancel"],
        "status_changed",
        "CANCELLED",
        world.customer_a.profile_id,
        "2026-02-03 08:00:00+00",
    )
    history(
        admin,
        world,
        out["c2_cancel_salon"],
        "status_changed",
        "CANCELLED",
        p4.reception.profile_id,
        "2026-02-04 08:00:00+00",
    )
    history(
        admin,
        world,
        out["c1_feb"],
        "rescheduled",
        None,
        p4.reception.profile_id,
        "2026-02-06 08:00:00+00",
    )
    history(
        admin,
        world,
        out["c1_feb"],
        "rescheduled",
        None,
        p4.reception.profile_id,
        "2026-02-07 08:00:00+00",
    )
    admin.commit()
    return out


def test_appointment_outcomes_rates_and_data_quality_exceptions(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    result = rep(
        api, world.owner_a, "appointments-summary", *FEB, branch_id=str(world.branch_a1)
    ).json()
    m = metrics(result)
    assert (
        m["appointments_total"],
        m["appointments_completed"],
        m["appointments_cancelled"],
        m["appointments_no_show"],
    ) == ("9", "3", "3", "1")
    # 3 + 3 + 1 = 7 appointments have an outcome; the PENDING and CONFIRMED past ones are exceptions, not outcomes
    assert (
        m["completion_rate"] == "42.9"
        and m["cancellation_rate"] == "42.9"
        and m["no_show_rate"] == "14.3"
    )
    assert m["appointments_open_past"] == "2"
    assert any(c["code"] == "open_past" for c in result["completeness"])
    # two reschedule events on ONE appointment: counted once as an appointment
    assert m["appointments_rescheduled"] == "1"
    sources = {r["source"]: r["total"] for r in table_rows(result, "sources")}
    assert sources == {"Internal": "7", "Customer": "1", "Walk-in": "1"}


def test_cancellation_actor_is_shown_only_where_the_history_proves_it(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    result = rep(
        api, world.owner_a, "appointments-summary", *FEB, branch_id=str(world.branch_a1)
    ).json()
    rows = {r["actor"]: r["count"] for r in table_rows(result, "cancel_attribution")}
    assert rows == {"Cancelled by the customer": "1", "Cancelled by the salon": "1", "Unknown": "1"}


def test_the_exceptions_report_lists_past_unresolved_appointments_by_branch(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    result = rep(api, world.owner_a, "appointments-exceptions", *FEB).json()
    rows = table_rows(result, "open_past")
    assert {(r["status"], r["count"], r["oldest"]) for r in rows} == {
        ("CONFIRMED", "1", "2026-02-05"),
        ("PENDING", "1", "2026-02-05"),
    }


def test_peak_times_use_the_branch_local_weekday_and_hour_with_monday_first(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    result = rep(
        api, world.owner_a, "appointments-peak-times", *FEB, branch_id=str(world.branch_a1)
    ).json()
    weekdays = {r["weekday"]: r["count"] for r in table_rows(result, "by_weekday")}
    assert list(weekdays)[0] == "Monday" and list(weekdays)[-1] == "Sunday"
    # not cancelled: Mon 2 (Feb 2), Tue 1 (no-show), Thu 2 (pending, confirmed), Fri/other 0, Feb 20 (Fri) 1
    assert (weekdays["Monday"], weekdays["Tuesday"], weekdays["Thursday"], weekdays["Friday"]) == (
        "2",
        "1",
        "2",
        "1",
    )
    hours = {r["hour"]: r["count"] for r in table_rows(result, "by_hour")}
    assert (
        hours["15:00"] == "6" and sum(int(v) for v in hours.values()) == 6
    )  # 10:00 UTC is 15:30 in Kolkata


def test_the_local_date_boundary_decides_the_period(
    api: Api, world: World, p4: P4, admin: Connection, rp: Rp
) -> None:
    # 2026-03-31 20:00 UTC is 2026-04-01 01:30 in Kolkata
    appt(admin, world, p4.customer_login, p4.stylist1, "COMPLETED", "2026-03-31 20:00:00+00")
    admin.commit()
    march = rep(
        api,
        world.owner_a,
        "appointments-summary",
        date(2026, 3, 1),
        date(2026, 3, 31),
        branch_id=str(world.branch_a1),
    )
    april = rep(
        api,
        world.owner_a,
        "appointments-summary",
        date(2026, 4, 1),
        date(2026, 4, 30),
        branch_id=str(world.branch_a1),
    )
    assert (
        metrics(march.json())["appointments_total"] == "0"
        and metrics(april.json())["appointments_total"] == "1"
    )


def test_completed_not_invoiced_is_a_count_for_people_who_can_see_invoices(
    api: Api, world: World, ap: dict[str, uuid.UUID], p4: P4
) -> None:
    result = rep(
        api, world.owner_a, "appointments-summary", *FEB, branch_id=str(world.branch_a1)
    ).json()
    assert (
        metrics(result)["completed_not_invoiced"] == "3"
    )  # no invoice is linked to the three completed ones
    manager = rep(api, world.manager_a1, "appointments-summary", *FEB).json()
    assert metrics(manager)["completed_not_invoiced"] == "3"


def test_manager_scope_and_forbidden_branches(
    api: Api, world: World, ap: dict[str, uuid.UUID], rp: Rp
) -> None:
    mine = rep(api, world.manager_a1, "appointments-summary", *FEB).json()
    assert [b["name"] for b in mine["branches"]] == ["Test Branch A1"]
    assert (
        rep(
            api, world.manager_a1, "appointments-summary", *FEB, branch_id=str(world.branch_a2)
        ).status_code
        == 403
    )
    assert (
        rep(api, rp.manager_a2, "appointments-summary", *FEB).json()["metrics"][0]["value"] == "0"
    )
    for who in (world.staff_a1, world.customer_a):
        assert rep(api, who, "appointments-summary", *FEB).status_code == 403


def test_new_and_returning_customers_use_the_first_completed_visit(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    feb = rep(api, world.owner_a, "customers-summary", *FEB, branch_id=str(world.branch_a1)).json()
    m = metrics(feb)
    # visits in February: c1 (Feb 2), c2 (Feb 2), c3 (Feb 20). c1's first visit was in January: returning.
    assert (m["new_customers"], m["returning_customers"]) == ("2", "1")
    assert m["visit_frequency"] == "1.00"
    dist = {r["visits"]: r["customers"] for r in table_rows(feb, "visit_distribution")}
    assert dist == {"1": "3", "2": "0", "3+": "0"}
    assert any(c["code"] == "identity" for c in feb["completeness"])


def test_retention_uses_a_90_day_window_and_marks_recent_periods_incomplete(
    api: Api, world: World, ap: dict[str, uuid.UUID], p4: P4, admin: Connection
) -> None:
    jan = rep(
        api,
        world.owner_a,
        "customers-retention",
        date(2026, 1, 1),
        date(2026, 1, 31),
        branch_id=str(world.branch_a1),
    ).json()
    assert metrics(jan)["retention_rate"] == "100.0"  # c1: first visit Jan 10, back Feb 2
    feb = rep(
        api, world.owner_a, "customers-retention", *FEB, branch_id=str(world.branch_a1)
    ).json()
    assert metrics(feb)["retention_rate"] == "50.0"  # c2 came back on Mar 1, c3 did not
    assert not any(c["code"] == "retention_incomplete" for c in feb["completeness"])
    # a customer whose first visit was yesterday cannot have returned within 90 days yet
    yesterday = datetime.now(ZoneInfo(TZ_NAME)).date() - timedelta(days=1)
    new_customer = one(
        admin,
        "INSERT INTO salonos.customers (organization_id, full_name) VALUES (:o, 'Recent Synthetic Customer') RETURNING id",
        o=world.org_a,
    )
    appt(
        admin, world, new_customer, p4.stylist1, "COMPLETED", f"{yesterday.isoformat()} 06:00:00+00"
    )
    admin.commit()
    recent = rep(
        api,
        world.owner_a,
        "customers-retention",
        yesterday,
        local_today(),
        branch_id=str(world.branch_a1),
    ).json()
    assert metrics(recent)["new_customers"] == "1" and metrics(recent)["retention_rate"] is None
    warning = next(c for c in recent["completeness"] if c["code"] == "retention_incomplete")
    assert "1 of 1" in warning["message"] and "right-censored" in warning["message"]


def test_spend_and_membership_figures_come_from_issued_invoices(
    api: Api, world: World, rp: Rp
) -> None:
    today = rep(api, world.owner_a, "customers-summary").json()
    m = metrics(today)
    # issued service/product lines today: I1 1339.29 + I2 1160.71 + I3 89.29 + I5 1271.19 = 3860.48 (cancelled I4 excluded)
    assert m["avg_spend_per_customer"] == "3860.48"  # one customer
    assert m["avg_bill"] == "965.12"  # 3860.48 / 4 bills
    membership = rep(api, world.owner_a, "customers-membership").json()
    rows = {r["group"]: r for r in table_rows(membership, "member_vs_non_member")}
    assert rows["Regular pricing"]["invoices"] == "4"
    assert (
        metrics(membership)["membership_cards"] == "0"
        and metrics(membership)["membership_fees"] == "0.00"
    )
    assert any(c["code"] == "membership_limits" for c in membership["completeness"])


def test_customer_reports_never_return_customer_names_or_phones(
    api: Api, world: World, ap: dict[str, uuid.UUID]
) -> None:
    for key in (
        "customers-summary",
        "customers-retention",
        "customers-membership",
        "appointments-summary",
    ):
        body: Any = rep(api, world.owner_a, key, *FEB).text
        for forbidden in (
            "Customer Login",
            "Test Walk In Customer",
            "Other Customer Login",
            "Synthetic",
        ):
            assert forbidden not in body, (key, forbidden)

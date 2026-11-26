"""Loads a branch's opening hours and closures for a booking check (master prompt 3.1).

Reads through the narrow `salonos_private` helper functions, so it works for a customer (who may not read the tables)
as well as for staff."""

import uuid
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.availability import BusinessHoursFacts


def load_hours(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, day: date
) -> BusinessHoursFacts | None:
    """None when the branch has no business hours at all (then nothing can be verified)."""
    rows = session.execute(
        text(
            "SELECT weekday, is_open, opens_at, closes_at "
            "FROM salonos_private.branch_hours_for_booking(:o, :b)"
        ),
        {"o": org, "b": branch_id},
    ).all()
    if not rows:
        return None
    closures = session.execute(
        text(
            "SELECT starts_on, ends_on, kind "
            "FROM salonos_private.branch_closures_for_booking(:o, :b, :f, :t)"
        ),
        {"o": org, "b": branch_id, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
    ).all()
    return BusinessHoursFacts(
        weekly={int(r[0]): ((r[2], r[3]) if r[1] else None) for r in rows},
        closures=[(c[0], c[1], str(c[2])) for c in closures],
    )

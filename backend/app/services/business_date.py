"""The business date: one rule for "which calendar day is it" in the service-mapping and service-usage code.

A salon day is the BRANCH's own local day (`branches.timezone`), the same basis billing, payroll and availability already
use. Two places must agree on it: the date a service mapping becomes effective by default (mapping creation) and the
date a visit or invoice belongs to when usage is resolved (consumption). They used the server's local date and UTC
respectively, so a mapping created between 00:00 and 05:30 in India (when the two dates differ) was "not yet effective"
for a visit completed the same Indian day.

Rules:
  * a branch with a usable time zone: its local date;
  * a branch without a (valid) time zone: the UTC date, as payroll already does (nothing is assumed about the branch);
  * an organization-wide mapping (no branch): the EARLIEST local date among the organization's branches with a time
    zone, so a mapping created "now" is effective for a visit that is happening "now" at any of them; when no branch has
    a time zone, the UTC date.
Explicit dates entered by a person are never changed; only the default and the resolution date use this module.
"""

import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Branch


def _now() -> datetime:
    """The current instant (a single seam so tests can fix the clock)."""
    return datetime.now(UTC)


def zone_for(name: str | None) -> ZoneInfo | None:
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except Exception:
        return None


def local_date(moment: datetime, timezone_name: str | None) -> date:
    """The calendar date of `moment` in the branch's time zone (UTC when the branch has none)."""
    zone = zone_for(timezone_name)
    return moment.astimezone(zone if zone is not None else UTC).date()


def current_business_date(session: Session, org: uuid.UUID, branch_id: uuid.UUID | None) -> date:
    """ "Today" for the branch, or for the whole organization when `branch_id` is None (see the module rules)."""
    now = _now()
    if branch_id is not None:
        name = session.scalar(
            select(Branch.timezone).where(Branch.organization_id == org, Branch.id == branch_id)
        )
        return local_date(now, name)
    names = [
        n
        for n in session.scalars(select(Branch.timezone).where(Branch.organization_id == org))
        if zone_for(n) is not None
    ]
    return min((local_date(now, n) for n in names), default=now.astimezone(UTC).date())


def branch_timezone(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> str | None:
    return session.scalar(
        select(Branch.timezone).where(Branch.organization_id == org, Branch.id == branch_id)
    )

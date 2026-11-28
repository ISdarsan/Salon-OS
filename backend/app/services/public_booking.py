"""Anonymous booking (master prompt 3.2): branch -> services -> stylist or "any available" -> slot -> name and phone ->
verified code -> a PENDING request that already holds its slot.

Everything below runs as the `salonos_public` database role, which cannot read a single table: it calls the allow-listed
`public_*` functions only. The slot rules are the SAME deterministic engine the receptionist uses
(`availability.evaluate`, `evaluate_hours`); this module only loads its facts through the public functions.

Fixed rules (master prompt): slots every 15 minutes, at least one hour of notice, at most 30 days ahead, every bookable
service has a duration. A request is held 12 hours or until one hour before the start, whichever is earlier.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError, UnprocessableError
from app.schemas.public import (
    OtpIssued,
    PublicBookingCreate,
    PublicBookingCreated,
    PublicBookingView,
    PublicBranch,
    PublicService,
    PublicSlot,
    PublicSlots,
    PublicStylist,
    PublicVariant,
)
from app.schemas.scheduling import ServiceItem
from app.services import public_security as sec
from app.services.availability import (
    BusinessHoursFacts,
    Busy,
    LeaveSpan,
    OverrideRow,
    ScheduleRow,
    StaffFacts,
    evaluate,
    evaluate_hours,
    load_timezone,
    total_minutes,
)

SLOT_MINUTES = 15
MIN_NOTICE = timedelta(hours=1)
MAX_AHEAD = timedelta(days=30)
HOLD = timedelta(hours=12)
OTP_SECONDS = 300
EXCLUSION_VIOLATION = "23P01"


class PublicRateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Too many requests. Please wait and try again."


class InvalidCodeError(AppError):
    status_code = 400
    code = "invalid_code"
    message = "The code is wrong or has expired."


class VerificationRequiredError(AppError):
    status_code = 400
    code = "verification_required"
    message = "Verify your phone number first."


class PublicSlotTakenError(ConflictError):
    code = "slot_unavailable"
    message = "That time is no longer available. Please choose another."


@dataclass(frozen=True)
class Line:
    service_id: uuid.UUID
    variant_id: uuid.UUID | None
    minutes: int
    buffer: int


def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)


# --------------------------------------------------------------------------- catalogue
def resolve_org(session: Session, slug: str) -> uuid.UUID:
    org = session.execute(text("SELECT salonos_private.public_org(:s)"), {"s": slug}).scalar_one()
    if org is None:
        raise NotFoundError()
    return uuid.UUID(str(org))


def list_branches(session: Session, org: uuid.UUID) -> list[PublicBranch]:
    rows = session.execute(
        text("SELECT id, name, city, address, timezone FROM salonos_private.public_branches(:o)"),
        {"o": org},
    ).all()
    return [PublicBranch(id=r[0], name=r[1], city=r[2], address=r[3], timezone=r[4]) for r in rows]


def require_branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> PublicBranch:
    for branch in list_branches(session, org):
        if branch.id == branch_id:
            return branch
    raise NotFoundError()  # unknown and not-ready branches look the same


def _service_rows(session: Session, org: uuid.UUID, branch: uuid.UUID) -> list[tuple[object, ...]]:
    return list(
        session.execute(
            text(
                "SELECT service_id, name, description, buffer_minutes, service_minutes, variant_id, "
                "variant_label, variant_minutes, price, is_starting_price "
                "FROM salonos_private.public_services(:o, :b)"
            ),
            {"o": org, "b": branch},
        ).all()
    )


def list_services(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> list[PublicService]:
    require_branch(session, org, branch_id)
    grouped: dict[uuid.UUID, PublicService] = {}
    for r in _service_rows(session, org, branch_id):
        service = grouped.setdefault(
            r[0],  # type: ignore[arg-type]
            PublicService(
                id=r[0],
                name=str(r[1]),
                description=None if r[2] is None else str(r[2]),
                duration_minutes=None if r[4] is None else int(r[4]),  # type: ignore[call-overload]
                variants=[],
            ),
        )
        if r[5] is not None and r[7] is not None:
            price = r[8]
            service.variants.append(
                PublicVariant(
                    id=r[5],
                    label=str(r[6]),
                    duration_minutes=int(r[7]),  # type: ignore[call-overload]
                    price=None if price is None else f"{Decimal(str(price)):.2f}",
                    price_is_starting=bool(r[9]),
                )
            )
    return list(grouped.values())


def list_stylists(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> list[PublicStylist]:
    require_branch(session, org, branch_id)
    rows = session.execute(
        text("SELECT id, name FROM salonos_private.public_stylists(:o, :b)"),
        {"o": org, "b": branch_id},
    ).all()
    return [PublicStylist(id=r[0], name=r[1]) for r in rows]


def resolve_lines(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, items: Sequence[ServiceItem]
) -> list[Line]:
    """The requested services with their durations. A service without a known duration is never bookable."""
    rows = _service_rows(session, org, branch_id)
    lines: list[Line] = []
    for item in items:
        mine = [r for r in rows if r[0] == item.service_id]
        if not mine:
            raise UnprocessableError("A requested service is not available for online booking.")
        buffer = int(mine[0][3])  # type: ignore[call-overload]
        if item.variant_id is not None:
            chosen = next((r for r in mine if r[5] == item.variant_id), None)
            if chosen is None or chosen[7] is None:
                raise UnprocessableError("A requested option is not available for online booking.")
            minutes = int(chosen[7])  # type: ignore[call-overload]
        else:
            if mine[0][4] is None:
                raise UnprocessableError("Choose an option for that service.")
            minutes = int(mine[0][4])  # type: ignore[call-overload]
        lines.append(Line(item.service_id, item.variant_id, minutes, buffer))
    return lines


def minutes_of(lines: Sequence[Line]) -> int:
    total = total_minutes([line.minutes for line in lines], [line.buffer for line in lines])
    if total is None:  # pragma: no cover - resolve_lines never yields an unknown duration
        raise UnprocessableError("The duration of a requested service is not known.")
    return total


# --------------------------------------------------------------------------- availability
def _load_hours(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, day: date
) -> BusinessHoursFacts | None:
    rows = session.execute(
        text(
            "SELECT weekday, is_open, opens_at, closes_at FROM salonos_private.public_branch_hours(:o, :b)"
        ),
        {"o": org, "b": branch_id},
    ).all()
    if not rows:
        return None
    closures = session.execute(
        text(
            "SELECT starts_on, ends_on, kind FROM salonos_private.public_branch_closures(:o, :b, :f, :t)"
        ),
        {"o": org, "b": branch_id, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
    ).all()
    return BusinessHoursFacts(
        weekly={int(r[0]): ((r[2], r[3]) if r[1] else None) for r in rows},
        closures=[(c[0], c[1], str(c[2])) for c in closures],
    )


def _staff_facts(
    session: Session,
    org: uuid.UUID,
    staff_id: uuid.UUID,
    branch_id: uuid.UUID,
    day: date,
    window_start: datetime,
    window_end: datetime,
) -> StaffFacts:
    params = {"o": org, "s": staff_id, "b": branch_id}
    rows = session.execute(
        text(
            "SELECT schedule_id, weekday, start_time, end_time, effective_from, effective_to "
            "FROM salonos_private.public_schedule_rows(:o, :s, :b)"
        ),
        params,
    ).all()
    breaks: dict[uuid.UUID, list[tuple[time, time]]] = {}
    for schedule_id, start, end in session.execute(
        text(
            "SELECT schedule_id, start_time, end_time FROM salonos_private.public_schedule_breaks(:o, :s, :b)"
        ),
        params,
    ):
        breaks.setdefault(schedule_id, []).append((start, end))
    overrides = session.execute(
        text(
            "SELECT on_date, kind, start_time, end_time "
            "FROM salonos_private.public_schedule_overrides(:o, :s, :b, :f, :t)"
        ),
        {**params, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
    ).all()
    leave = session.execute(
        text("SELECT start_date, end_date FROM salonos_private.public_leave_spans(:o, :s, :f, :t)"),
        {"o": org, "s": staff_id, "f": day - timedelta(days=1), "t": day + timedelta(days=1)},
    ).all()
    busy = session.execute(
        text(
            "SELECT starts_at, ends_at FROM salonos_private.public_busy_intervals(:o, :s, :f, :t)"
        ),
        {
            "o": org,
            "s": staff_id,
            "f": window_start - timedelta(days=1),
            "t": window_end + timedelta(days=1),
        },
    ).all()
    return StaffFacts(
        schedules=[
            ScheduleRow(
                weekday=r[1],
                start_time=r[2],
                end_time=r[3],
                effective_from=r[4],
                effective_to=r[5],
                breaks=tuple(breaks.get(r[0], [])),
            )
            for r in rows
        ],
        overrides=[
            OverrideRow(
                on_date=o[0],
                kind="day_off" if o[1] == "day_off" else "custom_hours",
                start_time=o[2],
                end_time=o[3],
            )
            for o in overrides
        ],
        approved_leave=[LeaveSpan(start_date=x[0], end_date=x[1]) for x in leave],
        busy=[Busy(starts_at=b[0], ends_at=b[1]) for b in busy],
    )


def day_slots(
    session: Session,
    org: uuid.UUID,
    branch: PublicBranch,
    day: date,
    minutes: int,
    stylist_id: uuid.UUID | None,
    now: datetime,
) -> dict[datetime, list[uuid.UUID]]:
    """Every verified start time on `day`: stylist ids that can take it. Empty when anything cannot be verified."""
    zone = load_timezone(branch.timezone)
    if zone is None:
        return {}
    hours = _load_hours(session, org, branch.id, day)
    if hours is None:
        return {}
    people = [
        s.id
        for s in list_stylists(session, org, branch.id)
        if stylist_id is None or s.id == stylist_id
    ]
    day_start = datetime(day.year, day.month, day.day, tzinfo=zone)
    day_end = day_start + timedelta(days=1)
    earliest, latest = now + MIN_NOTICE, now + MAX_AHEAD
    slots: dict[datetime, list[uuid.UUID]] = {}
    for sid in people:
        facts = _staff_facts(session, org, sid, branch.id, day, day_start, day_end)
        if not facts.schedules and not facts.overrides:
            continue
        cursor = day_start
        while cursor < day_end:
            start = cursor.astimezone(UTC)
            end = start + timedelta(minutes=minutes)
            if (
                earliest <= start <= latest
                and not evaluate_hours(hours, start, end, zone)[0]
                and evaluate(facts, start, end, zone).status == "available"
            ):
                slots.setdefault(start, []).append(sid)
            cursor += timedelta(minutes=SLOT_MINUTES)
    return slots


def available_slots(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    day: date,
    items: Sequence[ServiceItem],
    stylist_id: uuid.UUID | None,
    now: datetime,
) -> PublicSlots:
    branch = require_branch(session, org, branch_id)
    minutes = minutes_of(resolve_lines(session, org, branch_id, items))
    slots = day_slots(session, org, branch, day, minutes, stylist_id, now)
    return PublicSlots(
        branch_id=branch_id,
        date=day,
        timezone=branch.timezone,
        duration_minutes=minutes,
        slot_minutes=SLOT_MINUTES,
        slots=[PublicSlot(starts_at=s, stylist_ids=ids) for s, ids in sorted(slots.items())],
    )


# --------------------------------------------------------------------------- one-time codes
def issue_code(
    session: Session, settings: Settings, phone_raw: str, address: str
) -> tuple[OtpIssued, str, str]:
    """Create the challenge. Returns (response, normalised phone, the code) - the CALLER sends the code after commit."""
    phone = sec.normalize_phone(phone_raw)
    code = sec.new_code()
    row = session.execute(
        text(
            "SELECT status, challenge_id FROM salonos_private.public_otp_issue(:p, :h, :ip, :cd, :pl, :il)"
        ),
        {
            "p": phone,
            "h": sec.code_hash(settings, phone, code),
            "ip": sec.address_key(settings, address),
            "cd": settings.public_otp_cooldown_seconds,
            "pl": settings.public_otp_phone_per_hour,
            "il": settings.public_otp_ip_per_hour,
        },
    ).one()
    if row[0] != "ok":
        raise PublicRateLimitedError(
            headers={"Retry-After": str(max(settings.public_otp_cooldown_seconds, 30))}
        )
    return (
        OtpIssued(
            verification_id=row[1],
            expires_in_seconds=OTP_SECONDS,
            resend_after_seconds=settings.public_otp_cooldown_seconds,
        ),
        phone,
        code,
    )


def check_code(
    session: Session,
    settings: Settings,
    phone_raw: str,
    verification_id: uuid.UUID,
    code: str,
    address: str,
) -> str:
    """Returns the database's verdict. The attempt is counted by the database, so the caller must COMMIT before it
    turns a failure into an error (an exception inside the transaction would roll the counted attempt back)."""
    phone = sec.normalize_phone(phone_raw)
    result = session.execute(
        text("SELECT salonos_private.public_otp_check(:c, :p, :h, :ip, :il)"),
        {
            "c": verification_id,
            "p": phone,
            "h": sec.code_hash(settings, phone, code),
            "ip": sec.address_key(settings, address),
            "il": settings.public_otp_ip_per_hour * 5,
        },
    ).scalar_one()
    return str(result)


def raise_for_check(result: str) -> None:
    if result == "limited":
        raise PublicRateLimitedError()
    if result != "ok":
        raise InvalidCodeError()  # wrong, expired, locked and unknown look the same


# --------------------------------------------------------------------------- the request
def create_request(
    session: Session, settings: Settings, data: PublicBookingCreate, org: uuid.UUID, now: datetime
) -> PublicBookingCreated:
    phone = sec.normalize_phone(data.phone)
    branch = require_branch(session, org, data.branch_id)
    lines = resolve_lines(session, org, branch.id, data.services)
    minutes = minutes_of(lines)
    zone = load_timezone(branch.timezone)
    if zone is None or data.starts_at.tzinfo is None:
        raise UnprocessableError("Choose one of the offered times.")
    starts_at = data.starts_at.astimezone(UTC)
    local = starts_at.astimezone(zone)
    if local.second or local.microsecond or local.minute % SLOT_MINUTES:
        raise UnprocessableError("Choose one of the offered times.")
    slots = day_slots(session, org, branch, local.date(), minutes, data.stylist_id, now)
    candidates = slots.get(starts_at)
    if not candidates:
        raise PublicSlotTakenError()
    names = {s.id: s.name for s in list_stylists(session, org, branch.id)}
    ordered = sorted(candidates, key=lambda i: (names.get(i, ""), str(i)))
    ends_at = starts_at + timedelta(minutes=minutes)
    expires_at = min(now + HOLD, starts_at - timedelta(hours=1))
    appointment_id = uuid.uuid4()
    token = sec.sign_manage_token(settings, appointment_id, starts_at + timedelta(days=1))
    try:
        row = session.execute(
            text(
                "SELECT status, appointment_id, staff_id FROM salonos_private.public_book("
                ":o, :b, :a, :v, :p, :n, :staff, :req, :s, :e, CAST(:lines AS jsonb), :note, :x, :tok)"
            ),
            {
                "o": org,
                "b": branch.id,
                "a": appointment_id,
                "v": data.verification_id,
                "p": phone,
                "n": data.name,
                "staff": ordered,
                "req": data.stylist_id,
                "s": starts_at,
                "e": ends_at,
                "lines": _lines_json(lines),
                "note": data.note,
                "x": expires_at,
                "tok": token,
            },
        ).one()
    except DBAPIError as error:
        if _sqlstate(error) == EXCLUSION_VIOLATION:
            raise PublicSlotTakenError() from error
        raise
    status, _appointment, staff_id = row
    if status == "not_verified":
        raise VerificationRequiredError()
    if status != "ok":
        raise PublicSlotTakenError()
    return PublicBookingCreated(
        status="PENDING",
        starts_at=starts_at,
        ends_at=ends_at,
        expires_at=expires_at,
        stylist_name=names.get(staff_id),
        manage_token=token,
    )


def _lines_json(lines: Sequence[Line]) -> str:
    import json

    return json.dumps(
        [
            {
                "service_id": str(line.service_id),
                "variant_id": str(line.variant_id) if line.variant_id else "",
                "duration_minutes": line.minutes,
                "buffer_minutes": line.buffer,
            }
            for line in lines
        ]
    )


# --------------------------------------------------------------------------- the manage link
def _appointment_from(settings: Settings, token: str, now: datetime) -> uuid.UUID:
    try:
        return sec.read_manage_token(settings, token, now)
    except sec.InvalidLinkError as error:
        raise NotFoundError() from error


def view_booking(
    session: Session, settings: Settings, token: str, now: datetime
) -> PublicBookingView:
    appointment = _appointment_from(settings, token, now)
    row = session.execute(
        text(
            "SELECT status, starts_at, ends_at, expires_at, branch_name, timezone, stylist_name, services, "
            "can_cancel FROM salonos_private.public_booking_view(:a)"
        ),
        {"a": appointment},
    ).one_or_none()
    if row is None:
        raise NotFoundError()
    return PublicBookingView(
        status=row[0],
        starts_at=row[1],
        ends_at=row[2],
        expires_at=row[3],
        branch_name=row[4],
        timezone=row[5],
        stylist_name=row[6],
        services=list(row[7] or []),
        can_cancel=bool(row[8]),
    )


def cancel_booking(session: Session, settings: Settings, token: str, now: datetime) -> None:
    appointment = _appointment_from(settings, token, now)
    result = session.execute(
        text("SELECT salonos_private.public_booking_cancel(:a, :r)"),
        {"a": appointment, "r": "Cancelled by the customer"},
    ).scalar_one()
    if result == "not_found":
        raise NotFoundError()
    if result != "ok":
        raise ConflictError("This booking can no longer be cancelled online.")


def request_change(
    session: Session,
    settings: Settings,
    token: str,
    message: str,
    preferred: datetime | None,
    now: datetime,
) -> None:
    appointment = _appointment_from(settings, token, now)
    result = session.execute(
        text("SELECT salonos_private.public_booking_change_request(:a, :m, :p)"),
        {"a": appointment, "m": message, "p": preferred},
    ).scalar_one()
    if result == "not_found":
        raise NotFoundError()
    if result != "ok":
        raise ConflictError("This booking can no longer be changed online.")

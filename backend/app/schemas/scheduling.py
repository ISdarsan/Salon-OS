"""Request/response models for Phase 4 (appointments, schedules, attendance, leave, notifications)."""

import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.catalogue import Name120, WriteModel
from app.schemas.staff import Email, Phone

AppointmentStatus = Literal[
    "PENDING",
    "CONFIRMED",
    "IN_PROGRESS",
    "COMPLETED",
    "CANCELLED",
    "NO_SHOW",
    "REJECTED",
    "EXPIRED",
]
Text2000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


# --------------------------------------------------------------------------- customers
class CustomerCreate(WriteModel):
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    phone: Phone | None = None
    email: Email | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CustomerUpdate(WriteModel):
    full_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    phone: Phone | None = None
    email: Email | None = None
    notes: str | None = Field(default=None, max_length=2000)
    status: Literal["active", "inactive"] | None = None


class CustomerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    phone: str | None = None
    email: str | None = None
    notes: str | None = None
    status: str


class CustomerBrief(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None = None


# --------------------------------------------------------------------------- appointments
class ServiceItem(WriteModel):
    service_id: uuid.UUID
    variant_id: uuid.UUID | None = None


class AppointmentCreate(WriteModel):
    branch_id: uuid.UUID
    customer_id: uuid.UUID
    services: list[ServiceItem] = Field(min_length=1, max_length=10)
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    staff_id: uuid.UUID | None = None
    requested_staff_id: uuid.UUID | None = None
    customer_note: str | None = Field(default=None, max_length=2000)
    internal_note: str | None = Field(default=None, max_length=2000)
    confirm: bool = Field(
        default=False, description="Create already confirmed (needs appointment.confirm)"
    )
    override_schedule: bool = Field(
        default=False, description="Knowingly book outside the configured hours"
    )
    override_reason: Reason | None = Field(
        default=None, description="Required with override_schedule when the branch is closed"
    )


class AppointmentUpdate(WriteModel):
    services: list[ServiceItem] | None = Field(default=None, min_length=1, max_length=10)
    requested_staff_id: uuid.UUID | None = None
    customer_note: str | None = Field(default=None, max_length=2000)
    ends_at: AwareDatetime | None = None


class WalkInCustomer(WriteModel):
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    phone: Phone | None = None


class WalkInCreate(WriteModel):
    branch_id: uuid.UUID
    customer_id: uuid.UUID | None = None
    new_customer: WalkInCustomer | None = None
    services: list[ServiceItem] = Field(min_length=1, max_length=10)
    staff_id: uuid.UUID | None = None
    requested_staff_id: uuid.UUID | None = None
    arrival_at: AwareDatetime | None = Field(
        default=None, description="Defaults to the server's current time"
    )
    override_schedule: bool = False
    override_reason: Reason | None = None
    customer_note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def one_customer(self) -> "WalkInCreate":
        if (self.customer_id is None) == (self.new_customer is None):
            raise ValueError("Provide either customer_id or new_customer.")
        return self


class BookingRequestCreate(WriteModel):
    """A customer asking for an appointment. It stays PENDING until staff confirm it."""

    branch_id: uuid.UUID
    services: list[ServiceItem] = Field(min_length=1, max_length=10)
    starts_at: AwareDatetime
    requested_staff_id: uuid.UUID | None = None
    customer_note: str | None = Field(default=None, max_length=2000)


class ConfirmBody(WriteModel):
    staff_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the customer's preferred stylist"
    )
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    override_schedule: bool = False
    override_reason: Reason | None = None


class ReasonBody(WriteModel):
    reason: Reason | None = None


class RejectBody(WriteModel):
    reason: Reason


class StatusBody(WriteModel):
    status: Literal["IN_PROGRESS", "COMPLETED", "NO_SHOW"]
    reason: Reason | None = None


class RescheduleBody(WriteModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    staff_id: uuid.UUID | None = None
    reason: Reason | None = None
    override_schedule: bool = False
    override_reason: Reason | None = None


class AssignBody(WriteModel):
    staff_id: uuid.UUID | None
    override_schedule: bool = False


class NoteCreate(WriteModel):
    body: Text2000


class ChangeRequestBody(WriteModel):
    kind: Literal["reschedule", "cancel"]
    message: Reason
    preferred_starts_at: AwareDatetime | None = None


class AppointmentServiceRead(BaseModel):
    service_id: uuid.UUID
    variant_id: uuid.UUID | None
    name: str
    variant_label: str | None
    duration_minutes: int | None


class PersonBrief(BaseModel):
    id: uuid.UUID
    name: str


class AppointmentRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    status: AppointmentStatus
    source: str
    starts_at: datetime
    ends_at: datetime | None
    needs_manual_scheduling: bool
    arrival_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    customer: CustomerBrief | None
    staff: PersonBrief | None
    requested_staff: PersonBrief | None
    services: list[AppointmentServiceRead]
    customer_note: str | None
    cancelled_reason: str | None
    # waiting / in_service / done / closed - meaningful for walk-ins and shown for every booking
    service_state: str
    timezone: str | None = None
    created_at: datetime


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    body: str
    created_by: uuid.UUID | None
    created_at: datetime


class HistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    from_status: str | None
    to_status: str | None
    from_starts_at: datetime | None
    to_starts_at: datetime | None
    reason: str | None
    changed_by: uuid.UUID | None
    created_at: datetime


class CandidateAvailability(BaseModel):
    staff_id: uuid.UUID
    name: str
    status: Literal["available", "unavailable", "unverified"]
    reasons: list[str]
    requires_manual_scheduling: bool
    skill_match: bool | None = Field(
        default=None,
        description="Whether the person is recorded as able to perform every requested service",
    )


class AvailabilityRead(BaseModel):
    branch_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime | None
    duration_minutes: int | None
    duration_known: bool
    timezone: str | None
    candidates: list[CandidateAvailability]


class StylistRead(BaseModel):
    id: uuid.UUID
    name: str
    designation: str | None


# --------------------------------------------------------------------------- schedules
class BreakWrite(WriteModel):
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def ordered(self) -> "BreakWrite":
        if self.end_time <= self.start_time:
            raise ValueError("A break must end after it starts.")
        return self


class ScheduleDay(WriteModel):
    weekday: int = Field(ge=1, le=7, description="ISO weekday: 1 = Monday ... 7 = Sunday")
    start_time: time
    end_time: time
    breaks: list[BreakWrite] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def ordered(self) -> "ScheduleDay":
        if self.end_time <= self.start_time:
            raise ValueError("Working hours must end after they start.")
        for b in self.breaks:
            if b.start_time < self.start_time or b.end_time > self.end_time:
                raise ValueError("Breaks must fall inside the working hours.")
        return self


class ScheduleWrite(WriteModel):
    """Replaces a person's weekly pattern at one branch from `effective_from` (earlier rows are end-dated)."""

    branch_id: uuid.UUID
    effective_from: date
    days: list[ScheduleDay] = Field(max_length=7)

    @model_validator(mode="after")
    def distinct_days(self) -> "ScheduleWrite":
        if len({d.weekday for d in self.days}) != len(self.days):
            raise ValueError("Each weekday may appear once.")
        return self


class BreakRead(BaseModel):
    start_time: time
    end_time: time


class ScheduleRowRead(BaseModel):
    id: uuid.UUID
    staff_id: uuid.UUID
    branch_id: uuid.UUID
    weekday: int
    start_time: time
    end_time: time
    effective_from: date
    effective_to: date | None
    status: str
    breaks: list[BreakRead]


class OverrideWrite(WriteModel):
    branch_id: uuid.UUID
    on_date: date
    kind: Literal["day_off", "custom_hours"]
    start_time: time | None = None
    end_time: time | None = None
    reason: Reason | None = None

    @model_validator(mode="after")
    def shape(self) -> "OverrideWrite":
        if self.kind == "day_off" and (self.start_time or self.end_time):
            raise ValueError("A day off has no hours.")
        if self.kind == "custom_hours" and (
            self.start_time is None or self.end_time is None or self.end_time <= self.start_time
        ):
            raise ValueError("Custom hours need a start and a later end.")
        return self


class OverrideRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    staff_id: uuid.UUID
    branch_id: uuid.UUID
    on_date: date
    kind: str
    start_time: time | None
    end_time: time | None
    reason: str | None
    status: str


class StaffScheduleOverview(BaseModel):
    staff_id: uuid.UUID
    name: str
    schedule_configured: bool
    rows: list[ScheduleRowRead]
    overrides: list[OverrideRead]


class BranchSettingsWrite(WriteModel):
    timezone: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None
    ) = None


# --------------------------------------------------------------------------- attendance
class PunchBody(WriteModel):
    """Extensible on purpose. Location is NOT accepted or stored yet: presence is not verified."""

    branch_id: uuid.UUID
    notes: str | None = Field(default=None, max_length=500)


class AttendanceRead(BaseModel):
    id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None = None
    branch_id: uuid.UUID
    attendance_date: date
    punched_in_at: datetime | None
    punched_out_at: datetime | None
    status: str
    source: str
    location_status: str
    notes: str | None
    timezone: str | None = None
    presence_verified: bool = False


class AttendanceCorrect(WriteModel):
    reason: Reason
    status: (
        Literal["PRESENT", "ABSENT", "LATE", "HALF_DAY", "ON_LEAVE", "PENDING_REVIEW"] | None
    ) = None
    punched_in_at: AwareDatetime | None = None
    punched_out_at: AwareDatetime | None = None
    clear_punch_out: bool = False
    notes: str | None = Field(default=None, max_length=500)


class AttendanceManualCreate(WriteModel):
    staff_id: uuid.UUID
    branch_id: uuid.UUID
    attendance_date: date
    status: Literal["PRESENT", "ABSENT", "LATE", "HALF_DAY", "ON_LEAVE", "PENDING_REVIEW"]
    punched_in_at: AwareDatetime | None = None
    punched_out_at: AwareDatetime | None = None
    reason: Reason
    notes: str | None = Field(default=None, max_length=500)


class CorrectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    attendance_id: uuid.UUID
    corrected_by: uuid.UUID
    reason: str
    before_state: dict[str, object]
    after_state: dict[str, object]
    created_at: datetime


# --------------------------------------------------------------------------- leave
class LeaveTypeCreate(WriteModel):
    name: Name120
    requires_attachment: bool = False
    # Phase 8: approved leave of an unpaid type reduces salary. Defaults to paid (no deduction).
    is_paid: bool = True


class LeaveTypeUpdate(WriteModel):
    name: Name120 | None = None
    requires_attachment: bool | None = None
    is_paid: bool | None = None
    status: Literal["active", "inactive"] | None = None


class LeaveTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    requires_attachment: bool
    is_paid: bool = True
    status: str


class LeaveRequestCreate(WriteModel):
    leave_type_id: uuid.UUID
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=1000)
    attachment_reference: str | None = Field(
        default=None,
        max_length=500,
        description="Reference to a document stored elsewhere. File upload/storage is not built yet.",
    )

    @model_validator(mode="after")
    def ordered(self) -> "LeaveRequestCreate":
        if self.end_date < self.start_date:
            raise ValueError("The end date cannot be before the start date.")
        return self


class LeaveDecision(WriteModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=1000)


class LeaveRead(BaseModel):
    id: uuid.UUID
    staff_id: uuid.UUID
    staff_name: str | None
    leave_type_id: uuid.UUID
    leave_type_name: str | None
    start_date: date
    end_date: date
    reason: str | None
    attachment_reference: str | None
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    manager_comment: str | None
    created_at: datetime
    # two-step leave: the Manager's first approval, then HR or the Admin decides finally
    first_decided_by: uuid.UUID | None = None
    first_decided_at: datetime | None = None
    first_comment: str | None = None
    # open bookings of this person inside the leave dates (an alert for the people who approve; None when not shown)
    booking_clashes: int | None = None


# --------------------------------------------------------------------------- notifications
class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    title: str
    body: str | None
    resource_type: str | None
    resource_id: uuid.UUID | None
    read_at: datetime | None
    created_at: datetime


class MyStaffRead(BaseModel):
    id: uuid.UUID
    name: str
    branch_ids: list[uuid.UUID]

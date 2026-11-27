"""Anonymous booking API shapes. Nothing here carries a customer's history, a staff member's personal data or any
hint about whether a phone number is already known."""

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.scheduling import ServiceItem


class PublicModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
PhoneInput = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=24)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class PublicBranch(BaseModel):
    id: uuid.UUID
    name: str
    city: str | None
    address: str | None
    timezone: str


class PublicVariant(BaseModel):
    id: uuid.UUID
    label: str
    duration_minutes: int
    price: str | None
    price_is_starting: bool


class PublicService(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    duration_minutes: int | None
    variants: list[PublicVariant]


class PublicStylist(BaseModel):
    id: uuid.UUID
    name: str


class PublicSlot(BaseModel):
    starts_at: datetime
    stylist_ids: list[uuid.UUID]


class PublicSlots(BaseModel):
    branch_id: uuid.UUID
    date: date
    timezone: str
    duration_minutes: int
    slot_minutes: int
    slots: list[PublicSlot]


class OtpRequest(PublicModel):
    phone: PhoneInput


class OtpIssued(BaseModel):
    verification_id: uuid.UUID
    expires_in_seconds: int
    resend_after_seconds: int


class OtpVerify(PublicModel):
    phone: PhoneInput
    verification_id: uuid.UUID
    code: Code


class OtpVerified(BaseModel):
    verified: bool = True
    verification_id: uuid.UUID


class PublicBookingCreate(PublicModel):
    branch_id: uuid.UUID
    services: list[ServiceItem] = Field(min_length=1, max_length=5)
    starts_at: datetime
    stylist_id: uuid.UUID | None = None  # None = any available stylist
    name: Name
    phone: PhoneInput
    verification_id: uuid.UUID
    note: Note | None = None


class PublicBookingCreated(BaseModel):
    status: str
    starts_at: datetime
    ends_at: datetime
    expires_at: datetime
    stylist_name: str | None
    manage_token: str


class PublicBookingView(BaseModel):
    status: str
    starts_at: datetime
    ends_at: datetime | None
    expires_at: datetime | None
    branch_name: str
    timezone: str | None
    stylist_name: str | None
    services: list[str]
    can_cancel: bool


class PublicChangeRequest(PublicModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    preferred_starts_at: datetime | None = None


class PublicAck(BaseModel):
    ok: bool = True


class PublicReviewView(BaseModel):
    """What the review page shows: the visit in plain words and the (single, rating-independent) public review link."""

    branch_name: str
    services: list[str]
    stylist_name: str | None
    visit_date: date
    expires_at: datetime
    review_url: str | None


class PublicReviewSubmit(PublicModel):
    rating: Annotated[int, Field(ge=1, le=5)]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None = (
        None
    )


class PublicReviewDone(BaseModel):
    ok: bool = True
    review_url: str | None  # the same public review link for every rating (no gating)

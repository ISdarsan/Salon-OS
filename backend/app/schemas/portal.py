"""Customer-facing and portal-admin schemas (Phase 5).

Customer-facing models are deliberately narrow: no staff-only fields, no member prices, no internal notes, no
other customers' data, no draft/archived catalogue rows.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.catalogue import WriteModel
from app.schemas.scheduling import ServiceItem
from app.schemas.staff import Phone

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


# --------------------------------------------------------------------------- enrolment and identity
class EnrollBody(WriteModel):
    organization_slug: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]


class EnrollResult(BaseModel):
    organization_id: uuid.UUID


class PortalMe(BaseModel):
    state: Literal["linked", "link_pending", "unlinked"]
    customer_name: str | None = None
    account_email: str | None = None


class ProfileRead(BaseModel):
    full_name: str
    phone: str | None
    contact_email: str | None
    account_email: str | None


class ProfileUpdate(WriteModel):
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    phone: Phone | None = None


# --------------------------------------------------------------------------- catalogue
class PortalVariant(BaseModel):
    id: uuid.UUID
    label: str | None
    variant_type: str
    sort_order: int
    price: str | None = Field(
        description="Published regular price as a decimal string; null = not published"
    )
    price_is_starting: bool
    duration_minutes: int | None


class PortalService(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    category_id: uuid.UUID | None
    audience: str
    duration_minutes: int | None
    variants: list[PortalVariant]


class PortalCategory(BaseModel):
    id: uuid.UUID
    name: str


class PortalCatalogue(BaseModel):
    categories: list[PortalCategory]
    services: list[PortalService]


class PortalBranch(BaseModel):
    id: uuid.UUID
    name: str
    city: str | None
    address: str | None
    timezone: str | None


class PortalStylist(BaseModel):
    id: uuid.UUID
    name: str


# --------------------------------------------------------------------------- availability and booking
class Slot(BaseModel):
    starts_at: datetime
    stylist_ids: list[uuid.UUID]


class PortalAvailability(BaseModel):
    branch_id: uuid.UUID
    date: date
    timezone: str | None
    duration_minutes: int | None
    slot_minutes: int | None
    slots: list[Slot]
    stylists: list[PortalStylist]
    manual_review_required: bool
    reasons: list[str]


class PortalBookingCreate(WriteModel):
    branch_id: uuid.UUID
    services: list[ServiceItem] = Field(min_length=1, max_length=10)
    starts_at: AwareDatetime
    requested_staff_id: uuid.UUID | None = None
    customer_note: str | None = Field(default=None, max_length=1000)


class PortalAppointment(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    branch_name: str | None
    status: str
    starts_at: datetime
    ends_at: datetime | None
    timezone: str | None
    services: list[str]
    stylist_name: str | None
    preferred_stylist_name: str | None
    customer_note: str | None
    needs_manual_review: bool
    can_withdraw: bool
    can_request_change: bool
    availability_verified: bool | None = None


class PortalChangeRequest(WriteModel):
    kind: Literal["reschedule", "cancel"]
    message: Note
    preferred_starts_at: AwareDatetime | None = None


# --------------------------------------------------------------------------- consent and privacy
class ConsentDecisionBody(WriteModel):
    version_id: uuid.UUID
    decision: Literal["granted", "withdrawn"]


class PortalConsent(BaseModel):
    version_id: uuid.UUID
    purpose: str
    version: int
    title: str
    body: str
    my_decision: Literal["granted", "withdrawn"] | None
    decided_at: datetime | None


class PrivacyRequestCreate(WriteModel):
    kind: Literal["access", "deletion"]
    note: Note | None = None


class PrivacyEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime


class PrivacyRequestRead(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    customer_note: str | None
    decision_note: str | None
    created_at: datetime
    customer_name: str | None = None
    events: list[PrivacyEventRead] = []


class MyData(BaseModel):
    generated_at: datetime
    profile: ProfileRead
    appointments: list[PortalAppointment]
    consents: list[PortalConsent]
    privacy_requests: list[PrivacyRequestRead]


# --------------------------------------------------------------------------- portal administration
class PortalSettingsRead(BaseModel):
    self_registration_enabled: bool
    slot_minutes: int | None


class PortalSettingsWrite(WriteModel):
    self_registration_enabled: bool
    slot_minutes: int | None = Field(default=None, ge=5, le=240)


class LinkCandidate(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str | None
    email: str | None


class LinkRequestRead(BaseModel):
    id: uuid.UUID
    status: str
    requester_name: str | None
    requester_email: str | None
    candidate_count: int
    candidates: list[LinkCandidate]
    created_at: datetime
    decision_note: str | None


class LinkDecision(WriteModel):
    approve: bool
    customer_id: uuid.UUID | None = None
    note: Note | None = None


class ConsentVersionCreate(WriteModel):
    purpose: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,58}$")]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]


class ConsentVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    purpose: str
    version: int
    title: str
    body: str
    status: str
    published_at: datetime | None


class PrivacyDecision(WriteModel):
    status: Literal["in_review", "approved", "rejected", "fulfilled"]
    note: Note | None = None

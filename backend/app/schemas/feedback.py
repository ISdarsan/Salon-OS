"""Phase 9 request and response models: complaints, reviews and the feedback settings.

Customer-facing models are deliberately narrow: no internal notes, no priority, no due date, no moderation status,
no other customers' data. Requests reject unknown fields, so a client can never smuggle tenant keys or states.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.schemas.catalogue import WriteModel

ComplaintStatus = Literal[
    "SUBMITTED",
    "UNDER_REVIEW",
    "ASSIGNED",
    "IN_PROGRESS",
    "WAITING_FOR_CUSTOMER",
    "RESOLVED",
    "REJECTED",
    "REOPENED",
    "CLOSED",
]
Priority = Literal["low", "normal", "high", "urgent"]
ReviewStatus = Literal["PENDING", "PUBLISHED", "HIDDEN", "FLAGGED", "REJECTED"]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
ResponseBody = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


# --------------------------------------------------------------------------- categories
class CategoryRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_active: bool


class CategoryCreate(WriteModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = (
        None
    )


class CategoryUpdate(WriteModel):
    name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
        | None
    ) = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = (
        None
    )
    is_active: bool | None = None


# --------------------------------------------------------------------------- complaints: shared pieces
class ComplaintMessageRead(BaseModel):
    id: uuid.UUID
    visibility: Literal["customer", "internal"]
    author_role: Literal["customer", "staff"]
    author_name: str | None = None
    mine: bool = False
    body: str
    created_at: datetime


class ComplaintHistoryRead(BaseModel):
    from_status: str | None
    to_status: str
    actor_name: str | None
    reason: str | None
    created_at: datetime


class ComplaintMessageCreate(WriteModel):
    body: Body


# --------------------------------------------------------------------------- complaints: customer side
class PortalComplaintCreate(WriteModel):
    category_id: uuid.UUID
    subject: Subject
    description: Body
    branch_id: uuid.UUID | None = Field(
        default=None, description="Required unless an appointment is given (its branch is used)"
    )
    appointment_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None


class PortalComplaint(BaseModel):
    id: uuid.UUID
    branch_name: str
    category_name: str
    subject: str
    description: str
    status: ComplaintStatus
    submitted_at: datetime
    resolved_at: datetime | None
    resolution_notes: str | None = Field(
        default=None, description="Shown only once the complaint is resolved, rejected or closed"
    )
    appointment_id: uuid.UUID | None
    service_name: str | None
    can_reply: bool
    can_reopen: bool
    reopen_until: datetime | None = None
    messages: list[ComplaintMessageRead] = []


class PortalComplaintReopen(WriteModel):
    reason: Reason


# --------------------------------------------------------------------------- complaints: management side
class ComplaintRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    branch_name: str
    customer_id: uuid.UUID
    customer_name: str | None
    appointment_id: uuid.UUID | None
    service_id: uuid.UUID | None
    service_name: str | None
    assigned_staff_id: uuid.UUID | None
    assigned_staff_name: str | None
    category_id: uuid.UUID
    category_name: str
    review_id: uuid.UUID | None
    subject: str
    priority: Priority
    status: ComplaintStatus
    submitted_via: Literal["customer", "staff", "system"]
    due_at: datetime | None
    first_response_due_at: datetime | None = None
    resolution_due_at: datetime | None = None
    first_response_at: datetime | None = None
    escalation_level: int = 0
    escalated_at: datetime | None = None
    submitted_at: datetime
    assigned_at: datetime | None
    resolved_at: datetime | None
    reopen_count: int


class ComplaintDetail(ComplaintRead):
    description: str
    resolution_notes: str | None
    messages: list[ComplaintMessageRead]
    history: list[ComplaintHistoryRead]
    can_manage: bool
    can_resolve: bool
    can_note: bool


class ComplaintLog(WriteModel):
    """A complaint logged by staff on behalf of a customer (submitted_via = 'staff')."""

    customer_id: uuid.UUID
    branch_id: uuid.UUID
    category_id: uuid.UUID
    subject: Subject
    description: Body
    appointment_id: uuid.UUID | None = None
    service_id: uuid.UUID | None = None
    review_id: uuid.UUID | None = None
    priority: Priority = "normal"


class ComplaintUpdate(WriteModel):
    priority: Priority | None = None
    due_at: datetime | None = None
    clear_due_at: bool = False
    category_id: uuid.UUID | None = None


class ComplaintAssign(WriteModel):
    staff_id: uuid.UUID
    note: Reason | None = None


class ComplaintStatusChange(WriteModel):
    to_status: ComplaintStatus
    reason: Reason | None = None
    resolution_notes: Reason | None = None


class ManagementMessageCreate(WriteModel):
    visibility: Literal["customer", "internal"]
    body: Body


class ComplaintSummary(BaseModel):
    by_status: dict[str, int]
    by_priority: dict[str, int]
    open_total: int
    unassigned: int
    overdue: int


# --------------------------------------------------------------------------- reviews
class ReviewCreate(WriteModel):
    appointment_id: uuid.UUID
    service_id: uuid.UUID | None = None
    rating: Annotated[int, Field(ge=1, le=5)]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None = (
        None
    )


class ReviewEdit(WriteModel):
    rating: Annotated[int, Field(ge=1, le=5)]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None = (
        None
    )


class ReviewResponseRead(BaseModel):
    id: uuid.UUID
    author_name: str | None
    body: str
    created_at: datetime


class ResponseView(BaseModel):
    body: str
    created_at: datetime


class PortalReview(BaseModel):
    id: uuid.UUID
    appointment_id: uuid.UUID
    branch_name: str
    service_name: str | None
    staff_name: str | None
    rating: int
    feedback: str | None
    original_rating: int
    original_feedback: str | None
    created_at: datetime
    edited_at: datetime | None
    withdrawn: bool
    can_edit: bool
    edit_until: datetime | None
    responses: list[ResponseView] = []


class EligibleAppointment(BaseModel):
    appointment_id: uuid.UUID
    branch_id: uuid.UUID
    branch_name: str
    starts_at: datetime
    services: list[str]
    staff_name: str | None


class ReviewLink(BaseModel):
    """The same external public-review link for every customer; it never depends on a rating."""

    url: str | None
    branch_id: uuid.UUID | None = None


class ReviewHistoryRead(BaseModel):
    from_status: str | None
    to_status: str
    actor_name: str | None
    reason: str | None
    created_at: datetime


class ReviewRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    branch_name: str
    customer_name: str | None = Field(
        description="Hidden from staff who see only the published reviews about themselves"
    )
    appointment_id: uuid.UUID
    service_id: uuid.UUID | None
    service_name: str | None
    staff_id: uuid.UUID | None
    staff_name: str | None
    rating: int
    feedback: str | None
    original_rating: int
    original_feedback: str | None
    status: ReviewStatus
    low_rating: bool
    edited_at: datetime | None
    withdrawn_at: datetime | None
    created_at: datetime
    responses: list[ReviewResponseRead] = []
    history: list[ReviewHistoryRead] = []
    can_moderate: bool = False
    can_respond: bool = False


class ReviewModerate(WriteModel):
    to_status: ReviewStatus
    reason: Reason | None = None


class ReviewResponseCreate(WriteModel):
    body: ResponseBody


# --------------------------------------------------------------------------- settings
def _check_url(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    value = value.strip()
    if (
        len(value) > 500
        or " " in value
        or not value.lower().startswith("https://")
        or len(value) < 12
    ):
        raise ValueError("Use a full https:// link of at most 500 characters")
    return value


class BranchLink(BaseModel):
    branch_id: uuid.UUID
    branch_name: str
    public_review_url: str | None


class FeedbackSettingsRead(BaseModel):
    public_review_url: str | None
    complaint_reopen_days: int
    complaint_first_response_hours: int = 24
    complaint_resolution_hours: int = 72
    branches: list[BranchLink]


class FeedbackSettingsWrite(WriteModel):
    public_review_url: str | None = None
    complaint_reopen_days: Annotated[int, Field(ge=1, le=365)] = 14
    # DEFAULT 24 h / 72 h (master 3.8); omitted means unchanged
    complaint_first_response_hours: Annotated[int, Field(ge=1, le=720)] | None = None
    complaint_resolution_hours: Annotated[int, Field(ge=1, le=2160)] | None = None

    _url = field_validator("public_review_url")(_check_url)


class BranchLinkWrite(WriteModel):
    public_review_url: str | None = None

    _url = field_validator("public_review_url")(_check_url)


class ReviewComplaintOpen(WriteModel):
    """A person takes a (typically low-rated) review into the complaint workflow."""

    category_id: uuid.UUID
    subject: Subject
    description: Body


class ReviewInviteRead(BaseModel):
    """The single-use link for one visit. `token` goes at the end of the public review address."""

    appointment_id: uuid.UUID
    token: str
    expires_at: datetime
    reused: bool = False


class EscalatedComplaint(BaseModel):
    complaint_id: uuid.UUID
    branch_id: uuid.UUID
    level: int


class EscalationResult(BaseModel):
    escalated: list[EscalatedComplaint]

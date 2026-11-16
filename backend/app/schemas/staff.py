import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.catalogue import Name120, Name200, SimpleStatus, WriteModel

Phone = Annotated[str, Field(min_length=5, max_length=32, pattern=r"^[0-9+()\-\s]+$")]
Email = Annotated[str, Field(max_length=320, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]


class DesignationCreate(WriteModel):
    name: Name120
    sort_order: int = Field(default=0, ge=0, le=10_000)
    status: SimpleStatus = "active"


class DesignationUpdate(WriteModel):
    name: Name120 | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    status: SimpleStatus | None = None


class DesignationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    sort_order: int
    status: str


class StaffCreate(WriteModel):
    full_name: Name200
    display_name: str | None = Field(default=None, max_length=120)
    designation_id: uuid.UUID | None = None
    user_profile_id: uuid.UUID | None = None
    phone: Phone | None = None
    email: Email | None = None
    joined_on: date | None = None
    status: SimpleStatus = "active"
    branch_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    primary_branch_id: uuid.UUID | None = None
    service_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class StaffUpdate(WriteModel):
    full_name: Name200 | None = None
    display_name: str | None = Field(default=None, max_length=120)
    designation_id: uuid.UUID | None = None
    user_profile_id: uuid.UUID | None = None
    phone: Phone | None = None
    email: Email | None = None
    joined_on: date | None = None
    status: SimpleStatus | None = None


class BranchAssignmentWrite(WriteModel):
    branch_ids: list[uuid.UUID] = Field(max_length=50)
    primary_branch_id: uuid.UUID | None = None


class SkillsWrite(WriteModel):
    service_ids: list[uuid.UUID] = Field(max_length=500)


class StaffRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    display_name: str | None
    designation_id: uuid.UUID | None
    user_profile_id: uuid.UUID | None
    # Contact details are only returned to callers who manage staff organization-wide.
    phone: str | None
    email: str | None
    joined_on: date | None
    status: str
    branch_ids: list[uuid.UUID] = []
    primary_branch_id: uuid.UUID | None = None
    service_ids: list[uuid.UUID] = []
    created_at: datetime
    updated_at: datetime


StaffSort = Literal["name", "recent"]

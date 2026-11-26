import re
import uuid
from datetime import datetime, time
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")


class BranchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    branch_code: str = Field(min_length=1, max_length=40)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped

    @field_validator("branch_code")
    @classmethod
    def _validate_code(cls, value: str) -> str:
        if not _CODE.match(value):
            raise ValueError("branch_code may contain letters, digits, '-' and '_' only")
        return value


class BranchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    branch_code: str
    address: str | None
    city: str | None
    state: str | None
    country: str | None
    status: str
    timezone: str | None = None
    created_at: datetime
    updated_at: datetime


class BusinessHoursDay(BaseModel):
    """One weekday (0 = Monday ... 6 = Sunday) in the branch's local time: open with an interval, or closed."""

    model_config = ConfigDict(extra="forbid")

    weekday: int = Field(ge=0, le=6)
    is_open: bool
    opens_at: time | None = None
    closes_at: time | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.is_open:
            if self.opens_at is None or self.closes_at is None:
                raise ValueError("an open day needs opens_at and closes_at")
            if self.opens_at.tzinfo is not None or self.closes_at.tzinfo is not None:
                raise ValueError("times are local to the branch: do not include a UTC offset")
            if self.opens_at >= self.closes_at:
                raise ValueError(
                    "opens_at must be before closes_at (overnight spans are not supported)"
                )
        elif self.opens_at is not None or self.closes_at is not None:
            raise ValueError("a closed day has no opening or closing time")
        return self


class BusinessHoursWrite(BaseModel):
    """The days to set. Days not listed are left as they are; a day cannot be listed twice."""

    model_config = ConfigDict(extra="forbid")

    days: list[BusinessHoursDay] = Field(min_length=1, max_length=7)

    @model_validator(mode="after")
    def _unique_days(self) -> Self:
        if len({d.weekday for d in self.days}) != len(self.days):
            raise ValueError("each weekday may be listed once")
        return self


class BusinessHoursRead(BaseModel):
    branch_id: uuid.UUID
    timezone: str | None
    configured: bool
    days: list[BusinessHoursDay]

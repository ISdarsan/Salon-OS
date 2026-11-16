import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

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

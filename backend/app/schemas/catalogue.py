import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Name120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Name200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Minutes = Annotated[int, Field(gt=0, le=1440)]

ServiceStatus = Literal["draft", "active", "inactive", "archived"]
Audience = Literal["all", "women", "men"]
VariantType = Literal["standard", "hair_length", "area", "quantity", "other"]
SimpleStatus = Literal["active", "inactive", "archived"]


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class WriteModel(BaseModel):
    """Requests reject unknown fields, so a client can never smuggle tenant keys such as organization_id."""

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- categories
class CategoryCreate(WriteModel):
    name: Name120
    sort_order: int = Field(default=0, ge=0, le=10_000)
    status: SimpleStatus = "active"


class CategoryUpdate(WriteModel):
    name: Name120 | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    status: SimpleStatus | None = None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    sort_order: int
    status: str


# --------------------------------------------------------------------------- variants and services
class VariantInput(WriteModel):
    label: str | None = Field(default=None, max_length=80)
    variant_type: VariantType = "standard"
    sort_order: int = Field(default=0, ge=0, le=10_000)
    regular_price: Price | None = None
    member_price: Price | None = None
    member_available: bool = True
    is_starting_price: bool = False
    duration_minutes: Minutes | None = None

    _label = field_validator("label")(_clean)

    @model_validator(mode="after")
    def _member_rules(self) -> "VariantInput":
        if not self.member_available and self.member_price is not None:
            raise ValueError(
                "member_price must be empty when the service is not available to members"
            )
        return self


class VariantUpdate(WriteModel):
    label: str | None = Field(default=None, max_length=80)
    variant_type: VariantType | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10_000)
    regular_price: Price | None = None
    member_price: Price | None = None
    member_available: bool | None = None
    is_starting_price: bool | None = None
    duration_minutes: Minutes | None = None
    status: ServiceStatus | None = None

    _label = field_validator("label")(_clean)


class ServiceCreate(WriteModel):
    name: Name200
    category_id: uuid.UUID | None = None
    audience: Audience = "all"
    description: str | None = Field(default=None, max_length=4000)
    duration_minutes: Minutes | None = None
    buffer_minutes: int = Field(default=0, ge=0, le=240)
    is_best_seller: bool = False
    status: ServiceStatus = "draft"
    source_reference: str | None = Field(default=None, max_length=500)
    variants: list[VariantInput] = Field(
        default_factory=lambda: [VariantInput()], min_length=1, max_length=20
    )

    @model_validator(mode="after")
    def _variant_rules(self) -> "ServiceCreate":
        labels = [(v.label or "").lower() for v in self.variants]
        if len(set(labels)) != len(labels):
            raise ValueError("variant labels must be unique within a service")
        if len(self.variants) > 1 and any(v.label is None for v in self.variants):
            raise ValueError("every variant needs a label when a service has more than one")
        return self


class ServiceUpdate(WriteModel):
    name: Name200 | None = None
    category_id: uuid.UUID | None = None
    audience: Audience | None = None
    description: str | None = Field(default=None, max_length=4000)
    duration_minutes: Minutes | None = None
    buffer_minutes: int | None = Field(default=None, ge=0, le=240)
    is_best_seller: bool | None = None
    status: ServiceStatus | None = None
    source_reference: str | None = Field(default=None, max_length=500)


class VariantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    service_id: uuid.UUID
    label: str | None
    variant_type: str
    sort_order: int
    regular_price: Decimal | None
    member_price: Decimal | None
    member_available: bool
    is_starting_price: bool
    duration_minutes: int | None
    status: str


class ServiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    category_id: uuid.UUID | None
    name: str
    audience: str
    description: str | None
    duration_minutes: int | None
    buffer_minutes: int
    is_best_seller: bool
    status: str
    source: str
    source_reference: str | None
    created_at: datetime
    updated_at: datetime
    variants: list[VariantRead]
    # Data-completeness flags the UI shows to the owner (never silently defaulted).
    missing_price: bool = False
    missing_duration: bool = False


# --------------------------------------------------------------------------- branch overrides
class OverrideWrite(WriteModel):
    is_available: bool = True
    regular_price: Price | None = None
    member_price: Price | None = None
    status: Literal["active", "archived"] = "active"


class OverrideRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    variant_id: uuid.UUID
    is_available: bool
    regular_price: Decimal | None
    member_price: Decimal | None
    status: str


class BranchVariantView(BaseModel):
    """A variant as offered at one branch: organization price unless the branch overrides it."""

    variant_id: uuid.UUID
    label: str | None
    variant_type: str
    regular_price: Decimal | None
    member_price: Decimal | None
    member_available: bool
    is_starting_price: bool
    duration_minutes: int | None
    is_available: bool
    price_overridden: bool


class BranchServiceView(BaseModel):
    service_id: uuid.UUID
    name: str
    category_id: uuid.UUID | None
    audience: str
    is_best_seller: bool
    duration_minutes: int | None
    variants: list[BranchVariantView]

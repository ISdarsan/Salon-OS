import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.catalogue import Name200, ServiceStatus, WriteModel

Unit = Literal["g", "ml", "piece", "kit"]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]
NonNegativeQuantity = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]
Kind = Literal["consumable", "retail"]


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class ProductCreate(WriteModel):
    name: Name200
    brand: str | None = Field(default=None, max_length=120)
    product_line: str | None = Field(default=None, max_length=120)
    kind: Kind = "consumable"
    base_unit: Unit
    pack_size: Quantity | None = None
    sku: str | None = Field(default=None, max_length=80)
    barcode: str | None = Field(default=None, max_length=80)
    shade_code: str | None = Field(default=None, max_length=40)
    status: ServiceStatus = "draft"
    source_reference: str | None = Field(default=None, max_length=500)

    _opt = field_validator("brand", "product_line", "sku", "barcode", "shade_code")(_clean)


class ProductUpdate(WriteModel):
    name: Name200 | None = None
    brand: str | None = Field(default=None, max_length=120)
    product_line: str | None = Field(default=None, max_length=120)
    kind: Kind | None = None
    base_unit: Unit | None = None
    pack_size: Quantity | None = None
    sku: str | None = Field(default=None, max_length=80)
    barcode: str | None = Field(default=None, max_length=80)
    shade_code: str | None = Field(default=None, max_length=40)
    status: ServiceStatus | None = None
    source_reference: str | None = Field(default=None, max_length=500)


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    brand: str | None
    product_line: str | None
    kind: str
    base_unit: str
    pack_size: Decimal | None
    sku: str | None
    barcode: str | None
    shade_code: str | None
    status: str
    source: str
    source_reference: str | None


class GroupCreate(WriteModel):
    name: Name200
    description: str | None = Field(default=None, max_length=2000)
    base_unit: Unit
    status: ServiceStatus = "draft"
    product_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class GroupUpdate(WriteModel):
    name: Name200 | None = None
    description: str | None = Field(default=None, max_length=2000)
    status: ServiceStatus | None = None


class GroupMembersWrite(WriteModel):
    product_ids: list[uuid.UUID] = Field(max_length=200)


class GroupRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    base_unit: str
    status: str
    product_ids: list[uuid.UUID] = []


# --------------------------------------------------------------------------- mapping lines
class MappingCreate(WriteModel):
    service_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    product_group_id: uuid.UUID | None = None
    quantity_mode: Literal["fixed", "range", "actual", "excluded"]
    quantity: Quantity | None = None
    quantity_min: NonNegativeQuantity | None = None
    quantity_max: NonNegativeQuantity | None = None
    unit: Unit | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    source_text: str | None = Field(default=None, max_length=500)
    source_reference: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _shape(self) -> "MappingCreate":
        if (self.product_id is None) == (self.product_group_id is None):
            raise ValueError("give exactly one of product_id or product_group_id")
        mode = self.quantity_mode
        if mode == "fixed" and (
            self.quantity is None or self.quantity_min is not None or self.quantity_max is not None
        ):
            raise ValueError("a fixed line needs `quantity` only")
        if mode == "range":
            if self.quantity is not None or self.quantity_min is None or self.quantity_max is None:
                raise ValueError("a range line needs quantity_min and quantity_max only")
            if self.quantity_max < self.quantity_min:
                raise ValueError("quantity_max must not be below quantity_min")
        if mode in ("actual", "excluded") and any(
            value is not None for value in (self.quantity, self.quantity_min, self.quantity_max)
        ):
            raise ValueError(f"a {mode} line carries no quantity")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to must not be before effective_from")
        return self


class MappingUpdate(WriteModel):
    """Drafts accept any of these. Active lines accept only effective_to and notes (history is preserved)."""

    variant_id: uuid.UUID | None = None
    quantity_mode: Literal["fixed", "range", "actual", "excluded"] | None = None
    quantity: Quantity | None = None
    quantity_min: NonNegativeQuantity | None = None
    quantity_max: NonNegativeQuantity | None = None
    unit: Unit | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = Field(default=None, max_length=2000)


class MappingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID | None
    service_id: uuid.UUID
    variant_id: uuid.UUID | None
    product_id: uuid.UUID | None
    product_group_id: uuid.UUID | None
    quantity_mode: str
    quantity: Decimal | None
    quantity_min: Decimal | None
    quantity_max: Decimal | None
    unit: str | None
    effective_from: date
    effective_to: date | None
    status: str
    source: str
    source_reference: str | None
    source_text: str | None
    notes: str | None
    approved_by: uuid.UUID | None
    approved_at: datetime | None


class ResolvedComponentRead(BaseModel):
    line_id: uuid.UUID
    product_id: uuid.UUID | None
    product_group_id: uuid.UUID | None
    quantity_mode: str
    quantity: Decimal | None
    quantity_min: Decimal | None
    quantity_max: Decimal | None
    unit: str | None
    scope: str
    variant_specific: bool
    needs_entry: bool


class EffectiveMappingRead(BaseModel):
    service_id: uuid.UUID
    branch_id: uuid.UUID | None
    variant_id: uuid.UUID | None
    on: date
    components: list[ResolvedComponentRead]

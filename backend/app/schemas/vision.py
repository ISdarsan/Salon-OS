"""Stage 11 schemas: shelf zones, private photos and their counts."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Fraction = Annotated[Decimal, Field(ge=0, le=1, max_digits=6, decimal_places=5)]


class ZoneCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    x0: Fraction
    y0: Fraction
    x1: Fraction
    y1: Fraction


class ZoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    name: str
    x0: Decimal
    y0: Decimal
    x1: Decimal
    y1: Decimal


class PhotoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    status: str
    reject_reason: str | None
    error_code: str | None
    quality: dict[str, Any]
    model_version: str | None
    uploaded_at: datetime
    processed_at: datetime | None
    retain_until: datetime
    deleted_at: datetime | None


class ZoneObservation(BaseModel):
    observation_id: uuid.UUID
    zone_id: uuid.UUID | None
    zone_name: str | None
    product_id: uuid.UUID
    product_name: str
    counted_units: int
    mean_score: float | None
    boxes: list[Any] | None
    verified_units: int | None
    model_version: str | None
    ledger_quantity: str


class PhotoDetail(PhotoRead):
    observations: list[ZoneObservation]
    note: str = (
        "A shelf count is evidence, not total stock: stock kept elsewhere and partly used containers are not on the shelf. "
        "Nothing changes stock until a person approves an adjustment."
    )


class AccuracyRead(BaseModel):
    verified: int
    unverified: int
    verified_share: float | None  # rates below are OF VERIFIED counts only
    confirmed: int
    corrected: int
    correction_rate: float | None
    within_one_rate: float | None
    mean_absolute_error: float
    target_within_one: float

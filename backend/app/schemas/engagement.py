"""Stage 9 schemas: churn verdicts, winback queueing and marketing consent."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class ChurnRead(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    last_branch_id: uuid.UUID
    visits: int
    last_visit_date: date
    days_since: int
    median_gap_days: Decimal | None
    threshold_days: Decimal
    rule: Literal["gap_median", "fixed_60"]
    at_risk: bool
    excluded_reason: Literal["upcoming_booking"] | None
    reason: str  # the sentence shown to the user
    computed_at: datetime
    marketing_consent: bool


class ChurnRefreshResult(BaseModel):
    customers: int


class WinbackRequest(BaseModel):
    # default (null): every at-risk customer
    customer_ids: Annotated[list[uuid.UUID], Field(max_length=200)] | None = None


class WinbackResult(BaseModel):
    queued: int
    suppressed: int  # no consent, no phone: stored as suppressed, never sent
    duplicate: int  # already queued for this lapse
    skipped: int  # not currently at risk


class MarketingConsentBody(BaseModel):
    decision: Literal["granted", "withdrawn"]


class MarketingConsentRead(BaseModel):
    customer_id: uuid.UUID
    granted: bool

"""Phase 10 report schemas.

Every report answers with the same envelope: headline metrics, tables (each with typed columns; a table may name the
chart that draws it), completeness notes, the branches that were excluded and why, and the definitions of every metric
shown. The screen, the CSV and the PDF are all produced from this one structure, so an export can never contain more
(or different) data than the screen. Money is a string with two decimals; nothing here is a float.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["text", "money", "count", "percent", "number", "date", "days"]


class Metric(BaseModel):
    key: str
    label: str
    value: str | None
    kind: Kind = "money"
    basis: str | None = None
    estimate: bool = False
    note: str | None = None
    change: str | None = (
        None  # relative change against the previous period, when comparison is requested
    )


class Column(BaseModel):
    key: str
    label: str
    kind: Kind = "text"


class Table(BaseModel):
    key: str
    title: str
    columns: list[Column]
    rows: list[dict[str, str | None]]
    note: str | None = None
    chart: Literal["bar", "line", "stacked"] | None = None
    x: str | None = None  # the column that labels the x axis of the chart
    series: list[str] = Field(default_factory=list)  # the numeric columns the chart draws


class Completeness(BaseModel):
    code: str
    severity: Literal["info", "warning"]
    message: str


class BranchRef(BaseModel):
    id: uuid.UUID
    name: str


class ExcludedBranch(BaseModel):
    id: uuid.UUID
    name: str
    reason: str


class PeriodInfo(BaseModel):
    start: date
    end: date
    compare_start: date | None = None
    compare_end: date | None = None


class Definition(BaseModel):
    key: str
    label: str
    formula: str
    source: str
    date_rule: str
    branch_rule: str
    limitations: str


class ReportResult(BaseModel):
    report: str
    title: str
    basis: str
    period: PeriodInfo
    branches: list[BranchRef]
    excluded_branches: list[ExcludedBranch]
    metrics: list[Metric]
    tables: list[Table]
    completeness: list[Completeness]
    definitions: list[Definition]


class InsightEvidence(BaseModel):
    metric: str
    current: str
    previous: str
    change_percent: str
    current_sample: int
    previous_sample: int
    threshold_percent: str
    min_sample: int


class Insight(BaseModel):
    rule_key: str
    title: str
    message: str
    evidence: InsightEvidence
    report: str  # the report that holds the underlying numbers
    branch_id: uuid.UUID | None = None


class InsightRuleState(BaseModel):
    rule_key: str
    label: str
    enabled: bool
    change_percent: Decimal | None
    min_sample: int | None


class InsightsResult(BaseModel):
    period: PeriodInfo
    branches: list[BranchRef]
    rules: list[InsightRuleState]
    insights: list[Insight]
    notes: list[str]


class InsightRuleWrite(BaseModel):
    model_config = {"extra": "forbid"}

    enabled: bool
    change_percent: Decimal | None = Field(default=None, gt=0, le=1000)
    min_sample: int | None = Field(default=None, ge=1, le=100000)

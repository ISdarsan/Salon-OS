"""Request/response models for Phase 7 (inventory). Quantities cross the API as decimal strings; unknown fields are rejected."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.catalogue import WriteModel

Qty = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Cost = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Unit = Literal["g", "kg", "ml", "l", "piece", "kit"]
BaseUnit = Literal["g", "ml", "piece", "kit"]
Trigger = Literal["appointment_completed", "invoice_issued", "manual_only"]
Posting = Literal["manual", "on_invoice", "on_full_payment"]

MovementType = Literal[
    "opening",
    "inward",
    "outward",
    "consumption",
    "wastage",
    "damage",
    "expiry_writeoff",
    "adjustment",
    "transfer_out",
    "transfer_in",
    "sale",
    "reversal",
]
# What a person may record directly through the stock-entry endpoint (the others have their own workflows).
DirectType = Literal["opening", "outward", "wastage", "damage", "expiry_writeoff", "adjustment"]


# --------------------------------------------------------------------------- settings
class SettingsWrite(WriteModel):
    consumption_trigger: Trigger | None = None
    retail_stock_posting: Posting | None = None
    overuse_tolerance_percent: (
        Annotated[Decimal, Field(ge=0, le=1000, max_digits=5, decimal_places=2)] | None
    ) = None
    expiry_alert_days: Annotated[int, Field(ge=0, le=3650)] | None = None
    kits_may_be_partial: bool | None = None
    clear: list[
        Literal[
            "consumption_trigger",
            "retail_stock_posting",
            "overuse_tolerance_percent",
            "expiry_alert_days",
            "kits_may_be_partial",
        ]
    ] = Field(default_factory=list)


class SettingsRead(BaseModel):
    consumption_trigger: Trigger | None
    # The trigger the pending-consumption queue actually uses. When the owner has not decided, the documented
    # recommended default applies and `consumption_trigger_is_default` is true.
    effective_consumption_trigger: Trigger
    consumption_trigger_is_default: bool
    retail_stock_posting: Posting | None
    overuse_tolerance_percent: Decimal | None
    expiry_alert_days: int | None
    kits_may_be_partial: bool | None


# --------------------------------------------------------------------------- suppliers and product facts
class SupplierWrite(WriteModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    contact_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None
    ) = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] | None = None
    address: Note | None = None
    notes: Note | None = None
    status: Literal["active", "inactive"] = "active"


class SupplierUpdate(WriteModel):
    name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None
    contact_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None
    ) = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] | None = None
    address: Note | None = None
    notes: Note | None = None
    status: Literal["active", "inactive"] | None = None


class SupplierRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    contact_name: str | None
    phone: str | None
    email: str | None
    address: str | None
    notes: str | None
    status: str


class ProfileWrite(WriteModel):
    category: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    tracks_expiry: bool | None = None
    default_supplier_id: uuid.UUID | None = None
    retail_price: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)] | None = None
    notes: Note | None = None
    clear: list[Literal["category", "default_supplier_id", "retail_price", "notes"]] = Field(
        default_factory=list
    )


class ProfileRead(BaseModel):
    product_id: uuid.UUID
    category: str | None
    tracks_expiry: bool
    default_supplier_id: uuid.UUID | None
    retail_price: Decimal | None
    notes: str | None


class BranchSettingWrite(WriteModel):
    is_available: bool | None = None
    min_stock: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)] | None = None
    clear_min_stock: bool = False


class BranchSettingRead(BaseModel):
    branch_id: uuid.UUID
    product_id: uuid.UUID
    is_available: bool
    min_stock: Decimal | None


# --------------------------------------------------------------------------- ledger
class BatchIn(WriteModel):
    batch_code: Short | None = None
    expiry_date: date | None = None

    @model_validator(mode="after")
    def _something(self) -> "BatchIn":
        if self.batch_code is None and self.expiry_date is None:
            raise ValueError("A batch needs a batch code or an expiry date.")
        return self


class EntryLine(WriteModel):
    product_id: uuid.UUID
    quantity: Qty
    unit: Unit
    batch_id: uuid.UUID | None = None
    batch: BatchIn | None = None  # create/reuse a batch (inward, opening)

    @model_validator(mode="after")
    def _one_batch(self) -> "EntryLine":
        if self.batch_id is not None and self.batch is not None:
            raise ValueError("Give an existing batch or a new batch, not both.")
        return self


class StockEntry(WriteModel):
    movement_type: DirectType
    # adjustments need a direction; every other type has a fixed sign
    direction: Literal["increase", "decrease"] | None = None
    reason: Reason | None = None
    occurred_on: date | None = None
    lines: list[EntryLine] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _shape(self) -> "StockEntry":
        if self.movement_type == "adjustment" and self.direction is None:
            raise ValueError("An adjustment must say whether it increases or decreases stock.")
        if self.movement_type != "adjustment" and self.direction is not None:
            raise ValueError("Only an adjustment has a direction.")
        if self.movement_type != "opening" and self.reason is None:
            raise ValueError("A reason is required.")
        return self


class MovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    product_id: uuid.UUID
    batch_id: uuid.UUID | None
    movement_type: str
    quantity: Decimal
    unit: str
    entered_quantity: Decimal
    entered_unit: str
    reason: str | None
    reference_type: str | None
    reference_id: uuid.UUID | None
    reverses_movement_id: uuid.UUID | None
    actor_id: uuid.UUID
    actor_name: str | None = None
    occurred_at: datetime
    recorded_at: datetime
    product_name: str | None = None
    reversed: bool = False


class ReverseBody(WriteModel):
    reason: Reason


class ReviewBody(WriteModel):
    note: Reason


class LevelRead(BaseModel):
    branch_id: uuid.UUID | None  # None = summed over the branches the caller may see
    product_id: uuid.UUID
    product_name: str
    brand: str | None
    kind: str
    base_unit: str
    category: str | None
    quantity: Decimal
    min_stock: Decimal | None
    is_available: bool
    is_negative: bool
    is_low: bool
    tracks_expiry: bool
    expired_quantity: Decimal


class BatchRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    batch_code: str | None
    expiry_date: date | None
    remaining: Decimal
    base_unit: str
    status: Literal["no_expiry", "ok", "expiring_soon", "expired"]
    days_to_expiry: int | None


class ProductStockRead(BaseModel):
    product_id: uuid.UUID
    name: str
    brand: str | None
    kind: str
    base_unit: str
    status: str
    sku: str | None
    barcode: str | None
    profile: ProfileRead | None
    levels: list[LevelRead]
    batches: list[BatchRead]


class DashboardBranch(BaseModel):
    branch_id: uuid.UUID
    branch_name: str
    products_with_stock: int
    low_stock: int
    negative_stock: int
    expired_batches: int
    total_products_tracked: int


class DashboardRead(BaseModel):
    branch_id: uuid.UUID | None
    products_tracked: int
    products_with_stock: int
    low_stock: list[LevelRead]
    negative_stock: list[LevelRead]
    expired_batches: list[BatchRead]
    expiring_soon: list[BatchRead]
    recent_movements: list[MovementRead]
    consumption_last_30_days: list[dict[str, Any]]
    receipts_last_30_days: dict[str, Any]
    pending_retail_postings: int
    branches: list[DashboardBranch]
    low_stock_threshold_note: str


# --------------------------------------------------------------------------- purchasing
class PoLineIn(WriteModel):
    product_id: uuid.UUID
    quantity: Qty
    unit: Unit
    unit_cost: Cost | None = None
    note: Note | None = None


class PurchaseOrderCreate(WriteModel):
    supplier_id: uuid.UUID
    reference: Short | None = None
    expected_on: date | None = None
    notes: Note | None = None
    place: bool = False  # create as ordered instead of draft
    lines: list[PoLineIn] = Field(min_length=1, max_length=100)


class PoLineRead(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    ordered_quantity: Decimal
    unit: str
    base_quantity: Decimal
    base_unit: str
    unit_cost: Decimal | None
    note: str | None
    received_base_quantity: Decimal
    outstanding_base_quantity: Decimal


class PurchaseOrderRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str | None
    reference: str | None
    status: str
    fulfilment: Literal["none", "partial", "complete", "over"]
    ordered_on: date | None
    expected_on: date | None
    notes: str | None
    created_by: uuid.UUID
    created_at: datetime
    cancelled_at: datetime | None
    cancel_reason: str | None
    lines: list[PoLineRead]


class ReceiptLineIn(WriteModel):
    purchase_order_line_id: uuid.UUID | None = None
    product_id: uuid.UUID | None = None
    quantity: Qty
    unit: Unit
    unit_cost: Cost | None = None
    batch: BatchIn | None = None

    @model_validator(mode="after")
    def _target(self) -> "ReceiptLineIn":
        if self.purchase_order_line_id is None and self.product_id is None:
            raise ValueError("Name the purchase order line or the product received.")
        return self


class ReceiptCreate(WriteModel):
    purchase_order_id: uuid.UUID | None = None
    supplier_id: uuid.UUID | None = None
    reference: Short | None = None  # supplier invoice / delivery note number
    received_on: date
    notes: Note | None = None
    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=100)


class ReceiptLineRead(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    quantity: Decimal
    unit: str
    base_quantity: Decimal
    unit_cost: Decimal | None
    batch_id: uuid.UUID | None
    movement_id: uuid.UUID


class ReceiptRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    purchase_order_id: uuid.UUID | None
    supplier_id: uuid.UUID | None
    reference: str | None
    received_on: date
    received_by: uuid.UUID
    notes: str | None
    created_at: datetime
    lines: list[ReceiptLineRead]


class CancelBody(WriteModel):
    reason: Reason


# --------------------------------------------------------------------------- transfers
class TransferLineIn(WriteModel):
    product_id: uuid.UUID
    quantity: Qty
    unit: Unit
    batch_id: uuid.UUID | None = None


class TransferCreate(WriteModel):
    to_branch_id: uuid.UUID
    notes: Note | None = None
    lines: list[TransferLineIn] = Field(min_length=1, max_length=100)


class DispatchLine(WriteModel):
    line_id: uuid.UUID
    quantity: Qty  # base unit of the product; at most the requested quantity


class DispatchBody(WriteModel):
    lines: list[DispatchLine] = Field(default_factory=list, max_length=100)


class ReceiveLine(WriteModel):
    line_id: uuid.UUID
    received_quantity: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]


class ReceiveBody(WriteModel):
    lines: list[ReceiveLine] = Field(min_length=1, max_length=100)
    note: Note | None = None


class TransferLineRead(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    base_unit: str
    batch_id: uuid.UUID | None
    quantity: Decimal
    dispatched_quantity: Decimal | None
    received_quantity: Decimal | None
    shortfall: Decimal | None
    in_transit: Decimal


class TransferRead(BaseModel):
    id: uuid.UUID
    from_branch_id: uuid.UUID
    to_branch_id: uuid.UUID
    from_branch_name: str | None = None
    to_branch_name: str | None = None
    status: str
    notes: str | None
    requested_by: uuid.UUID
    requested_at: datetime
    dispatched_at: datetime | None
    received_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    has_discrepancy: bool
    lines: list[TransferLineRead]


# --------------------------------------------------------------------------- service consumption
class ComponentRead(BaseModel):
    mapping_id: uuid.UUID
    product_id: uuid.UUID | None
    product_group_id: uuid.UUID | None
    component_name: str
    quantity_mode: str
    quantity: Decimal | None
    quantity_min: Decimal | None
    quantity_max: Decimal | None
    unit: str | None
    needs_entry: bool
    source_text: str | None
    options: list[
        dict[str, Any]
    ]  # products the staff may pick for a group, with the branch's current stock


class ConsumptionPreview(BaseModel):
    branch_id: uuid.UUID
    service_id: uuid.UUID
    service_name: str
    variant_id: uuid.UUID | None
    variant_label: str | None
    appointment_service_id: uuid.UUID | None
    invoice_line_id: uuid.UUID | None
    staff_id: uuid.UUID | None
    service_date: date
    already_confirmed: bool
    components: list[ComponentRead]
    message: str | None


class ConsumptionEntry(WriteModel):
    mapping_id: uuid.UUID
    product_id: uuid.UUID | None = (
        None  # required when the mapping names a group of acceptable products
    )
    quantity: Qty | None = None
    unit: Unit | None = None
    skip: bool = False
    note: Note | None = None

    @model_validator(mode="after")
    def _skip_needs_note(self) -> "ConsumptionEntry":
        if self.skip and not self.note:
            raise ValueError("Say why this component was not used.")
        if self.skip and self.quantity is not None:
            raise ValueError("A skipped component has no quantity.")
        if (self.quantity is None) != (self.unit is None):
            raise ValueError("Give both quantity and unit, or neither.")
        return self


class ConsumptionConfirm(WriteModel):
    appointment_service_id: uuid.UUID | None = None
    invoice_line_id: uuid.UUID | None = None
    entries: list[ConsumptionEntry] = Field(default_factory=list, max_length=50)
    note: Note | None = None

    @model_validator(mode="after")
    def _one_target(self) -> "ConsumptionConfirm":
        if (self.appointment_service_id is None) == (self.invoice_line_id is None):
            raise ValueError("Name exactly one appointment service or invoice line.")
        return self


class ConsumptionLineRead(BaseModel):
    id: uuid.UUID
    mapping_id: uuid.UUID | None
    product_id: uuid.UUID
    product_name: str
    quantity: Decimal
    unit: str
    quantity_source: str
    movement_id: uuid.UUID
    flag: str | None = None


class ConsumptionRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    appointment_id: uuid.UUID | None
    appointment_service_id: uuid.UUID | None
    invoice_id: uuid.UUID | None
    invoice_line_id: uuid.UUID | None
    service_id: uuid.UUID
    service_name: str
    staff_id: uuid.UUID | None
    status: str
    trigger_policy: str | None
    note: str | None
    confirmed_by: uuid.UUID
    confirmed_by_name: str | None
    confirmed_at: datetime
    reversed_at: datetime | None
    reverse_reason: str | None
    review_status: str
    review_reason: str | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_note: str | None
    lines: list[ConsumptionLineRead]
    warnings: list[str]


class PendingConsumption(BaseModel):
    appointment_service_id: uuid.UUID | None
    invoice_line_id: uuid.UUID | None
    service_id: uuid.UUID
    service_name: str
    variant_label: str | None
    service_date: date
    staff_name: str | None
    reference: str
    has_approved_mapping: bool


# --------------------------------------------------------------------------- retail posting
class RetailProductRead(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    base_unit: str
    retail_price: Decimal | None


class PostingLineRead(BaseModel):
    invoice_line_id: uuid.UUID
    product_id: uuid.UUID | None
    description: str
    status: Literal["posted", "reversed", "pending", "unlinked", "pack_size_missing"]
    quantity: Decimal | None


class PostingResult(BaseModel):
    invoice_id: uuid.UUID
    rule: Posting | None
    lines: list[PostingLineRead]


# --------------------------------------------------------------------------- import
class ImportMapping(WriteModel):
    sheet: str | None = None
    header_row: int = Field(default=1, ge=1, le=1000)
    name_column: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    quantity_column: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    unit_column: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = None
    code_column: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = None
    first_data_row: int | None = Field(default=None, ge=1, le=100000)
    last_data_row: int | None = Field(default=None, ge=1, le=100000)
    # The source sheets have no unit column. Unless a unit column is mapped, rows are excluded unless the person
    # previewing explicitly confirms that every quantity is in the matched product's own base unit.
    assume_product_base_unit: bool = False


class ImportApprove(WriteModel):
    as_of_date: date
    note: Reason


class ImportBatchRead(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    source_filename: str
    sheet_name: str | None
    status: str
    summary: dict[str, Any]
    as_of_date: date | None
    created_at: datetime
    approved_at: datetime | None
    result: dict[str, Any] | None


class ImportPreviewRead(BaseModel):
    batch: ImportBatchRead
    clean_rows: list[dict[str, Any]]
    excluded_rows: list[dict[str, Any]]

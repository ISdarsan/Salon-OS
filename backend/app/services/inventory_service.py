"""Inventory: settings, suppliers, product facts, the append-only stock ledger, reads, purchasing and transfers.

Rules that every function here keeps (docs/architecture/PHASE7_DESIGN.md):
  * Stock changes only by appending to `stock_movements`; a mistake is corrected by a new reversal/adjustment row.
    `stock_levels` is maintained by a database trigger, so it always equals the ledger sum, even under concurrency.
  * Negative stock is allowed and flagged. Nothing is blocked because stock "would go below zero".
  * Quantities are stored in the product's base unit; entered units are converted explicitly (inventory_units).
  * Unknown policy values stay NULL (inventory_settings); nothing is defaulted that the owner has not decided.
  * Every stock-changing request carries an idempotency key; a retry returns the original result.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import (
    Branch,
    BranchStockSetting,
    GoodsReceipt,
    GoodsReceiptLine,
    InventorySettings,
    Product,
    ProductInventoryProfile,
    PurchaseOrder,
    PurchaseOrderLine,
    StockBatch,
    StockLevel,
    StockMovement,
    StockTransfer,
    StockTransferLine,
    Supplier,
)
from app.schemas.inventory import (
    BatchRead,
    BranchSettingRead,
    BranchSettingWrite,
    DashboardBranch,
    DashboardRead,
    EntryLine,
    LevelRead,
    MovementRead,
    PoLineRead,
    ProductStockRead,
    ProfileRead,
    ProfileWrite,
    PurchaseOrderCreate,
    PurchaseOrderRead,
    ReceiptCreate,
    ReceiptLineRead,
    ReceiptRead,
    SettingsRead,
    SettingsWrite,
    StockEntry,
    SupplierUpdate,
    SupplierWrite,
    TransferCreate,
    TransferLineRead,
    TransferRead,
)
from app.services.audit_service import record_audit_event
from app.services.business_date import current_business_date
from app.services.inventory_units import UnitError, to_base

# Documented recommended default for P7-01 while the owner has not decided: usage is confirmed by an authorized
# person after the service is completed. It only decides which services appear in the "to confirm" queue.
RECOMMENDED_TRIGGER = "appointment_completed"
DAYS_RECENT = 30
NON_REVERSIBLE_REFERENCES = {"service_consumption", "invoice", "transfer"}


class IdempotencyKeyReusedError(ConflictError):
    code = "idempotency_key_reused"
    message = "That idempotency key was already used for a different request."


class StockError(UnprocessableError):
    code = "stock_request_invalid"
    message = "The stock request is not valid."


# --------------------------------------------------------------------------- small helpers
def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    return datetime.now(UTC).date()


def stable_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def require(
    ctx: AuthContext, permission: str, org: uuid.UUID, branch_id: uuid.UUID | None = None
) -> None:
    if not ctx.has_permission(permission, org, branch_id):
        raise ForbiddenError()


def get_branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    branch = session.scalars(
        select(Branch).where(Branch.organization_id == org, Branch.id == branch_id)
    ).first()
    if branch is None:
        raise NotFoundError()
    return branch


def names(
    session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    wanted = sorted({i for i in ids if i is not None}, key=str)
    if not wanted:
        return {}
    rows = session.execute(
        text("SELECT id, full_name FROM salonos_private.inventory_profile_names(:o, :ids)"),
        {"o": org, "ids": wanted},
    ).all()
    return {r[0]: r[1] for r in rows}


@dataclass(frozen=True)
class ProductFacts:
    id: uuid.UUID
    name: str
    base_unit: str
    kind: str
    status: str
    pack_size: Decimal | None


def product_facts(session: Session, org: uuid.UUID, product_id: uuid.UUID) -> ProductFacts:
    """The product's unit facts. Falls back to a narrow definer function for billers who cannot read the catalogue."""
    product = session.scalars(
        select(Product).where(Product.organization_id == org, Product.id == product_id)
    ).first()
    if product is not None:
        return ProductFacts(
            product.id,
            product.name,
            product.base_unit,
            product.kind,
            product.status,
            product.pack_size,
        )
    row = session.execute(
        text(
            "SELECT base_unit, pack_size, kind, status FROM salonos_private.product_stock_info(:o, :p)"
        ),
        {"o": org, "p": product_id},
    ).first()
    if row is None:
        raise NotFoundError()
    return ProductFacts(product_id, "", row[0], row[2], row[3], row[1])


def _usable(facts: ProductFacts) -> None:
    if facts.status == "archived":
        raise StockError(f"{facts.name or 'This product'} is archived and cannot take stock.")


# --------------------------------------------------------------------------- settings
def settings_row(session: Session, org: uuid.UUID) -> InventorySettings | None:
    return session.get(InventorySettings, org)


def read_settings(session: Session, org: uuid.UUID) -> SettingsRead:
    row = settings_row(session, org)
    trigger = row.consumption_trigger if row else None
    return SettingsRead(
        consumption_trigger=trigger,
        effective_consumption_trigger=trigger or RECOMMENDED_TRIGGER,
        consumption_trigger_is_default=trigger is None,
        retail_stock_posting=row.retail_stock_posting if row else None,
        overuse_tolerance_percent=row.overuse_tolerance_percent if row else None,
        expiry_alert_days=row.expiry_alert_days if row else None,
        kits_may_be_partial=row.kits_may_be_partial if row else None,
    )


def write_settings(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: SettingsWrite
) -> SettingsRead:
    require(ctx, Perm.INVENTORY_CONFIGURE, org, None)
    before = read_settings(session, org).model_dump(mode="json")
    row = settings_row(session, org)
    if row is None:
        row = InventorySettings(organization_id=org)
        session.add(row)
    for field in (
        "consumption_trigger",
        "retail_stock_posting",
        "overuse_tolerance_percent",
        "expiry_alert_days",
        "kits_may_be_partial",
    ):
        value = getattr(body, field)
        if value is not None:
            setattr(row, field, value)
    for field in body.clear:
        setattr(row, field, None)
    row.updated_by = ctx.profile_id
    session.flush()
    session.refresh(row)
    after = read_settings(session, org)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="inventory.settings_changed",
        resource_type="inventory_settings",
        resource_id=org,
        organization_id=org,
        metadata={"before": before, "after": after.model_dump(mode="json")},
    )
    return after


# --------------------------------------------------------------------------- suppliers
def create_supplier(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: SupplierWrite
) -> Supplier:
    require(ctx, Perm.INVENTORY_SUPPLIER_MANAGE, org, None)
    supplier = Supplier(
        id=uuid.uuid4(), organization_id=org, created_by=ctx.profile_id, **body.model_dump()
    )
    try:
        with session.begin_nested():
            session.add(supplier)
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("A supplier with this name already exists.") from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="supplier.created",
        resource_type="supplier",
        resource_id=supplier.id,
        organization_id=org,
        metadata={"name": supplier.name},
    )
    return supplier


def update_supplier(
    session: Session, ctx: AuthContext, org: uuid.UUID, supplier_id: uuid.UUID, body: SupplierUpdate
) -> Supplier:
    require(ctx, Perm.INVENTORY_SUPPLIER_MANAGE, org, None)
    supplier = get_supplier(session, org, supplier_id)
    changes = body.model_dump(exclude_unset=True)
    try:
        with session.begin_nested():
            for field, value in changes.items():
                setattr(supplier, field, value)
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("A supplier with this name already exists.") from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="supplier.updated",
        resource_type="supplier",
        resource_id=supplier.id,
        organization_id=org,
        metadata={"fields": sorted(changes)},
    )
    return supplier


def get_supplier(session: Session, org: uuid.UUID, supplier_id: uuid.UUID) -> Supplier:
    supplier = session.scalars(
        select(Supplier).where(Supplier.organization_id == org, Supplier.id == supplier_id)
    ).first()
    if supplier is None:
        raise NotFoundError()
    return supplier


def list_suppliers(
    session: Session, org: uuid.UUID, q: str | None, status: str | None, limit: int, offset: int
) -> tuple[list[Supplier], int]:
    query = select(Supplier).where(Supplier.organization_id == org)
    if q:
        query = query.where(Supplier.name.ilike(f"%{q.strip()}%"))
    if status:
        query = query.where(Supplier.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(func.lower(Supplier.name)).limit(limit).offset(offset)
    ).all()
    return list(rows), int(total)


# --------------------------------------------------------------------------- product facts
def _profile_read(row: ProductInventoryProfile | None, product_id: uuid.UUID) -> ProfileRead:
    return ProfileRead(
        product_id=product_id,
        category=row.category if row else None,
        tracks_expiry=bool(row and row.tracks_expiry),
        default_supplier_id=row.default_supplier_id if row else None,
        retail_price=row.retail_price if row else None,
        notes=row.notes if row else None,
    )


def get_profile(session: Session, org: uuid.UUID, product_id: uuid.UUID) -> ProfileRead:
    facts = product_facts(session, org, product_id)
    row = session.get(ProductInventoryProfile, product_id)
    return _profile_read(row if row and row.organization_id == org else None, facts.id)


def put_profile(
    session: Session, ctx: AuthContext, org: uuid.UUID, product_id: uuid.UUID, body: ProfileWrite
) -> ProfileRead:
    require(ctx, Perm.INVENTORY_PRODUCT_MANAGE, org, None)
    facts = product_facts(session, org, product_id)
    if body.retail_price is not None and facts.kind != "retail":
        raise StockError("Only a retail product can have a retail price.")
    if body.default_supplier_id is not None:
        get_supplier(session, org, body.default_supplier_id)
    row = session.get(ProductInventoryProfile, product_id)
    if row is None:
        row = ProductInventoryProfile(organization_id=org, product_id=product_id)
        session.add(row)
    for field in ("category", "tracks_expiry", "default_supplier_id", "retail_price", "notes"):
        value = getattr(body, field)
        if value is not None:
            setattr(row, field, value)
    for field in body.clear:
        setattr(row, field, None)
    row.updated_by = ctx.profile_id
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="inventory.product_profile_changed",
        resource_type="product",
        resource_id=product_id,
        organization_id=org,
        metadata={"fields": sorted(body.model_fields_set)},
    )
    return _profile_read(row, product_id)


def put_branch_setting(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    product_id: uuid.UUID,
    body: BranchSettingWrite,
) -> BranchSettingRead:
    require(ctx, Perm.INVENTORY_PRODUCT_MANAGE, org, branch_id)
    get_branch(session, org, branch_id)
    product_facts(session, org, product_id)
    row = session.get(BranchStockSetting, (branch_id, product_id))
    if row is None:
        row = BranchStockSetting(organization_id=org, branch_id=branch_id, product_id=product_id)
        session.add(row)
    if body.is_available is not None:
        row.is_available = body.is_available
    if body.min_stock is not None:
        row.min_stock = body.min_stock
    if body.clear_min_stock:
        row.min_stock = None
    row.updated_by = ctx.profile_id
    session.flush()
    session.refresh(row)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="inventory.branch_setting_changed",
        resource_type="product",
        resource_id=product_id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "is_available": row.is_available,
            "min_stock": str(row.min_stock) if row.min_stock is not None else None,
        },
    )
    return BranchSettingRead(
        branch_id=branch_id,
        product_id=product_id,
        is_available=row.is_available,
        min_stock=row.min_stock,
    )


# --------------------------------------------------------------------------- ledger core
def _occurred(on: date | None, today: date | None = None) -> datetime:
    """`today` is the branch's business date (so a person entering "today" at 00:15 in India is not "in the future")."""
    if on is None:
        return _now()
    if on > (today or _today()):
        raise StockError("The date cannot be in the future.")
    return datetime.combine(on, time(12, 0), tzinfo=UTC)


def get_or_create_batch(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    product_id: uuid.UUID,
    code: str | None,
    expiry: date | None,
) -> StockBatch:
    found = session.scalars(
        select(StockBatch).where(
            StockBatch.organization_id == org,
            StockBatch.branch_id == branch_id,
            StockBatch.product_id == product_id,
            func.coalesce(StockBatch.batch_code, "") == (code or ""),
            func.coalesce(StockBatch.expiry_date, date(1, 1, 1)) == (expiry or date(1, 1, 1)),
        )
    ).first()
    if found is not None:
        return found
    batch = StockBatch(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        product_id=product_id,
        batch_code=code,
        expiry_date=expiry,
        created_by=ctx.profile_id,
    )
    session.add(batch)
    session.flush()
    return batch


def existing_batch(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    product_id: uuid.UUID,
    batch_id: uuid.UUID,
) -> StockBatch:
    batch = session.scalars(
        select(StockBatch).where(
            StockBatch.organization_id == org,
            StockBatch.id == batch_id,
            StockBatch.branch_id == branch_id,
            StockBatch.product_id == product_id,
        )
    ).first()
    if batch is None:
        raise StockError("That batch does not belong to this product at this branch.")
    return batch


def add_movement(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    facts: ProductFacts,
    *,
    movement_type: str,
    base_quantity: Decimal,
    entered_quantity: Decimal,
    entered_unit: str,
    key: str,
    line_no: int,
    request_hash: str,
    reason: str | None = None,
    batch_id: uuid.UUID | None = None,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    reverses: uuid.UUID | None = None,
    occurred_at: datetime | None = None,
) -> StockMovement:
    """Append one ledger row. The trigger updates the aggregate; nothing else is written here."""
    movement = StockMovement(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        product_id=facts.id,
        batch_id=batch_id,
        movement_type=movement_type,
        quantity=base_quantity,
        unit=facts.base_unit,
        entered_quantity=entered_quantity,
        entered_unit=entered_unit,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
        reverses_movement_id=reverses,
        actor_id=ctx.profile_id,
        occurred_at=occurred_at or _now(),
        recorded_at=_now(),
        idempotency_key=key,
        line_no=line_no,
        request_hash=request_hash,
    )
    session.add(movement)
    session.flush()
    return movement


def _movements_by_key(session: Session, org: uuid.UUID, key: str) -> list[StockMovement]:
    return list(
        session.scalars(
            select(StockMovement)
            .where(StockMovement.organization_id == org, StockMovement.idempotency_key == key)
            .order_by(StockMovement.line_no)
        )
    )


def movement_reads(
    session: Session, org: uuid.UUID, movements: list[StockMovement]
) -> list[MovementRead]:
    if not movements:
        return []
    actors = names(session, org, [m.actor_id for m in movements])
    products = {
        p.id: p.name
        for p in session.scalars(
            select(Product).where(Product.id.in_({m.product_id for m in movements}))
        )
    }
    reversed_ids = set(
        session.scalars(
            select(StockMovement.reverses_movement_id).where(
                StockMovement.reverses_movement_id.in_([m.id for m in movements])
            )
        )
    )
    out = []
    for m in movements:
        read = MovementRead.model_validate(m)
        read.actor_name = actors.get(m.actor_id)
        read.product_name = products.get(m.product_id)
        read.reversed = m.id in reversed_ids
        out.append(read)
    return out


def _translate(exc: DBAPIError) -> Exception:
    code = getattr(exc.orig, "sqlstate", None)
    message = str(getattr(getattr(exc.orig, "diag", None), "message_primary", "") or "")
    if code == "42501":
        return ForbiddenError()
    if code == "23514":
        safe = {
            "the stock ledger is append-only; record a reversal or an adjustment": (
                "The stock ledger cannot be edited; record a reversal or an adjustment."
            ),
            "a reversal must exactly cancel the original movement": (
                "A reversal must exactly cancel the original movement."
            ),
        }
        return ConflictError(safe.get(message, "The change breaks a stock rule."))
    if code == "23505":
        return ConflictError("That change was already recorded.")
    return ConflictError("The stock change could not be saved.")


def record_entry(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: StockEntry,
    key: str,
) -> tuple[list[MovementRead], bool]:
    """Opening stock, outward, wastage, damage, expiry write-off and signed adjustments."""
    allowed = ctx.has_permission(Perm.INVENTORY_ADJUST, org, branch_id) or (
        body.movement_type == "opening"
        and ctx.has_permission(Perm.INVENTORY_IMPORT_APPROVE, org, branch_id)
    )
    if not allowed:
        raise ForbiddenError()
    get_branch(session, org, branch_id)
    request_hash = stable_hash({"branch": str(branch_id), "body": body.model_dump(mode="json")})
    prior = _movements_by_key(session, org, key)
    if prior:
        if prior[0].request_hash != request_hash:
            raise IdempotencyKeyReusedError()
        return movement_reads(session, org, prior), False
    settings = settings_row(session, org)
    partial = settings.kits_may_be_partial if settings else None
    occurred = _occurred(body.occurred_on, current_business_date(session, org, branch_id))
    sign = {
        "opening": 1,
        "outward": -1,
        "wastage": -1,
        "damage": -1,
        "expiry_writeoff": -1,
        "adjustment": 1 if body.direction == "increase" else -1,
    }[body.movement_type]
    created: list[StockMovement] = []
    try:
        with session.begin_nested():
            for number, line in enumerate(body.lines, start=1):
                facts = product_facts(session, org, line.product_id)
                _usable(facts)
                base = to_base(
                    line.quantity, line.unit, facts.base_unit, kits_may_be_partial=partial
                )
                batch_id = _entry_batch(session, ctx, org, branch_id, facts, line, sign)
                created.append(
                    add_movement(
                        session,
                        ctx,
                        org,
                        branch_id,
                        facts,
                        movement_type=body.movement_type,
                        base_quantity=base * sign,
                        entered_quantity=line.quantity,
                        entered_unit=line.unit,
                        key=key,
                        line_no=number,
                        request_hash=request_hash,
                        reason=body.reason,
                        batch_id=batch_id,
                        occurred_at=occurred,
                    )
                )
    except IntegrityError:
        prior = _movements_by_key(session, org, key)
        if prior and prior[0].request_hash == request_hash:
            return movement_reads(session, org, prior), False
        raise ConflictError("The stock change could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action=f"stock.{body.movement_type}",
        resource_type="stock_movement",
        resource_id=created[0].id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "reason": body.reason,
            "lines": [
                {"product_id": str(m.product_id), "quantity": str(m.quantity), "unit": m.unit}
                for m in created
            ],
        },
    )
    return movement_reads(session, org, created), True


def _entry_batch(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    facts: ProductFacts,
    line: EntryLine,
    sign: int,
) -> uuid.UUID | None:
    if line.batch_id is not None:
        return existing_batch(session, org, branch_id, facts.id, line.batch_id).id
    if line.batch is not None:
        if sign < 0:
            raise StockError(
                "Name an existing batch to take stock out of; a new batch only adds stock."
            )
        return get_or_create_batch(
            session, ctx, org, branch_id, facts.id, line.batch.batch_code, line.batch.expiry_date
        ).id
    return None


def reverse_movement(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    movement_id: uuid.UUID,
    reason: str,
    key: str,
) -> tuple[MovementRead, bool]:
    original = session.scalars(
        select(StockMovement).where(
            StockMovement.organization_id == org, StockMovement.id == movement_id
        )
    ).first()
    if original is None:
        raise NotFoundError()
    require(ctx, Perm.INVENTORY_ADJUST, org, original.branch_id)
    request_hash = stable_hash({"reverse": str(movement_id), "reason": reason})
    prior = _movements_by_key(session, org, key)
    if prior:
        if prior[0].request_hash != request_hash:
            raise IdempotencyKeyReusedError()
        return movement_reads(session, org, prior)[0], False
    if original.movement_type == "reversal":
        raise StockError("A reversal cannot be reversed; record a new adjustment instead.")
    if original.reference_type in NON_REVERSIBLE_REFERENCES:
        raise StockError(
            "This movement belongs to a service consumption, retail sale or transfer; "
            "reverse that record instead."
        )
    facts = product_facts(session, org, original.product_id)
    try:
        with session.begin_nested():
            reversal = add_movement(
                session,
                ctx,
                org,
                original.branch_id,
                facts,
                movement_type="reversal",
                base_quantity=-original.quantity,
                entered_quantity=original.entered_quantity,
                entered_unit=original.entered_unit,
                key=key,
                line_no=1,
                request_hash=request_hash,
                reason=reason,
                batch_id=original.batch_id,
                reference_type=original.reference_type,
                reference_id=original.reference_id,
                reverses=original.id,
            )
    except IntegrityError as exc:
        again = _movements_by_key(session, org, key)
        if again and again[0].request_hash == request_hash:
            return movement_reads(session, org, again)[0], False
        raise ConflictError("This movement was already reversed.") from exc
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="stock.reversal",
        resource_type="stock_movement",
        resource_id=reversal.id,
        organization_id=org,
        branch_id=original.branch_id,
        metadata={
            "reverses": str(original.id),
            "reason": reason,
            "quantity": str(reversal.quantity),
        },
    )
    return movement_reads(session, org, [reversal])[0], True


# --------------------------------------------------------------------------- reads: movements, levels, batches
def list_movements(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    product_id: uuid.UUID | None,
    movement_type: str | None,
    date_from: date | None,
    date_to: date | None,
    limit: int,
    offset: int,
) -> tuple[list[MovementRead], int]:
    query = select(StockMovement).where(StockMovement.organization_id == org)
    if branch_id:
        query = query.where(StockMovement.branch_id == branch_id)
    if product_id:
        query = query.where(StockMovement.product_id == product_id)
    if movement_type:
        query = query.where(StockMovement.movement_type == movement_type)
    if date_from:
        query = query.where(
            StockMovement.occurred_at >= datetime.combine(date_from, time.min, tzinfo=UTC)
        )
    if date_to:
        query = query.where(
            StockMovement.occurred_at
            < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        session.scalars(
            query.order_by(StockMovement.occurred_at.desc(), StockMovement.recorded_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return movement_reads(session, org, rows), int(total)


def _batch_remaining(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID | None
) -> list[tuple[StockBatch, Decimal, str, str]]:
    remaining = (
        select(StockMovement.batch_id, func.sum(StockMovement.quantity).label("remaining"))
        .where(StockMovement.organization_id == org, StockMovement.batch_id.is_not(None))
        .group_by(StockMovement.batch_id)
    )
    if branch_id:
        remaining = remaining.where(StockMovement.branch_id == branch_id)
    sub = remaining.subquery()
    rows = session.execute(
        select(StockBatch, sub.c.remaining, Product.name, Product.base_unit)
        .join(sub, sub.c.batch_id == StockBatch.id)
        .join(
            Product,
            (Product.id == StockBatch.product_id)
            & (Product.organization_id == StockBatch.organization_id),
        )
        .where(StockBatch.organization_id == org)
    ).all()
    return [(b, Decimal(r), n, u) for b, r, n, u in rows]


def _batch_status(
    expiry: date | None, alert_days: int | None, today: date
) -> tuple[str, int | None]:
    if expiry is None:
        return "no_expiry", None
    days = (expiry - today).days
    if days < 0:
        return "expired", days
    if alert_days is not None and days <= alert_days:
        return "expiring_soon", days
    return "ok", days


def list_batches(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    product_id: uuid.UUID | None = None,
    status: str | None = None,
    include_empty: bool = False,
) -> list[BatchRead]:
    settings = settings_row(session, org)
    alert = settings.expiry_alert_days if settings else None
    today = _today()
    out: list[BatchRead] = []
    for batch, remaining, name, unit in _batch_remaining(session, org, branch_id):
        if product_id and batch.product_id != product_id:
            continue
        if remaining <= 0 and not include_empty:
            continue
        state, days = _batch_status(batch.expiry_date, alert, today)
        if status and state != status:
            continue
        out.append(
            BatchRead(
                id=batch.id,
                branch_id=batch.branch_id,
                product_id=batch.product_id,
                product_name=name,
                batch_code=batch.batch_code,
                expiry_date=batch.expiry_date,
                remaining=remaining,
                base_unit=unit,
                status=state,
                days_to_expiry=days,
            )
        )
    out.sort(key=lambda b: (b.expiry_date is None, b.expiry_date or date.max, b.product_name))
    return out


def _expired_by_product(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID | None
) -> dict[uuid.UUID, Decimal]:
    totals: dict[uuid.UUID, Decimal] = {}
    for batch in list_batches(session, org, branch_id=branch_id, status="expired"):
        totals[batch.product_id] = totals.get(batch.product_id, Decimal(0)) + batch.remaining
    return totals


def _is_low(quantity: Decimal, minimum: Decimal | None) -> bool:
    return minimum is not None and 0 <= quantity <= minimum


def list_levels(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    q: str | None = None,
    kind: str | None = None,
    state: str | None = None,
    include_zero: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[LevelRead], int]:
    """Products with their stock. branch_id None = the sum over the branches the caller may see."""
    qty = select(StockLevel.product_id, func.sum(StockLevel.quantity).label("qty")).where(
        StockLevel.organization_id == org
    )
    if branch_id:
        qty = qty.where(StockLevel.branch_id == branch_id)
    qsub = qty.group_by(StockLevel.product_id).subquery()
    query = (
        select(
            Product,
            ProductInventoryProfile,
            func.coalesce(qsub.c.qty, 0),
            BranchStockSetting,
        )
        .outerjoin(qsub, qsub.c.product_id == Product.id)
        .outerjoin(ProductInventoryProfile, ProductInventoryProfile.product_id == Product.id)
        .outerjoin(
            BranchStockSetting,
            (BranchStockSetting.product_id == Product.id)
            & (BranchStockSetting.branch_id == (branch_id or uuid.UUID(int=0))),
        )
        .where(Product.organization_id == org, Product.status != "archived")
    )
    if q:
        like = f"%{q.strip()}%"
        query = query.where(
            Product.name.ilike(like)
            | Product.brand.ilike(like)
            | Product.sku.ilike(like)
            | Product.barcode.ilike(like)
        )
    if kind:
        query = query.where(Product.kind == kind)
    if not include_zero:
        query = query.where(func.coalesce(qsub.c.qty, 0) != 0)
    if state == "negative":
        query = query.where(func.coalesce(qsub.c.qty, 0) < 0)
    rows = session.execute(query.order_by(func.lower(Product.name))).all()
    expired = _expired_by_product(session, org, branch_id)
    out: list[LevelRead] = []
    for product, profile, quantity, setting in rows:
        quantity = Decimal(quantity).quantize(Decimal("0.001"))
        minimum = setting.min_stock if setting else None
        low = _is_low(quantity, minimum)
        if state == "low" and not low:
            continue
        out.append(
            LevelRead(
                branch_id=branch_id,
                product_id=product.id,
                product_name=product.name,
                brand=product.brand,
                kind=product.kind,
                base_unit=product.base_unit,
                category=profile.category if profile else None,
                quantity=quantity,
                min_stock=minimum,
                is_available=setting.is_available if setting else True,
                is_negative=quantity < 0,
                is_low=low,
                tracks_expiry=bool(profile and profile.tracks_expiry),
                expired_quantity=expired.get(product.id, Decimal(0)),
            )
        )
    total = len(out)
    return out[offset : offset + limit], total


def product_stock(
    session: Session, ctx: AuthContext, org: uuid.UUID, product_id: uuid.UUID
) -> ProductStockRead:
    product = session.scalars(
        select(Product).where(Product.organization_id == org, Product.id == product_id)
    ).first()
    if product is None:
        raise NotFoundError()
    profile = session.get(ProductInventoryProfile, product_id)
    branches = list(session.scalars(select(Branch).where(Branch.organization_id == org)))
    levels: list[LevelRead] = []
    for branch in branches:
        if not (
            ctx.has_permission(Perm.INVENTORY_READ, org, branch.id)
            or ctx.has_permission(Perm.INVENTORY_REPORT, org, branch.id)
        ):
            continue
        rows, _ = list_levels(session, org, branch_id=branch.id, q=product.name, limit=500)
        levels.extend(r for r in rows if r.product_id == product_id)
    return ProductStockRead(
        product_id=product.id,
        name=product.name,
        brand=product.brand,
        kind=product.kind,
        base_unit=product.base_unit,
        status=product.status,
        sku=product.sku,
        barcode=product.barcode,
        profile=_profile_read(profile, product.id) if profile else None,
        levels=levels,
        batches=list_batches(session, org, branch_id=None, product_id=product_id),
    )


# --------------------------------------------------------------------------- dashboard
def dashboard(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID | None
) -> DashboardRead:
    if branch_id is not None:
        get_branch(session, org, branch_id)
    levels, _ = list_levels(session, org, branch_id=branch_id, limit=100000)
    held = [lv for lv in levels if lv.quantity != 0]
    since = _now() - timedelta(days=DAYS_RECENT)
    cons = session.execute(
        select(
            StockMovement.product_id,
            func.sum(-StockMovement.quantity),
            func.count(),
        )
        .where(
            StockMovement.organization_id == org,
            StockMovement.movement_type == "consumption",
            StockMovement.occurred_at >= since,
            *([StockMovement.branch_id == branch_id] if branch_id else []),
        )
        .group_by(StockMovement.product_id)
        .order_by(func.sum(-StockMovement.quantity).desc())
        .limit(10)
    ).all()
    product_names = {lv.product_id: (lv.product_name, lv.base_unit) for lv in levels}
    consumption = [
        {
            "product_id": str(pid),
            "product_name": product_names.get(pid, ("", ""))[0],
            "quantity": str(Decimal(q)),
            "unit": product_names.get(pid, ("", ""))[1],
            "movements": int(n),
        }
        for pid, q, n in cons
    ]
    receipts = session.execute(
        select(func.count(func.distinct(GoodsReceipt.id)), func.count(GoodsReceiptLine.id))
        .select_from(GoodsReceipt)
        .join(GoodsReceiptLine, GoodsReceiptLine.receipt_id == GoodsReceipt.id)
        .where(
            GoodsReceipt.organization_id == org,
            GoodsReceipt.created_at >= since,
            *([GoodsReceipt.branch_id == branch_id] if branch_id else []),
        )
    ).one()
    recent, _ = list_movements(
        session,
        ctx,
        org,
        branch_id=branch_id,
        product_id=None,
        movement_type=None,
        date_from=None,
        date_to=None,
        limit=10,
        offset=0,
    )
    pending = _pending_retail_count(session, org, branch_id)
    settings = settings_row(session, org)
    alert = settings.expiry_alert_days if settings else None
    soon = (
        list_batches(session, org, branch_id=branch_id, status="expiring_soon")
        if alert is not None
        else []
    )
    return DashboardRead(
        branch_id=branch_id,
        products_tracked=len(levels),
        products_with_stock=sum(1 for lv in held if lv.quantity > 0),
        low_stock=[lv for lv in levels if lv.is_low],
        negative_stock=[lv for lv in levels if lv.is_negative],
        expired_batches=list_batches(session, org, branch_id=branch_id, status="expired"),
        expiring_soon=soon,
        recent_movements=recent,
        consumption_last_30_days=consumption,
        receipts_last_30_days={"receipts": int(receipts[0]), "lines": int(receipts[1])},
        pending_retail_postings=pending,
        branches=_branch_comparison(session, org),
        low_stock_threshold_note=(
            "Minimum stock levels are set per branch and product by an authorized person; "
            "products without a minimum are never reported as low."
        ),
    )


def _pending_retail_count(session: Session, org: uuid.UUID, branch_id: uuid.UUID | None) -> int:
    row = session.execute(
        text(
            "SELECT count(*) FROM salonos.invoice_lines l JOIN salonos.invoices i ON i.id = l.invoice_id "
            "WHERE l.organization_id = :o AND l.line_type = 'product' AND l.product_id IS NOT NULL "
            "AND i.status = 'issued' AND (CAST(:b AS uuid) IS NULL OR l.branch_id = CAST(:b AS uuid)) "
            "AND NOT EXISTS (SELECT 1 FROM salonos.invoice_stock_postings p WHERE p.invoice_line_id = l.id)"
        ),
        {"o": org, "b": branch_id},
    ).scalar()
    return int(row or 0)


def _branch_comparison(session: Session, org: uuid.UUID) -> list[DashboardBranch]:
    out = []
    for branch in session.scalars(
        select(Branch).where(Branch.organization_id == org).order_by(Branch.name)
    ):
        levels, _ = list_levels(session, org, branch_id=branch.id, include_zero=False, limit=100000)
        # a branch the caller cannot see has no visible stock rows and is left out
        if (
            not levels
            and session.scalar(
                select(func.count())
                .select_from(StockLevel)
                .where(StockLevel.branch_id == branch.id)
            )
            == 0
        ):
            visible = False
        else:
            visible = True
        if not visible:
            continue
        out.append(
            DashboardBranch(
                branch_id=branch.id,
                branch_name=branch.name,
                products_with_stock=sum(1 for lv in levels if lv.quantity > 0),
                low_stock=sum(1 for lv in levels if lv.is_low),
                negative_stock=sum(1 for lv in levels if lv.is_negative),
                expired_batches=len(
                    list_batches(session, org, branch_id=branch.id, status="expired")
                ),
                total_products_tracked=len(levels),
            )
        )
    return out


def movement_summary(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    date_from: date,
    date_to: date,
) -> list[dict[str, Any]]:
    start = datetime.combine(date_from, time.min, tzinfo=UTC)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
    rows = session.execute(
        select(
            StockMovement.branch_id,
            StockMovement.product_id,
            Product.name,
            Product.base_unit,
            StockMovement.movement_type,
            func.sum(StockMovement.quantity),
            func.count(),
        )
        .join(Product, Product.id == StockMovement.product_id)
        .where(
            StockMovement.organization_id == org,
            StockMovement.occurred_at >= start,
            StockMovement.occurred_at < end,
            *([StockMovement.branch_id == branch_id] if branch_id else []),
        )
        .group_by(
            StockMovement.branch_id,
            StockMovement.product_id,
            Product.name,
            Product.base_unit,
            StockMovement.movement_type,
        )
        .order_by(Product.name, StockMovement.movement_type)
    ).all()
    return [
        {
            "branch_id": str(b),
            "product_id": str(p),
            "product_name": n,
            "unit": u,
            "movement_type": t,
            "quantity": str(Decimal(q)),
            "movements": int(c),
        }
        for b, p, n, u, t, q, c in rows
    ]


# --------------------------------------------------------------------------- purchasing
def _po_lines(
    session: Session, org: uuid.UUID, po_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[PoLineRead]]:
    if not po_ids:
        return {}
    lines = list(
        session.scalars(
            select(PurchaseOrderLine)
            .where(
                PurchaseOrderLine.organization_id == org,
                PurchaseOrderLine.purchase_order_id.in_(po_ids),
            )
            .order_by(PurchaseOrderLine.created_at, PurchaseOrderLine.id)
        )
    )
    line_ids = [ln.id for ln in lines]
    received: dict[uuid.UUID, Decimal] = {}
    if line_ids:
        rows = session.execute(
            select(
                GoodsReceiptLine.purchase_order_line_id, func.sum(GoodsReceiptLine.base_quantity)
            )
            .where(
                GoodsReceiptLine.purchase_order_line_id.in_(line_ids),
                ~select(StockMovement.id)
                .where(StockMovement.reverses_movement_id == GoodsReceiptLine.movement_id)
                .exists(),
            )
            .group_by(GoodsReceiptLine.purchase_order_line_id)
        ).all()
        received = {r[0]: Decimal(r[1]) for r in rows if r[0] is not None}
    products = {
        p.id: p
        for p in session.scalars(
            select(Product).where(Product.id.in_({ln.product_id for ln in lines}))
        )
    }
    out: dict[uuid.UUID, list[PoLineRead]] = {}
    for ln in lines:
        got = received.get(ln.id, Decimal(0))
        product = products.get(ln.product_id)
        out.setdefault(ln.purchase_order_id, []).append(
            PoLineRead(
                id=ln.id,
                product_id=ln.product_id,
                product_name=product.name if product else "",
                ordered_quantity=ln.ordered_quantity,
                unit=ln.unit,
                base_quantity=ln.base_quantity,
                base_unit=product.base_unit if product else "",
                unit_cost=ln.unit_cost,
                note=ln.note,
                received_base_quantity=got,
                outstanding_base_quantity=max(ln.base_quantity - got, Decimal(0)),
            )
        )
    return out


def po_read(
    session: Session, org: uuid.UUID, orders: list[PurchaseOrder]
) -> list[PurchaseOrderRead]:
    lines = _po_lines(session, org, [o.id for o in orders])
    suppliers = {
        s.id: s.name
        for s in session.scalars(
            select(Supplier).where(Supplier.id.in_({o.supplier_id for o in orders}))
        )
    }
    out = []
    for order in orders:
        ols = lines.get(order.id, [])
        ordered = sum((ln.base_quantity for ln in ols), Decimal(0))
        got = sum((ln.received_base_quantity for ln in ols), Decimal(0))
        if got == 0:
            fulfilment = "none"
        elif any(ln.received_base_quantity > ln.base_quantity for ln in ols):
            fulfilment = "over"
        elif all(ln.received_base_quantity >= ln.base_quantity for ln in ols) and ordered > 0:
            fulfilment = "complete"
        else:
            fulfilment = "partial"
        out.append(
            PurchaseOrderRead(
                id=order.id,
                branch_id=order.branch_id,
                supplier_id=order.supplier_id,
                supplier_name=suppliers.get(order.supplier_id),
                reference=order.reference,
                status=order.status,
                fulfilment=fulfilment,
                ordered_on=order.ordered_on,
                expected_on=order.expected_on,
                notes=order.notes,
                created_by=order.created_by,
                created_at=order.created_at,
                cancelled_at=order.cancelled_at,
                cancel_reason=order.cancel_reason,
                lines=ols,
            )
        )
    return out


def get_po(session: Session, org: uuid.UUID, po_id: uuid.UUID) -> PurchaseOrder:
    order = session.scalars(
        select(PurchaseOrder).where(PurchaseOrder.organization_id == org, PurchaseOrder.id == po_id)
    ).first()
    if order is None:
        raise NotFoundError()
    return order


def create_po(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: PurchaseOrderCreate,
    key: str,
) -> tuple[PurchaseOrderRead, bool]:
    require(ctx, Perm.INVENTORY_PURCHASE_CREATE, org, branch_id)
    get_branch(session, org, branch_id)
    request_hash = stable_hash({"branch": str(branch_id), "body": body.model_dump(mode="json")})
    existing = session.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.organization_id == org, PurchaseOrder.idempotency_key == key
        )
    ).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise IdempotencyKeyReusedError()
        return po_read(session, org, [existing])[0], False
    supplier = get_supplier(session, org, body.supplier_id)
    if supplier.status != "active":
        raise StockError("This supplier is inactive.")
    settings = settings_row(session, org)
    partial = settings.kits_may_be_partial if settings else None
    order = PurchaseOrder(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        supplier_id=supplier.id,
        reference=body.reference,
        status="ordered" if body.place else "draft",
        ordered_on=_today() if body.place else None,
        ordered_by=ctx.profile_id if body.place else None,
        expected_on=body.expected_on,
        notes=body.notes,
        created_by=ctx.profile_id,
        idempotency_key=key,
        request_hash=request_hash,
    )
    try:
        with session.begin_nested():
            session.add(order)
            session.flush()
            for line in body.lines:
                facts = product_facts(session, org, line.product_id)
                _usable(facts)
                base = to_base(
                    line.quantity, line.unit, facts.base_unit, kits_may_be_partial=partial
                )
                session.add(
                    PurchaseOrderLine(
                        id=uuid.uuid4(),
                        organization_id=org,
                        branch_id=branch_id,
                        purchase_order_id=order.id,
                        product_id=facts.id,
                        ordered_quantity=line.quantity,
                        unit=line.unit,
                        base_quantity=base,
                        unit_cost=line.unit_cost,
                        note=line.note,
                    )
                )
            session.flush()
    except IntegrityError:
        again = session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.organization_id == org, PurchaseOrder.idempotency_key == key
            )
        ).first()
        if again is not None and again.request_hash == request_hash:
            return po_read(session, org, [again])[0], False
        raise ConflictError("The purchase order could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="purchase_order.created",
        resource_type="purchase_order",
        resource_id=order.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "supplier_id": str(supplier.id),
            "lines": len(body.lines),
            "status": order.status,
        },
    )
    session.expire_all()
    return po_read(session, org, [get_po(session, org, order.id)])[0], True


def place_po(
    session: Session, ctx: AuthContext, org: uuid.UUID, po_id: uuid.UUID
) -> PurchaseOrderRead:
    order = get_po(session, org, po_id)
    require(ctx, Perm.INVENTORY_PURCHASE_CREATE, org, order.branch_id)
    if order.status == "ordered":
        return po_read(session, org, [order])[0]  # idempotent by state
    if order.status != "draft":
        raise ConflictError("Only a draft order can be placed.")
    order.status = "ordered"
    order.ordered_on = _today()
    order.ordered_by = ctx.profile_id
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="purchase_order.placed",
        resource_type="purchase_order",
        resource_id=order.id,
        organization_id=org,
        branch_id=order.branch_id,
        metadata={},
    )
    return po_read(session, org, [order])[0]


def cancel_po(
    session: Session, ctx: AuthContext, org: uuid.UUID, po_id: uuid.UUID, reason: str
) -> PurchaseOrderRead:
    order = get_po(session, org, po_id)
    require(ctx, Perm.INVENTORY_PURCHASE_CREATE, org, order.branch_id)
    if order.status == "cancelled":
        return po_read(session, org, [order])[0]
    received = session.scalar(
        select(func.count())
        .select_from(GoodsReceipt)
        .where(GoodsReceipt.purchase_order_id == order.id)
    )
    if received:
        raise ConflictError("An order that has received goods cannot be cancelled.")
    order.status = "cancelled"
    order.cancelled_at = _now()
    order.cancelled_by = ctx.profile_id
    order.cancel_reason = reason
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="purchase_order.cancelled",
        resource_type="purchase_order",
        resource_id=order.id,
        organization_id=org,
        branch_id=order.branch_id,
        metadata={"reason": reason},
    )
    return po_read(session, org, [order])[0]


def list_pos(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    status: str | None,
    supplier_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[PurchaseOrderRead], int]:
    query = select(PurchaseOrder).where(PurchaseOrder.organization_id == org)
    if branch_id:
        query = query.where(PurchaseOrder.branch_id == branch_id)
    if status:
        query = query.where(PurchaseOrder.status == status)
    if supplier_id:
        query = query.where(PurchaseOrder.supplier_id == supplier_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        session.scalars(query.order_by(PurchaseOrder.created_at.desc()).limit(limit).offset(offset))
    )
    return po_read(session, org, rows), int(total)


def _receipt_read(
    session: Session, org: uuid.UUID, receipts: list[GoodsReceipt]
) -> list[ReceiptRead]:
    ids = [r.id for r in receipts]
    lines = (
        list(
            session.scalars(
                select(GoodsReceiptLine).where(
                    GoodsReceiptLine.organization_id == org, GoodsReceiptLine.receipt_id.in_(ids)
                )
            )
        )
        if ids
        else []
    )
    products = {
        p.id: p.name
        for p in session.scalars(
            select(Product).where(Product.id.in_({ln.product_id for ln in lines}))
        )
    }
    by: dict[uuid.UUID, list[ReceiptLineRead]] = {}
    for ln in lines:
        by.setdefault(ln.receipt_id, []).append(
            ReceiptLineRead(
                id=ln.id,
                product_id=ln.product_id,
                product_name=products.get(ln.product_id, ""),
                quantity=ln.quantity,
                unit=ln.unit,
                base_quantity=ln.base_quantity,
                unit_cost=ln.unit_cost,
                batch_id=ln.batch_id,
                movement_id=ln.movement_id,
            )
        )
    return [
        ReceiptRead(
            id=r.id,
            branch_id=r.branch_id,
            purchase_order_id=r.purchase_order_id,
            supplier_id=r.supplier_id,
            reference=r.reference,
            received_on=r.received_on,
            received_by=r.received_by,
            notes=r.notes,
            created_at=r.created_at,
            lines=by.get(r.id, []),
        )
        for r in receipts
    ]


def create_receipt(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: ReceiptCreate,
    key: str,
) -> tuple[ReceiptRead, bool]:
    """Confirm goods received at a branch. This (and only this) is what raises stock for a purchase."""
    require(ctx, Perm.INVENTORY_RECEIVE, org, branch_id)
    get_branch(session, org, branch_id)
    request_hash = stable_hash({"branch": str(branch_id), "body": body.model_dump(mode="json")})
    existing = session.scalars(
        select(GoodsReceipt).where(
            GoodsReceipt.organization_id == org, GoodsReceipt.idempotency_key == key
        )
    ).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise IdempotencyKeyReusedError()
        return _receipt_read(session, org, [existing])[0], False
    business_today = current_business_date(session, org, branch_id)
    if body.received_on > business_today:
        raise StockError("The received date cannot be in the future.")
    order: PurchaseOrder | None = None
    po_lines: dict[uuid.UUID, PurchaseOrderLine] = {}
    supplier_id = body.supplier_id
    if body.purchase_order_id is not None:
        order = get_po(session, org, body.purchase_order_id)
        if order.branch_id != branch_id:
            raise NotFoundError()
        if order.status != "ordered":
            raise StockError("Goods can only be received against an order that has been placed.")
        supplier_id = supplier_id or order.supplier_id
        po_lines = {
            ln.id: ln
            for ln in session.scalars(
                select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == order.id)
            )
        }
    if supplier_id is not None:
        get_supplier(session, org, supplier_id)
    settings = settings_row(session, org)
    partial = settings.kits_may_be_partial if settings else None
    receipt = GoodsReceipt(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        purchase_order_id=order.id if order else None,
        supplier_id=supplier_id,
        reference=body.reference,
        received_on=body.received_on,
        received_by=ctx.profile_id,
        notes=body.notes,
        idempotency_key=key,
        request_hash=request_hash,
    )
    occurred = _occurred(body.received_on, business_today)
    try:
        with session.begin_nested():
            session.add(receipt)
            session.flush()
            for number, line in enumerate(body.lines, start=1):
                po_line = None
                if body.purchase_order_id is not None:
                    if (
                        line.purchase_order_line_id is None
                        or line.purchase_order_line_id not in po_lines
                    ):
                        raise StockError(
                            "Every line must refer to a line of the order being received."
                        )
                    po_line = po_lines[line.purchase_order_line_id]
                    product_id = po_line.product_id
                    if line.product_id is not None and line.product_id != product_id:
                        raise StockError("The product does not match the order line.")
                else:
                    if line.purchase_order_line_id is not None:
                        raise StockError("Name the order when receiving against an order line.")
                    assert line.product_id is not None  # noqa: S101
                    product_id = line.product_id
                facts = product_facts(session, org, product_id)
                _usable(facts)
                base = to_base(
                    line.quantity, line.unit, facts.base_unit, kits_may_be_partial=partial
                )
                profile = session.get(ProductInventoryProfile, product_id)
                if (
                    profile
                    and profile.tracks_expiry
                    and (line.batch is None or line.batch.expiry_date is None)
                ):
                    raise StockError(
                        f"{facts.name} tracks expiry: enter the batch expiry date for this receipt."
                    )
                batch_id = None
                if line.batch is not None:
                    batch_id = get_or_create_batch(
                        session,
                        ctx,
                        org,
                        branch_id,
                        product_id,
                        line.batch.batch_code,
                        line.batch.expiry_date,
                    ).id
                movement = add_movement(
                    session,
                    ctx,
                    org,
                    branch_id,
                    facts,
                    movement_type="inward",
                    base_quantity=base,
                    entered_quantity=line.quantity,
                    entered_unit=line.unit,
                    key=key,
                    line_no=number,
                    request_hash=request_hash,
                    reason=body.reference,
                    batch_id=batch_id,
                    reference_type="goods_receipt",
                    reference_id=receipt.id,
                    occurred_at=occurred,
                )
                session.add(
                    GoodsReceiptLine(
                        id=uuid.uuid4(),
                        organization_id=org,
                        branch_id=branch_id,
                        receipt_id=receipt.id,
                        purchase_order_line_id=po_line.id if po_line else None,
                        product_id=product_id,
                        quantity=line.quantity,
                        unit=line.unit,
                        base_quantity=base,
                        unit_cost=line.unit_cost
                        if line.unit_cost is not None
                        else (po_line.unit_cost if po_line else None),
                        batch_id=batch_id,
                        movement_id=movement.id,
                    )
                )
            session.flush()
    except IntegrityError:
        again = session.scalars(
            select(GoodsReceipt).where(
                GoodsReceipt.organization_id == org, GoodsReceipt.idempotency_key == key
            )
        ).first()
        if again is not None and again.request_hash == request_hash:
            return _receipt_read(session, org, [again])[0], False
        raise ConflictError("The receipt could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="stock.goods_received",
        resource_type="goods_receipt",
        resource_id=receipt.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "purchase_order_id": str(order.id) if order else None,
            "reference": body.reference,
            "lines": len(body.lines),
        },
    )
    session.expire_all()
    fresh = session.get(GoodsReceipt, receipt.id)
    assert fresh is not None  # noqa: S101
    return _receipt_read(session, org, [fresh])[0], True


def list_receipts(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    purchase_order_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[ReceiptRead], int]:
    query = select(GoodsReceipt).where(GoodsReceipt.organization_id == org)
    if branch_id:
        query = query.where(GoodsReceipt.branch_id == branch_id)
    if purchase_order_id:
        query = query.where(GoodsReceipt.purchase_order_id == purchase_order_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        session.scalars(query.order_by(GoodsReceipt.created_at.desc()).limit(limit).offset(offset))
    )
    return _receipt_read(session, org, rows), int(total)


# --------------------------------------------------------------------------- transfers
def _transfer_read(
    session: Session, org: uuid.UUID, transfers: list[StockTransfer]
) -> list[TransferRead]:
    ids = [t.id for t in transfers]
    lines = (
        list(
            session.scalars(select(StockTransferLine).where(StockTransferLine.transfer_id.in_(ids)))
        )
        if ids
        else []
    )
    products = {
        p.id: p
        for p in session.scalars(
            select(Product).where(Product.id.in_({ln.product_id for ln in lines}))
        )
    }
    by: dict[uuid.UUID, list[TransferLineRead]] = {}
    status = {t.id: t.status for t in transfers}
    for ln in lines:
        product = products.get(ln.product_id)
        shortfall = (
            ln.dispatched_quantity - ln.received_quantity
            if ln.dispatched_quantity is not None and ln.received_quantity is not None
            else None
        )
        in_transit = (
            ln.dispatched_quantity or Decimal(0)
            if status[ln.transfer_id] == "dispatched"
            else Decimal(0)
        )
        by.setdefault(ln.transfer_id, []).append(
            TransferLineRead(
                id=ln.id,
                product_id=ln.product_id,
                product_name=product.name if product else "",
                base_unit=product.base_unit if product else "",
                batch_id=ln.batch_id,
                quantity=ln.quantity,
                dispatched_quantity=ln.dispatched_quantity,
                received_quantity=ln.received_quantity,
                shortfall=shortfall,
                in_transit=in_transit,
            )
        )
    branches = transfer_branches(session, org)
    out = []
    for t in transfers:
        lines_read = by.get(t.id, [])
        out.append(
            TransferRead(
                id=t.id,
                from_branch_id=t.from_branch_id,
                to_branch_id=t.to_branch_id,
                from_branch_name=branches.get(t.from_branch_id, {}).get("name"),
                to_branch_name=branches.get(t.to_branch_id, {}).get("name"),
                status=t.status,
                notes=t.notes,
                requested_by=t.requested_by,
                requested_at=t.requested_at,
                dispatched_at=t.dispatched_at,
                received_at=t.received_at,
                cancelled_at=t.cancelled_at,
                cancel_reason=t.cancel_reason,
                has_discrepancy=any((ln.shortfall or 0) > 0 for ln in lines_read),
                lines=lines_read,
            )
        )
    return out


def transfer_branches(session: Session, org: uuid.UUID) -> dict[uuid.UUID, dict[str, str]]:
    """Active branches of the organization (id, name, code) for transfers; see the definer function's notes."""
    rows = session.execute(
        text("SELECT id, name, branch_code FROM salonos_private.transfer_branches(:o)"), {"o": org}
    ).all()
    return {r[0]: {"id": str(r[0]), "name": r[1], "branch_code": r[2]} for r in rows}


def get_transfer(
    session: Session, org: uuid.UUID, transfer_id: uuid.UUID, *, lock: bool = False
) -> StockTransfer:
    query = select(StockTransfer).where(
        StockTransfer.organization_id == org, StockTransfer.id == transfer_id
    )
    if lock:
        query = query.with_for_update()
    transfer = session.scalars(query).first()
    if transfer is None:
        raise NotFoundError()
    return transfer


def create_transfer(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    from_branch_id: uuid.UUID,
    body: TransferCreate,
    key: str,
) -> tuple[TransferRead, bool]:
    require(ctx, Perm.INVENTORY_TRANSFER, org, from_branch_id)
    get_branch(session, org, from_branch_id)
    if body.to_branch_id == from_branch_id:
        raise StockError("The source and destination branches must differ.")
    if body.to_branch_id not in transfer_branches(session, org):
        raise StockError("The destination branch was not found.")
    request_hash = stable_hash({"from": str(from_branch_id), "body": body.model_dump(mode="json")})
    existing = session.scalars(
        select(StockTransfer).where(
            StockTransfer.organization_id == org, StockTransfer.idempotency_key == key
        )
    ).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise IdempotencyKeyReusedError()
        return _transfer_read(session, org, [existing])[0], False
    settings = settings_row(session, org)
    partial = settings.kits_may_be_partial if settings else None
    transfer = StockTransfer(
        id=uuid.uuid4(),
        organization_id=org,
        from_branch_id=from_branch_id,
        to_branch_id=body.to_branch_id,
        notes=body.notes,
        requested_by=ctx.profile_id,
        idempotency_key=key,
        request_hash=request_hash,
    )
    try:
        with session.begin_nested():
            session.add(transfer)
            session.flush()
            for line in body.lines:
                facts = product_facts(session, org, line.product_id)
                _usable(facts)
                base = to_base(
                    line.quantity, line.unit, facts.base_unit, kits_may_be_partial=partial
                )
                source_batch = (
                    existing_batch(session, org, from_branch_id, facts.id, line.batch_id)
                    if line.batch_id is not None
                    else None
                )
                session.add(
                    StockTransferLine(
                        id=uuid.uuid4(),
                        organization_id=org,
                        transfer_id=transfer.id,
                        product_id=facts.id,
                        batch_id=line.batch_id,
                        batch_code=source_batch.batch_code if source_batch else None,
                        batch_expiry=source_batch.expiry_date if source_batch else None,
                        quantity=base,
                    )
                )
            session.flush()
    except IntegrityError:
        again = session.scalars(
            select(StockTransfer).where(
                StockTransfer.organization_id == org, StockTransfer.idempotency_key == key
            )
        ).first()
        if again is not None and again.request_hash == request_hash:
            return _transfer_read(session, org, [again])[0], False
        raise ConflictError("The transfer could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="transfer.requested",
        resource_type="stock_transfer",
        resource_id=transfer.id,
        organization_id=org,
        branch_id=from_branch_id,
        metadata={"to_branch_id": str(body.to_branch_id), "lines": len(body.lines)},
    )
    session.expire_all()
    return _transfer_read(session, org, [get_transfer(session, org, transfer.id)])[0], True


def dispatch_transfer(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    transfer_id: uuid.UUID,
    quantities: dict[uuid.UUID, Decimal],
) -> TransferRead:
    """Stock leaves the source branch now and is 'in transit'; it is NOT available at the destination yet."""
    transfer = get_transfer(session, org, transfer_id, lock=True)
    require(ctx, Perm.INVENTORY_TRANSFER, org, transfer.from_branch_id)
    if transfer.status in ("dispatched", "received"):
        return _transfer_read(session, org, [transfer])[0]  # a retry changes nothing
    if transfer.status != "requested":
        raise ConflictError("Only a requested transfer can be dispatched.")
    lines = list(
        session.scalars(
            select(StockTransferLine).where(StockTransferLine.transfer_id == transfer.id)
        )
    )
    unknown = set(quantities) - {ln.id for ln in lines}
    if unknown:
        raise NotFoundError()
    try:
        with session.begin_nested():
            for line in lines:
                qty = quantities.get(line.id, line.quantity)
                if qty > line.quantity:
                    raise StockError("A dispatched quantity cannot exceed the requested quantity.")
                facts = product_facts(session, org, line.product_id)
                movement = add_movement(
                    session,
                    ctx,
                    org,
                    transfer.from_branch_id,
                    facts,
                    movement_type="transfer_out",
                    base_quantity=-qty,
                    entered_quantity=qty,
                    entered_unit=facts.base_unit,
                    key=f"transfer-out:{line.id}",
                    line_no=1,
                    request_hash=stable_hash(
                        {"transfer": str(transfer.id), "line": str(line.id), "qty": str(qty)}
                    ),
                    batch_id=line.batch_id,
                    reference_type="transfer",
                    reference_id=transfer.id,
                )
                line.dispatched_quantity = qty
                line.out_movement_id = movement.id
            transfer.status = "dispatched"
            transfer.dispatched_by = ctx.profile_id
            transfer.dispatched_at = _now()
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("This transfer was already dispatched.") from exc
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="transfer.dispatched",
        resource_type="stock_transfer",
        resource_id=transfer.id,
        organization_id=org,
        branch_id=transfer.from_branch_id,
        metadata={"lines": len(lines)},
    )
    return _transfer_read(session, org, [transfer])[0]


def receive_transfer(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    transfer_id: uuid.UUID,
    received: dict[uuid.UUID, Decimal],
    note: str | None,
) -> TransferRead:
    """Stock becomes available at the destination only now, for the quantities the receiver confirms."""
    transfer = get_transfer(session, org, transfer_id, lock=True)
    require(ctx, Perm.INVENTORY_TRANSFER, org, transfer.to_branch_id)
    if transfer.status == "received":
        return _transfer_read(session, org, [transfer])[0]
    if transfer.status != "dispatched":
        raise ConflictError("Only a dispatched transfer can be received.")
    lines = list(
        session.scalars(
            select(StockTransferLine).where(StockTransferLine.transfer_id == transfer.id)
        )
    )
    if {ln.id for ln in lines} != set(received):
        raise StockError(
            "Confirm every line of the transfer (use 0 for anything that did not arrive)."
        )
    try:
        with session.begin_nested():
            for line in lines:
                qty = received[line.id]
                assert line.dispatched_quantity is not None  # noqa: S101
                if qty > line.dispatched_quantity:
                    raise StockError("More cannot be received than was dispatched.")
                line.received_quantity = qty
                if qty > 0:
                    facts = product_facts(session, org, line.product_id)
                    batch_id = None
                    if line.batch_code is not None or line.batch_expiry is not None:
                        batch_id = get_or_create_batch(
                            session,
                            ctx,
                            org,
                            transfer.to_branch_id,
                            line.product_id,
                            line.batch_code,
                            line.batch_expiry,
                        ).id
                    movement = add_movement(
                        session,
                        ctx,
                        org,
                        transfer.to_branch_id,
                        facts,
                        movement_type="transfer_in",
                        base_quantity=qty,
                        entered_quantity=qty,
                        entered_unit=facts.base_unit,
                        key=f"transfer-in:{line.id}",
                        line_no=1,
                        request_hash=stable_hash(
                            {"transfer": str(transfer.id), "line": str(line.id), "qty": str(qty)}
                        ),
                        batch_id=batch_id,
                        reference_type="transfer",
                        reference_id=transfer.id,
                        reason=note,
                    )
                    line.in_movement_id = movement.id
            transfer.status = "received"
            transfer.received_by = ctx.profile_id
            transfer.received_at = _now()
            if note:
                transfer.notes = f"{transfer.notes}\n{note}" if transfer.notes else note
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("This transfer was already received.") from exc
    except DBAPIError as exc:
        raise _translate(exc) from exc
    short = [
        str(ln.id) for ln in lines if (ln.received_quantity or 0) < (ln.dispatched_quantity or 0)
    ]
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="transfer.received",
        resource_type="stock_transfer",
        resource_id=transfer.id,
        organization_id=org,
        branch_id=transfer.to_branch_id,
        metadata={"lines": len(lines), "short_lines": short},
    )
    return _transfer_read(session, org, [transfer])[0]


def cancel_transfer(
    session: Session, ctx: AuthContext, org: uuid.UUID, transfer_id: uuid.UUID, reason: str
) -> TransferRead:
    transfer = get_transfer(session, org, transfer_id, lock=True)
    require(ctx, Perm.INVENTORY_TRANSFER, org, transfer.from_branch_id)
    if transfer.status == "cancelled":
        return _transfer_read(session, org, [transfer])[0]
    if transfer.status != "requested":
        raise ConflictError("Only a transfer that has not been dispatched can be cancelled.")
    transfer.status = "cancelled"
    transfer.cancelled_by = ctx.profile_id
    transfer.cancelled_at = _now()
    transfer.cancel_reason = reason
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="transfer.cancelled",
        resource_type="stock_transfer",
        resource_id=transfer.id,
        organization_id=org,
        branch_id=transfer.from_branch_id,
        metadata={"reason": reason},
    )
    return _transfer_read(session, org, [transfer])[0]


def list_transfers(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[TransferRead], int]:
    query = select(StockTransfer).where(StockTransfer.organization_id == org)
    if branch_id:
        query = query.where(
            (StockTransfer.from_branch_id == branch_id) | (StockTransfer.to_branch_id == branch_id)
        )
    if status:
        query = query.where(StockTransfer.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        session.scalars(
            query.order_by(StockTransfer.requested_at.desc()).limit(limit).offset(offset)
        )
    )
    return _transfer_read(session, org, rows), int(total)


__all__ = ["ForbiddenError", "StockMovement", "UnitError"]

"""Service consumption (staff-confirmed actual usage) and retail-sale stock posting.

Nothing here deducts stock silently:
  * Service usage is recorded only by an explicit confirmation from a person holding `inventory.consume`, who also
    enters the actual quantity wherever the approved mapping says it must be entered (DEPENDS / range / actual).
    The configured trigger only decides which services appear in the "to confirm" queue (P7-01 is unresolved).
  * Only APPROVED mapping lines whose effective period contains the service date are used (Phase 3 resolver).
    A service with no usable approved line records nothing.
  * One confirmation per appointment service / invoice line (partial unique indexes + idempotency keys); a
    mistake is undone by reversing the whole confirmation, which appends compensating ledger rows.
  * Retail stock is posted per the owner's configured rule; without a rule nothing is posted automatically and
    an authorized person posts it explicitly. A posting is one ledger row per invoice line, keyed so a retry or a
    repeated payment can never deduct twice.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.permissions import Perm
from app.models import (
    Appointment,
    AppointmentService,
    Invoice,
    InvoiceLine,
    InvoiceStockPosting,
    Payment,
    Product,
    ProductGroup,
    ProductGroupMember,
    Service,
    ServiceConsumption,
    ServiceConsumptionLine,
    ServiceProductMapping,
    ServiceVariant,
    StaffMember,
    StockLevel,
)
from app.schemas.inventory import (
    ComponentRead,
    ConsumptionConfirm,
    ConsumptionLineRead,
    ConsumptionPreview,
    ConsumptionRead,
    PendingConsumption,
    PostingLineRead,
    PostingResult,
)
from app.services import inventory_service as inv
from app.services.audit_service import record_audit_event
from app.services.business_date import branch_timezone, local_date
from app.services.inventory_units import ENTRY_UNITS, compatible, to_base
from app.services.mapping_resolution import ResolvedComponent, resolve_mapping

PENDING_DAYS = 30
# Master prompt 3.3: usage above the standard plus this tolerance goes to a manager's review queue. The Admin may
# change the tolerance; until then it is 20 percent.
DEFAULT_TOLERANCE = Decimal(20)


def _may_enter(session: Session, ctx: AuthContext, org: uuid.UUID, t: "_Target") -> None:
    """Confirm usage: Admin, Manager and anyone switched on for the branch; Staff only for their own appointments."""
    if ctx.has_permission(Perm.INVENTORY_CONSUME, org, t.branch_id):
        return
    if (
        ctx.has_permission(Perm.INVENTORY_CONSUME_OWN, org, t.branch_id)
        and t.appointment_service_id is not None
        and t.staff_id is not None
        and session.scalar(
            select(func.count())
            .select_from(StaffMember)
            .where(
                StaffMember.organization_id == org,
                StaffMember.id == t.staff_id,
                StaffMember.user_profile_id == ctx.profile_id,
            )
        )
    ):
        return
    raise ForbiddenError()


class ConsumptionExistsError(ConflictError):
    code = "consumption_already_confirmed"
    message = "The usage of this service was already confirmed."


class NoMappingError(inv.StockError):
    code = "no_approved_mapping"
    message = "This service has no approved product mapping that applies, so nothing is recorded."


# --------------------------------------------------------------------------- the target (what was done)
class _Target:
    def __init__(self) -> None:
        self.branch_id: uuid.UUID
        self.service_id: uuid.UUID
        self.variant_id: uuid.UUID | None
        self.staff_id: uuid.UUID | None
        self.service_date: date
        self.appointment_id: uuid.UUID | None = None
        self.appointment_service_id: uuid.UUID | None = None
        self.invoice_id: uuid.UUID | None = None
        self.invoice_line_id: uuid.UUID | None = None


def _load_target(
    session: Session,
    org: uuid.UUID,
    appointment_service_id: uuid.UUID | None,
    invoice_line_id: uuid.UUID | None,
) -> _Target:
    t = _Target()
    if appointment_service_id is not None:
        row = session.execute(
            select(AppointmentService, Appointment)
            .join(Appointment, Appointment.id == AppointmentService.appointment_id)
            .where(
                AppointmentService.organization_id == org,
                AppointmentService.id == appointment_service_id,
            )
        ).first()
        if row is None:
            raise NotFoundError()
        svc, appt = row
        t.branch_id = appt.branch_id
        t.service_id = svc.service_id
        t.variant_id = svc.variant_id
        t.staff_id = appt.staff_id
        stamp = appt.completed_at or appt.started_at or appt.starts_at
        t.service_date = local_date(stamp, branch_timezone(session, org, appt.branch_id))
        t.appointment_id = appt.id
        t.appointment_service_id = svc.id
        if appt.status not in ("IN_PROGRESS", "COMPLETED"):
            raise inv.StockError(
                "Usage can be confirmed once the service is in progress or completed."
            )
        return t
    row2 = session.execute(
        select(InvoiceLine, Invoice)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(InvoiceLine.organization_id == org, InvoiceLine.id == invoice_line_id)
    ).first()
    if row2 is None:
        raise NotFoundError()
    line, invoice = row2
    if line.line_type != "service" or line.service_id is None:
        raise inv.StockError("Only a service line can have service usage.")
    if invoice.status != "issued":
        raise inv.StockError("The invoice is cancelled.")
    t.branch_id = invoice.branch_id
    t.service_id = line.service_id
    t.variant_id = line.variant_id
    t.staff_id = line.staff_id
    t.service_date = local_date(invoice.issued_at, branch_timezone(session, org, invoice.branch_id))
    t.invoice_id = invoice.id
    t.invoice_line_id = line.id
    t.appointment_id = invoice.appointment_id
    return t


def _components(
    session: Session, org: uuid.UUID, t: _Target
) -> tuple[list[ResolvedComponent], dict[uuid.UUID, ServiceProductMapping]]:
    lines = list(
        session.scalars(
            select(ServiceProductMapping).where(
                ServiceProductMapping.organization_id == org,
                ServiceProductMapping.service_id == t.service_id,
                ServiceProductMapping.status == "active",
            )
        )
    )
    resolved = resolve_mapping(
        lines, branch_id=t.branch_id, variant_id=t.variant_id, on=t.service_date
    )
    return resolved, {ln.id: ln for ln in lines}


def _already_recorded(session: Session, org: uuid.UUID, t: _Target) -> bool:
    query = (
        select(func.count())
        .select_from(ServiceConsumption)
        .where(ServiceConsumption.organization_id == org, ServiceConsumption.status == "confirmed")
    )
    if t.appointment_service_id is not None:
        direct = query.where(ServiceConsumption.appointment_service_id == t.appointment_service_id)
        # the same service may already have been confirmed through the appointment's invoice
        via_invoice = (
            select(func.count())
            .select_from(ServiceConsumption)
            .join(Invoice, Invoice.id == ServiceConsumption.invoice_id)
            .where(
                ServiceConsumption.organization_id == org,
                ServiceConsumption.status == "confirmed",
                Invoice.appointment_id == t.appointment_id,
                ServiceConsumption.service_id == t.service_id,
            )
        )
        return bool(session.scalar(direct)) or bool(session.scalar(via_invoice))
    direct = query.where(ServiceConsumption.invoice_line_id == t.invoice_line_id)
    if t.appointment_id is None:
        return bool(session.scalar(direct))
    via_appointment = query.where(
        ServiceConsumption.appointment_id == t.appointment_id,
        ServiceConsumption.service_id == t.service_id,
    )
    return bool(session.scalar(direct)) or bool(session.scalar(via_appointment))


def _options(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, comp: ResolvedComponent
) -> tuple[str, list[dict[str, Any]]]:
    if comp.product_id is not None:
        product = session.scalars(select(Product).where(Product.id == comp.product_id)).first()
        ids = [comp.product_id]
        name = product.name if product else ""
    else:
        group = session.get(ProductGroup, comp.product_group_id)
        name = group.name if group else ""
        ids = list(
            session.scalars(
                select(ProductGroupMember.product_id).where(
                    ProductGroupMember.group_id == comp.product_group_id,
                    ProductGroupMember.is_active.is_(True),
                )
            )
        )
    products = list(
        session.scalars(select(Product).where(Product.id.in_(ids), Product.status != "archived"))
    )
    stock = {
        sl.product_id: sl.quantity
        for sl in session.scalars(
            select(StockLevel).where(
                StockLevel.branch_id == branch_id, StockLevel.product_id.in_(ids)
            )
        )
    }
    return name, [
        {
            "product_id": str(p.id),
            "name": p.name,
            "brand": p.brand,
            "base_unit": p.base_unit,
            "stock": str(stock.get(p.id, Decimal(0))),
        }
        for p in sorted(products, key=lambda p: p.name.lower())
    ]


def preview(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    appointment_service_id: uuid.UUID | None,
    invoice_line_id: uuid.UUID | None,
) -> ConsumptionPreview:
    t = _load_target(session, org, appointment_service_id, invoice_line_id)
    _may_enter(session, ctx, org, t)
    service = session.get(Service, t.service_id)
    variant = session.get(ServiceVariant, t.variant_id) if t.variant_id else None
    comps, lines = _components(session, org, t)
    out: list[ComponentRead] = []
    for comp in comps:
        name, options = _options(session, org, t.branch_id, comp)
        out.append(
            ComponentRead(
                mapping_id=comp.line_id,
                product_id=comp.product_id,
                product_group_id=comp.product_group_id,
                component_name=name,
                quantity_mode=comp.quantity_mode,
                quantity=comp.quantity,
                quantity_min=comp.quantity_min,
                quantity_max=comp.quantity_max,
                unit=comp.unit,
                needs_entry=comp.needs_entry,
                source_text=lines[comp.line_id].source_text if comp.line_id in lines else None,
                options=options,
            )
        )
    message = None
    if not comps:
        message = (
            "No approved product mapping applies to this service, so there is nothing to record."
        )
    elif t.variant_id is None and session.scalar(
        select(func.count())
        .select_from(ServiceProductMapping)
        .where(
            ServiceProductMapping.service_id == t.service_id,
            ServiceProductMapping.status == "active",
            ServiceProductMapping.variant_id.is_not(None),
        )
    ):
        message = "This service has option-specific quantities (for example hair length) but no option was chosen."
    return ConsumptionPreview(
        branch_id=t.branch_id,
        service_id=t.service_id,
        service_name=service.name if service else "",
        variant_id=t.variant_id,
        variant_label=variant.label if variant else None,
        appointment_service_id=t.appointment_service_id,
        invoice_line_id=t.invoice_line_id,
        staff_id=t.staff_id,
        service_date=t.service_date,
        already_confirmed=_already_recorded(session, org, t),
        components=out,
        message=message,
    )


# --------------------------------------------------------------------------- confirm / reverse
def _standard_base(comp: ResolvedComponent, base_unit: str, partial: bool | None) -> Decimal | None:
    """The mapping's own amount (fixed quantity or range maximum) in the product's base unit, if it has one."""
    amount = comp.quantity if comp.quantity_mode == "fixed" else comp.quantity_max
    if amount is None or comp.unit is None:
        return None
    try:
        return to_base(
            amount, comp.unit, base_unit, kits_may_be_partial=True if partial is None else partial
        )
    except inv.UnitError:
        return None


def confirm(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: ConsumptionConfirm, key: str
) -> tuple[ConsumptionRead, bool]:
    t = _load_target(session, org, body.appointment_service_id, body.invoice_line_id)
    _may_enter(session, ctx, org, t)
    request_hash = inv.stable_hash({"body": body.model_dump(mode="json")})
    existing = session.scalars(
        select(ServiceConsumption).where(
            ServiceConsumption.organization_id == org, ServiceConsumption.idempotency_key == key
        )
    ).first()
    if existing is not None:
        if existing.request_hash != request_hash:
            raise inv.IdempotencyKeyReusedError()
        return read_consumption(session, org, existing), False
    if _already_recorded(session, org, t):
        raise ConsumptionExistsError()
    comps, mapping_lines = _components(session, org, t)
    if not comps:
        raise NoMappingError()
    by_mapping = {e.mapping_id: e for e in body.entries}
    unknown = set(by_mapping) - {c.line_id for c in comps}
    if unknown:
        raise inv.StockError(
            "An entry refers to a mapping line that does not apply to this service."
        )
    settings = inv.settings_row(session, org)
    tolerance = (
        settings.overuse_tolerance_percent
        if settings and settings.overuse_tolerance_percent is not None
        else DEFAULT_TOLERANCE
    )
    partial = settings.kits_may_be_partial if settings else None
    policy = inv.read_settings(session, org).effective_consumption_trigger
    consumption = ServiceConsumption(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=t.branch_id,
        appointment_id=t.appointment_id if t.appointment_service_id else None,
        appointment_service_id=t.appointment_service_id,
        invoice_id=t.invoice_id,
        invoice_line_id=t.invoice_line_id,
        service_id=t.service_id,
        variant_id=t.variant_id,
        staff_id=t.staff_id,
        trigger_policy=policy,
        note=body.note,
        confirmed_by=ctx.profile_id,
        idempotency_key=key,
        request_hash=request_hash,
    )
    warnings: list[str] = []
    over: list[str] = []
    skipped: list[dict[str, str]] = []
    plan: list[tuple[Any, Any, Any, Decimal, str, str, Decimal, Any]] = []
    for comp in comps:
        entry = by_mapping.get(comp.line_id)
        if entry is not None and entry.skip:
            skipped.append({"mapping_id": str(comp.line_id), "note": entry.note or ""})
            continue
        product_id = _pick_product(session, org, comp, entry.product_id if entry else None)
        facts = inv.product_facts(session, org, product_id)
        inv._usable(facts)
        quantity, unit, source = _component_quantity(comp, entry)
        if comp.unit is not None and unit != comp.unit and not compatible(unit, comp.unit):
            raise inv.StockError(f"The mapping is in {comp.unit}; '{unit}' cannot be used for it.")
        base = to_base(quantity, unit, facts.base_unit, kits_may_be_partial=partial)
        flag, is_over = _flag(comp, base, facts.base_unit, source, tolerance, partial, entry)
        if flag:
            warnings.append(f"{facts.name}: {flag}")
        if is_over and flag:
            over.append(f"{facts.name}: {flag}")
        plan.append((comp, entry, facts, quantity, unit, source, base, product_id))
    if not plan:
        raise inv.StockError("Every component was skipped; there is nothing to record.")
    if (
        over
    ):  # decided before the insert: the review columns are never updated by the application role
        consumption.review_status = "pending"
        consumption.review_reason = "; ".join(over)[:1000]
    try:
        with session.begin_nested():
            session.add(consumption)
            session.flush()
            for number, (comp, entry, facts, quantity, unit, source, base, product_id) in enumerate(
                plan, start=1
            ):
                movement = inv.add_movement(
                    session,
                    ctx,
                    org,
                    t.branch_id,
                    facts,
                    movement_type="consumption",
                    base_quantity=-base,
                    entered_quantity=quantity,
                    entered_unit=unit,
                    key=key,
                    line_no=number,
                    request_hash=request_hash,
                    reference_type="service_consumption",
                    reference_id=consumption.id,
                    reason=entry.note if entry and entry.note else None,
                )
                session.add(
                    ServiceConsumptionLine(
                        id=uuid.uuid4(),
                        organization_id=org,
                        branch_id=t.branch_id,
                        consumption_id=consumption.id,
                        mapping_id=comp.line_id,
                        product_id=product_id,
                        quantity=base,
                        unit=facts.base_unit,
                        quantity_source=source,
                        movement_id=movement.id,
                    )
                )
            session.flush()
    except IntegrityError as exc:
        again = session.scalars(
            select(ServiceConsumption).where(
                ServiceConsumption.organization_id == org, ServiceConsumption.idempotency_key == key
            )
        ).first()
        if again is not None and again.request_hash == request_hash:
            return read_consumption(session, org, again), False
        raise ConsumptionExistsError() from exc
    except DBAPIError as exc:
        raise inv._translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="consumption.confirmed",
        resource_type="service_consumption",
        resource_id=consumption.id,
        organization_id=org,
        branch_id=t.branch_id,
        metadata={
            "service_id": str(t.service_id),
            "appointment_service_id": str(t.appointment_service_id)
            if t.appointment_service_id
            else None,
            "invoice_line_id": str(t.invoice_line_id) if t.invoice_line_id else None,
            "trigger_policy": policy,
            "skipped": skipped,
            "warnings": warnings,
            "review_needed": bool(over),
        },
    )
    session.expire_all()
    fresh = session.get(ServiceConsumption, consumption.id)
    assert fresh is not None  # noqa: S101
    result = read_consumption(session, org, fresh)
    result.warnings = warnings
    return result, True


def _pick_product(
    session: Session, org: uuid.UUID, comp: ResolvedComponent, chosen: uuid.UUID | None
) -> uuid.UUID:
    if comp.product_id is not None:
        if chosen is not None and chosen != comp.product_id:
            raise inv.StockError("The mapping names a specific product; it cannot be replaced.")
        return comp.product_id
    if chosen is None:
        raise inv.StockError("Choose which product from the group was actually used.")
    member = session.scalar(
        select(func.count())
        .select_from(ProductGroupMember)
        .where(
            ProductGroupMember.group_id == comp.product_group_id,
            ProductGroupMember.product_id == chosen,
            ProductGroupMember.is_active.is_(True),
        )
    )
    if not member:
        raise inv.StockError("That product is not an accepted choice for this mapping.")
    return chosen


def _component_quantity(comp: ResolvedComponent, entry: Any) -> tuple[Decimal, str, str]:
    """(quantity, unit, source). A quantity is never guessed: unknown or DEPENDS amounts must be entered."""
    entered = entry is not None and entry.quantity is not None
    if comp.quantity_mode == "fixed":
        if entered:
            return entry.quantity, entry.unit, "entered_actual"
        if comp.quantity is None or comp.unit is None:
            raise inv.StockError(
                "This mapping line has no usable fixed quantity; enter the actual amount."
            )
        return comp.quantity, comp.unit, "mapping_fixed"
    if not entered:
        raise inv.StockError("The actual quantity used must be entered for this component.")
    unit = entry.unit
    source = "entered_actual"
    if (
        comp.quantity_mode == "range"
        and comp.unit is not None
        and comp.quantity_min is not None
        and comp.quantity_max is not None
        and compatible(unit, comp.unit)
    ):
        value = entry.quantity * ENTRY_UNITS[unit][1]
        low = comp.quantity_min * ENTRY_UNITS[comp.unit][1]
        high = comp.quantity_max * ENTRY_UNITS[comp.unit][1]
        if low <= value <= high:
            source = "entered_in_range"
    return entry.quantity, unit, source


def _flag(
    comp: ResolvedComponent,
    base: Decimal,
    base_unit: str,
    source: str,
    tolerance: Decimal | None,
    partial: bool | None,
    entry: Any,
) -> tuple[str | None, bool]:
    """(message, over the tolerance). Only an over-tolerance amount needs a manager's review."""
    if source == "mapping_fixed":
        return None, False
    standard = _standard_base(comp, base_unit, partial)
    if standard is None or standard <= 0:
        return None, False
    if base > standard * (1 + (tolerance or Decimal(0)) / 100):
        limit = f"standard {standard} {base_unit}" + (
            f" + {tolerance}% tolerance" if tolerance else ""
        )
        return f"used {base} {base_unit}, above the {limit}; a manager should review", True
    if (
        comp.quantity_mode == "range"
        and comp.quantity_min is not None
        and source == "entered_actual"
    ):
        low = _standard_base(
            ResolvedComponent(
                comp.line_id,
                comp.product_id,
                comp.product_group_id,
                "fixed",
                comp.quantity_min,
                None,
                None,
                comp.unit,
                comp.scope,
                comp.variant_specific,
                False,
            ),
            base_unit,
            partial,
        )
        if low is not None and base < low:
            return f"used {base} {base_unit}, below the usual minimum of {low}", False
    return None, False


def read_consumption(session: Session, org: uuid.UUID, c: ServiceConsumption) -> ConsumptionRead:
    lines = list(
        session.scalars(
            select(ServiceConsumptionLine).where(ServiceConsumptionLine.consumption_id == c.id)
        )
    )
    products = {
        p.id: p.name
        for p in session.scalars(
            select(Product).where(Product.id.in_({ln.product_id for ln in lines}))
        )
    }
    service = session.get(Service, c.service_id)
    actors = inv.names(session, org, [c.confirmed_by])
    return ConsumptionRead(
        id=c.id,
        branch_id=c.branch_id,
        appointment_id=c.appointment_id,
        appointment_service_id=c.appointment_service_id,
        invoice_id=c.invoice_id,
        invoice_line_id=c.invoice_line_id,
        service_id=c.service_id,
        service_name=service.name if service else "",
        staff_id=c.staff_id,
        status=c.status,
        trigger_policy=c.trigger_policy,
        note=c.note,
        confirmed_by=c.confirmed_by,
        confirmed_by_name=actors.get(c.confirmed_by),
        confirmed_at=c.confirmed_at,
        reversed_at=c.reversed_at,
        reverse_reason=c.reverse_reason,
        review_status=c.review_status,
        review_reason=c.review_reason,
        reviewed_by=c.reviewed_by,
        reviewed_at=c.reviewed_at,
        review_note=c.review_note,
        lines=[
            ConsumptionLineRead(
                id=ln.id,
                mapping_id=ln.mapping_id,
                product_id=ln.product_id,
                product_name=products.get(ln.product_id, ""),
                quantity=ln.quantity,
                unit=ln.unit,
                quantity_source=ln.quantity_source,
                movement_id=ln.movement_id,
            )
            for ln in lines
        ],
        warnings=[],
    )


def reverse(
    session: Session, ctx: AuthContext, org: uuid.UUID, consumption_id: uuid.UUID, reason: str
) -> ConsumptionRead:
    c = session.scalars(
        select(ServiceConsumption)
        .where(ServiceConsumption.organization_id == org, ServiceConsumption.id == consumption_id)
        .with_for_update()
    ).first()
    if c is None:
        raise NotFoundError()
    inv.require(ctx, Perm.INVENTORY_CONSUME, org, c.branch_id)
    if c.status == "reversed":
        return read_consumption(session, org, c)
    lines = list(
        session.scalars(
            select(ServiceConsumptionLine).where(ServiceConsumptionLine.consumption_id == c.id)
        )
    )
    try:
        with session.begin_nested():
            for ln in lines:
                original = session.get(inv.StockMovement, ln.movement_id)
                assert original is not None  # noqa: S101
                facts = inv.product_facts(session, org, ln.product_id)
                inv.add_movement(
                    session,
                    ctx,
                    org,
                    c.branch_id,
                    facts,
                    movement_type="reversal",
                    base_quantity=-original.quantity,
                    entered_quantity=original.entered_quantity,
                    entered_unit=original.entered_unit,
                    key=f"consumption-rev:{ln.id}",
                    line_no=1,
                    request_hash=inv.stable_hash({"reverse": str(ln.id), "reason": reason}),
                    reason=reason,
                    batch_id=original.batch_id,
                    reference_type="service_consumption",
                    reference_id=c.id,
                    reverses=original.id,
                )
            c.status = "reversed"
            c.reversed_by = ctx.profile_id
            c.reversed_at = datetime.now(UTC)
            c.reverse_reason = reason
            session.flush()
    except IntegrityError as exc:
        raise ConflictError("This usage was already reversed.") from exc
    except DBAPIError as exc:
        raise inv._translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="consumption.reversed",
        resource_type="service_consumption",
        resource_id=c.id,
        organization_id=org,
        branch_id=c.branch_id,
        metadata={"reason": reason, "lines": len(lines)},
    )
    session.expire_all()
    fresh = session.get(ServiceConsumption, c.id)
    assert fresh is not None  # noqa: S101
    return read_consumption(session, org, fresh)


def review(
    session: Session, ctx: AuthContext, org: uuid.UUID, consumption_id: uuid.UUID, note: str
) -> ConsumptionRead:
    """A manager looks at usage that went over the tolerance and records that it was reviewed (never a stock change)."""
    c = session.scalars(
        select(ServiceConsumption)
        .where(ServiceConsumption.organization_id == org, ServiceConsumption.id == consumption_id)
        .with_for_update()
    ).first()
    if c is None:
        raise NotFoundError()
    inv.require(ctx, Perm.INVENTORY_CONSUME_REVIEW, org, c.branch_id)
    if c.review_status == "reviewed":
        return read_consumption(session, org, c)
    if c.review_status != "pending":
        raise ConflictError("This usage did not need a review.")
    c.review_status = "reviewed"
    c.reviewed_by = ctx.profile_id
    c.reviewed_at = datetime.now(UTC)
    c.review_note = note
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="consumption.reviewed",
        resource_type="service_consumption",
        resource_id=c.id,
        organization_id=org,
        branch_id=c.branch_id,
        metadata={"note": note, "reason": c.review_reason},
    )
    session.expire_all()
    fresh = session.get(ServiceConsumption, c.id)
    assert fresh is not None  # noqa: S101
    return read_consumption(session, org, fresh)


def list_consumptions(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    status: str | None,
    limit: int,
    offset: int,
    review_status: str | None = None,
) -> tuple[list[ConsumptionRead], int]:
    query = select(ServiceConsumption).where(ServiceConsumption.organization_id == org)
    if review_status:
        query = query.where(ServiceConsumption.review_status == review_status)
    if branch_id:
        query = query.where(ServiceConsumption.branch_id == branch_id)
    if status:
        query = query.where(ServiceConsumption.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        session.scalars(
            query.order_by(ServiceConsumption.confirmed_at.desc()).limit(limit).offset(offset)
        )
    )
    return [read_consumption(session, org, c) for c in rows], int(total)


def pending(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID
) -> tuple[str, list[PendingConsumption]]:
    """Services whose usage nobody has confirmed yet, according to the configured (or recommended) trigger."""
    inv.require(ctx, Perm.INVENTORY_CONSUME, org, branch_id)
    trigger = inv.read_settings(session, org).effective_consumption_trigger
    since = datetime.now(UTC) - timedelta(days=PENDING_DAYS)
    out: list[PendingConsumption] = []
    staff = {
        s.id: s.full_name
        for s in session.scalars(select(StaffMember).where(StaffMember.organization_id == org))
    }
    if trigger == "invoice_issued":
        rows = session.execute(
            select(InvoiceLine, Invoice)
            .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .where(
                InvoiceLine.organization_id == org,
                InvoiceLine.branch_id == branch_id,
                InvoiceLine.line_type == "service",
                Invoice.status == "issued",
                Invoice.issued_at >= since,
            )
            .order_by(Invoice.issued_at.desc())
        ).all()
        for line, invoice in rows:
            t = _load_target(session, org, None, line.id)
            if _already_recorded(session, org, t):
                continue
            comps, _ = _components(session, org, t)
            service = session.get(Service, line.service_id)
            out.append(
                PendingConsumption(
                    appointment_service_id=None,
                    invoice_line_id=line.id,
                    service_id=line.service_id,
                    service_name=service.name if service else line.description,
                    variant_label=line.description,
                    service_date=t.service_date,
                    staff_name=staff.get(line.staff_id) if line.staff_id else None,
                    reference=invoice.invoice_number,
                    has_approved_mapping=bool(comps),
                )
            )
    else:
        rows2 = session.execute(
            select(AppointmentService, Appointment)
            .join(Appointment, Appointment.id == AppointmentService.appointment_id)
            .where(
                AppointmentService.organization_id == org,
                AppointmentService.is_active.is_(True),
                Appointment.branch_id == branch_id,
                Appointment.status == "COMPLETED",
                Appointment.completed_at >= since,
            )
            .order_by(Appointment.completed_at.desc())
        ).all()
        for svc, appt in rows2:
            t = _load_target(session, org, svc.id, None)
            if _already_recorded(session, org, t):
                continue
            comps, _ = _components(session, org, t)
            service = session.get(Service, svc.service_id)
            variant = session.get(ServiceVariant, svc.variant_id) if svc.variant_id else None
            out.append(
                PendingConsumption(
                    appointment_service_id=svc.id,
                    invoice_line_id=None,
                    service_id=svc.service_id,
                    service_name=service.name if service else "",
                    variant_label=variant.label if variant else None,
                    service_date=t.service_date,
                    staff_name=staff.get(appt.staff_id) if appt.staff_id else None,
                    reference=str(appt.id)[:8],
                    has_approved_mapping=bool(comps),
                )
            )
    return trigger, out


# --------------------------------------------------------------------------- retail sale posting
def _unit_size(base_unit: str, pack_size: Decimal | None) -> Decimal | None:
    if base_unit in ("piece", "kit"):
        return Decimal(1)
    return pack_size if pack_size and pack_size > 0 else None


def _paid_in_full(session: Session, invoice: Invoice) -> bool:
    paid = session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.invoice_id == invoice.id, Payment.kind == "payment"
        )
    )
    return Decimal(paid or 0) >= invoice.total


def posting_status(session: Session, org: uuid.UUID, invoice: Invoice) -> PostingResult:
    rule = inv.settings_row(session, org)
    lines = list(
        session.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id == invoice.id, InvoiceLine.line_type == "product")
            .order_by(InvoiceLine.sort_order)
        )
    )
    posted = {
        p.invoice_line_id: p
        for p in session.scalars(
            select(InvoiceStockPosting).where(InvoiceStockPosting.invoice_id == invoice.id)
        )
    }
    out: list[PostingLineRead] = []
    for ln in lines:
        p = posted.get(ln.id)
        if p is not None:
            out.append(
                PostingLineRead(
                    invoice_line_id=ln.id,
                    product_id=ln.product_id,
                    description=ln.description,
                    status=p.status,
                    quantity=p.quantity,
                )
            )
        elif ln.product_id is None:
            out.append(
                PostingLineRead(
                    invoice_line_id=ln.id,
                    product_id=None,
                    description=ln.description,
                    status="unlinked",
                    quantity=None,
                )
            )
        else:
            facts = inv.product_facts(session, org, ln.product_id)
            size = _unit_size(facts.base_unit, facts.pack_size)
            out.append(
                PostingLineRead(
                    invoice_line_id=ln.id,
                    product_id=ln.product_id,
                    description=ln.description,
                    status="pending" if size is not None else "pack_size_missing",
                    quantity=(ln.quantity * size).quantize(Decimal("0.001"))
                    if size is not None
                    else None,
                )
            )
    return PostingResult(
        invoice_id=invoice.id,
        rule=rule.retail_stock_posting if rule else None,
        lines=out,
    )


def post_invoice_stock(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    invoice: Invoice,
    *,
    mode: str,
) -> PostingResult:
    """Take stock for the linked retail lines of an issued invoice.

    mode: 'manual' (an explicit action by someone with inventory.adjust), or the configured automatic rule
    ('on_invoice' / 'on_full_payment'), which only acts when it equals the owner's setting.
    """
    if invoice.status != "issued":
        raise inv.StockError("A cancelled invoice cannot take stock.")
    settings = inv.settings_row(session, org)
    rule = settings.retail_stock_posting if settings else None
    if mode == "manual":
        inv.require(ctx, Perm.INVENTORY_ADJUST, org, invoice.branch_id)
    else:
        if rule != mode:
            return posting_status(session, org, invoice)
        if mode == "on_full_payment" and not _paid_in_full(session, invoice):
            return posting_status(session, org, invoice)
    lines = list(
        session.scalars(
            select(InvoiceLine).where(
                InvoiceLine.invoice_id == invoice.id,
                InvoiceLine.line_type == "product",
                InvoiceLine.product_id.is_not(None),
            )
        )
    )
    for ln in lines:
        if session.scalar(
            select(func.count())
            .select_from(InvoiceStockPosting)
            .where(InvoiceStockPosting.invoice_line_id == ln.id)
        ):
            continue
        assert ln.product_id is not None  # noqa: S101
        facts = inv.product_facts(session, org, ln.product_id)
        size = _unit_size(facts.base_unit, facts.pack_size)
        if size is None:
            continue  # reported as pack_size_missing; never guessed
        base = ln.quantity * size
        key = f"sale:{ln.id}"
        movement_hash = inv.stable_hash({"line": str(ln.id), "qty": str(base)})
        try:
            with session.begin_nested():
                movement = inv.add_movement(
                    session,
                    ctx,
                    org,
                    invoice.branch_id,
                    facts,
                    movement_type="sale",
                    base_quantity=-base,
                    entered_quantity=base,
                    entered_unit=facts.base_unit,
                    key=key,
                    line_no=1,
                    request_hash=movement_hash,
                    reference_type="invoice",
                    reference_id=invoice.id,
                )
                session.add(
                    InvoiceStockPosting(
                        id=uuid.uuid4(),
                        organization_id=org,
                        branch_id=invoice.branch_id,
                        invoice_id=invoice.id,
                        invoice_line_id=ln.id,
                        product_id=ln.product_id,
                        quantity=base,
                        rule=mode,
                        posted_by=ctx.profile_id,
                        movement_id=movement.id,
                    )
                )
                session.flush()
        except IntegrityError:
            continue  # a concurrent request posted it first: exactly one deduction exists
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="stock.sale_posted",
            resource_type="invoice",
            resource_id=invoice.id,
            organization_id=org,
            branch_id=invoice.branch_id,
            metadata={
                "invoice_number": invoice.invoice_number,
                "product_id": str(ln.product_id),
                "quantity": str(base),
                "rule": mode,
            },
        )
    return posting_status(session, org, invoice)


def reverse_invoice_stock(
    session: Session, ctx: AuthContext, org: uuid.UUID, invoice: Invoice
) -> int:
    """Give back the stock a retail posting took (used when the invoice is cancelled). Returns lines reversed."""
    count = 0
    postings = list(
        session.scalars(
            select(InvoiceStockPosting).where(
                InvoiceStockPosting.invoice_id == invoice.id, InvoiceStockPosting.status == "posted"
            )
        )
    )
    for p in postings:
        original = session.get(inv.StockMovement, p.movement_id)
        assert original is not None  # noqa: S101
        facts = inv.product_facts(session, org, p.product_id)
        with session.begin_nested():
            reversal = inv.add_movement(
                session,
                ctx,
                org,
                invoice.branch_id,
                facts,
                movement_type="reversal",
                base_quantity=-original.quantity,
                entered_quantity=original.entered_quantity,
                entered_unit=original.entered_unit,
                key=f"sale-rev:{p.invoice_line_id}",
                line_no=1,
                request_hash=inv.stable_hash({"reverse": str(p.invoice_line_id)}),
                reason=f"Invoice {invoice.invoice_number} cancelled",
                reference_type="invoice",
                reference_id=invoice.id,
                reverses=original.id,
            )
            p.status = "reversed"
            p.reversed_by = ctx.profile_id
            p.reversed_at = datetime.now(UTC)
            p.reversal_movement_id = reversal.id
            session.flush()
        count += 1
    if count:
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="stock.sale_reversed",
            resource_type="invoice",
            resource_id=invoice.id,
            organization_id=org,
            branch_id=invoice.branch_id,
            metadata={"invoice_number": invoice.invoice_number, "lines": count},
        )
    return count

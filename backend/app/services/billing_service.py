"""Billing: pricing, invoices, payments, refunds, cancellation, membership cards and collection summaries.

Rules that must hold are enforced twice: here (clear errors) and in PostgreSQL (constraints, triggers and row-level
security from migration 0005), so a missed check in this file cannot corrupt the ledger.

Nothing unresolved is decided here. A missing GST rate, an unpublished price, an "onwards" price or a member price
shown as "NA" produces an explicit blocking issue instead of a guessed number.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import case, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.core.permissions import Perm
from app.models import (
    Appointment,
    AppointmentService,
    BillingSettings,
    Branch,
    BranchTaxSettings,
    CashClosingCheck,
    CashReconciliation,
    Customer,
    FinanceBranchSettings,
    Invoice,
    InvoiceLine,
    MembershipCard,
    Payment,
    Service,
    ServiceCategory,
    ServiceVariant,
    StaffMember,
)
from app.repositories.branches import BranchRepository
from app.schemas.billing import (
    BillingSettingsRead,
    BillingSettingsWrite,
    CollectionSummary,
    InvoiceCreate,
    InvoiceLineRead,
    InvoicePreview,
    InvoiceRead,
    InvoiceSummary,
    LineIn,
    MembershipRead,
    MembershipStatus,
    MethodTotals,
    PaymentIn,
    PaymentRead,
    PosCatalogue,
    PosService,
    PosVariant,
    PreviewIssue,
    PreviewLine,
    PreviewSale,
    ReconciliationRead,
    SaleIn,
    TaxSettingsRead,
    TaxSettingsWrite,
)
from app.services.audit_service import record_audit_event
from app.services.billing_math import (
    ZERO,
    DiscountTooLargeError,
    PriceDecision,
    decide_price,
    line_amounts,
    money,
    percent_of,
)
from app.services.customer_directory_service import link_to_creator_branches

DEFAULT_MEMBERSHIP_FEE = Decimal(
    "100.00"
)  # confirmed by the owner; a billing setting can change it
BILLABLE_APPOINTMENT_STATUSES = ("IN_PROGRESS", "COMPLETED")
FORBIDDEN_ISSUES = {
    "discount_not_permitted",
    "price_override_not_permitted",
    "discount_limit_exceeded",
    "discount_limit_not_configured",
}


class InvoiceBlockedError(UnprocessableError):
    code = "invoice_blocked"
    message = "This invoice cannot be issued yet."


class IdempotencyKeyReusedError(ConflictError):
    code = "idempotency_key_reused"
    message = "That idempotency key was already used for a different request."


class MembershipExistsError(ConflictError):
    code = "membership_exists"
    message = "This customer already has an active membership card."


class AppointmentInvoicedError(ConflictError):
    code = "appointment_already_invoiced"
    message = "This appointment already has an invoice."


class PaymentError(UnprocessableError):
    code = "payment_invalid"
    message = "The payment could not be recorded."


def require(ctx: AuthContext, permission: str, org: uuid.UUID, branch_id: uuid.UUID) -> None:
    if not ctx.has_permission(permission, org, branch_id):
        raise ForbiddenError()


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _branch(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    if not BranchRepository(session).belongs_to_organization(org, branch_id):
        raise NotFoundError()
    branch = session.get(Branch, branch_id)
    if branch is None:
        raise NotFoundError()
    return branch


def _translate(exc: DBAPIError) -> AppError:
    """Map a database refusal to a safe API error without leaking constraint or table names."""
    code = getattr(getattr(exc, "orig", None), "sqlstate", None)
    if code == "42501":
        return ForbiddenError()
    if code == "23514":
        message = str(getattr(getattr(exc.orig, "diag", None), "message_primary", "") or "")
        safe = {
            "payment exceeds the amount due": "The payment is more than the amount still due.",
            "refund exceeds the amount received": "The refund is more than the amount received.",
            "this invoice is not open for payments": "This invoice is not open for payments.",
            "refund the received payments before cancelling the invoice": (
                "Refund the received payments before cancelling the invoice."
            ),
        }
        return ConflictError(safe.get(message, "The change breaks a billing rule."))
    return ConflictError("The billing change could not be saved.")


# --------------------------------------------------------------------------- settings
def settings_row(session: Session, org: uuid.UUID) -> BillingSettings | None:
    return session.get(BillingSettings, org)


def _branch_limits(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID
) -> FinanceBranchSettings | None:
    """Branch overrides of the discount/refund limits (Phase 8). Readable by every organization member."""
    return session.get(FinanceBranchSettings, (org, branch_id))


def lacks_override(
    ctx: AuthContext, override_permission: str, org: uuid.UUID, branch_id: uuid.UUID
) -> bool:
    """True when the caller may NOT go past the configured limit for this kind of action at this branch.

    Owner decision (role consolidation, T-96): the discount and refund limits apply to every Manager and every Staff
    member with billing access. Only the Owner holds the override permissions (`discount.override`,
    `refund.override`). Until the Owner has configured a limit, a caller without the override cannot approve that kind
    of transaction at all.
    """
    return not ctx.has_permission(override_permission, org, branch_id)


def read_settings(session: Session, org: uuid.UUID) -> BillingSettingsRead:
    row = settings_row(session, org)
    return BillingSettingsRead(
        membership_fee=row.membership_fee if row else DEFAULT_MEMBERSHIP_FEE,
        membership_fee_is_default=row is None,
        membership_branch_scope=row.membership_branch_scope if row else None,
        membership_fee_tax=row.membership_fee_tax if row else None,
        allow_outstanding_balance=bool(row and row.allow_outstanding_balance),
        discount_limit_percent=row.discount_limit_percent if row else None,
        refund_limit_amount=row.refund_limit_amount if row else None,
    )


def write_settings(
    session: Session, ctx: AuthContext, org: uuid.UUID, body: BillingSettingsWrite
) -> BillingSettingsRead:
    if not ctx.has_permission(Perm.BILLING_CONFIGURE, org, None):
        raise ForbiddenError()
    row = settings_row(session, org)
    before = read_settings(session, org).model_dump(mode="json")
    if row is None:
        row = BillingSettings(organization_id=org)
        session.add(row)
    if body.membership_fee is not None:
        row.membership_fee = money(body.membership_fee)
    if body.membership_branch_scope is not None:
        row.membership_branch_scope = body.membership_branch_scope
    if body.membership_fee_tax is not None:
        row.membership_fee_tax = body.membership_fee_tax
    if body.allow_outstanding_balance is not None:
        row.allow_outstanding_balance = body.allow_outstanding_balance
    if body.discount_limit_percent is not None:
        row.discount_limit_percent = body.discount_limit_percent
    if body.clear_discount_limit:
        row.discount_limit_percent = None
    if body.refund_limit_amount is not None:
        row.refund_limit_amount = money(body.refund_limit_amount)
    if body.clear_refund_limit:
        row.refund_limit_amount = None
    row.updated_by = ctx.profile_id
    session.flush()
    session.refresh(row)
    after = read_settings(session, org)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="billing.settings_changed",
        resource_type="billing_settings",
        resource_id=org,
        organization_id=org,
        metadata={"before": before, "after": after.model_dump(mode="json")},
    )
    return after


def _registration_missing(tax: BranchTaxSettings | None) -> bool:
    """A branch that charges GST (rate above zero) must show its registration number on the invoice.

    A deliberately zero rate does not need one. This is a team safeguard, not an owner decision (see T-59).
    """
    return bool(
        tax
        and tax.tax_rate_percent is not None
        and tax.tax_rate_percent > 0
        and not tax.gst_registration_number
    )


def read_tax(session: Session, org: uuid.UUID, branch_id: uuid.UUID) -> TaxSettingsRead:
    _branch(session, org, branch_id)
    row = session.get(BranchTaxSettings, branch_id)
    return TaxSettingsRead(
        branch_id=branch_id,
        legal_name=row.legal_name if row else None,
        address=row.address if row else None,
        gst_registration_number=row.gst_registration_number if row else None,
        tax_rate_percent=row.tax_rate_percent if row else None,
        configured=bool(row and row.tax_rate_percent is not None),
    )


def write_tax(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: TaxSettingsWrite,
) -> TaxSettingsRead:
    require(ctx, Perm.BILLING_CONFIGURE, org, branch_id)
    _branch(session, org, branch_id)
    before = read_tax(session, org, branch_id).model_dump(mode="json")
    row = session.get(BranchTaxSettings, branch_id)
    if row is None:
        row = BranchTaxSettings(organization_id=org, branch_id=branch_id)
        session.add(row)
    for field in body.model_fields_set:
        setattr(row, field, getattr(body, field))
    row.updated_by = ctx.profile_id
    session.flush()
    after = read_tax(session, org, branch_id)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="billing.tax_settings_changed",
        resource_type="branch_tax_settings",
        resource_id=branch_id,
        organization_id=org,
        branch_id=branch_id,
        metadata={"before": before, "after": after.model_dump(mode="json")},
    )
    return after


# --------------------------------------------------------------------------- membership lookups
def active_card(session: Session, org: uuid.UUID, customer_id: uuid.UUID) -> MembershipCard | None:
    return session.scalars(
        select(MembershipCard).where(
            MembershipCard.organization_id == org,
            MembershipCard.customer_id == customer_id,
            MembershipCard.status == "active",
        )
    ).first()


def card_valid_at(
    session: Session, org: uuid.UUID, card: MembershipCard | None, branch_id: uuid.UUID
) -> bool:
    """Is the card honoured at this branch? Decided by the owner's setting (open question P6-14).

    No setting means no card could have been issued (issuing is blocked), so the stricter reading is used for
    the unreachable case: the issuing branch only.
    """
    if card is None:
        return False
    row = settings_row(session, org)
    scope = row.membership_branch_scope if row else None
    if scope == "all_branches":
        return True
    return card.issued_branch_id == branch_id


def _names(
    session: Session, org: uuid.UUID, ids: Iterable[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    wanted = sorted({i for i in ids if i is not None}, key=str)
    if not wanted:
        return {}
    rows = session.execute(
        text("SELECT id, full_name FROM salonos_private.profile_display_names(:o, :ids)"),
        {"o": org, "ids": wanted},
    ).all()
    return {r[0]: r[1] for r in rows}


def _card_read(session: Session, org: uuid.UUID, card: MembershipCard) -> MembershipRead:
    number = session.scalar(select(Invoice.invoice_number).where(Invoice.id == card.invoice_id))
    names = _names(session, org, [card.issued_by])
    return MembershipRead(
        id=card.id,
        customer_id=card.customer_id,
        invoice_id=card.invoice_id,
        invoice_number=number,
        issued_branch_id=card.issued_branch_id,
        status=card.status,
        issued_at=card.issued_at,
        issued_by=card.issued_by,
        issued_by_name=names.get(card.issued_by),
        revoked_at=card.revoked_at,
        revoke_reason=card.revoke_reason,
    )


def membership_status(session: Session, org: uuid.UUID, customer_id: uuid.UUID) -> MembershipStatus:
    card = active_card(session, org, customer_id)
    return MembershipStatus(
        customer_id=customer_id,
        is_member=card is not None,
        card=_card_read(session, org, card) if card else None,
    )


# --------------------------------------------------------------------------- pricing and preview
class _Resolved:
    """One priced line, ready to be stored."""

    def __init__(self, index: int, raw: LineIn, variant: ServiceVariant, service: Service) -> None:
        self.index = index
        self.raw = raw
        self.variant = variant
        self.service = service
        self.decision: PriceDecision | None = None
        self.discount = ZERO
        self.discount_reason: str | None = None
        self.amounts: Any = None
        self.started_at: datetime | None = None
        self.ended_at: datetime | None = None
        self.issue_codes: list[str] = []


class _Sale:
    """One retail product sold with the bill, priced like everything else: GST is inside the typed price."""

    def __init__(self, index: int, raw: SaleIn) -> None:
        self.index = index
        self.raw = raw
        self.amounts: Any = None


class _Evaluation:
    def __init__(self) -> None:
        self.issues: list[PreviewIssue] = []
        self.lines: list[_Resolved] = []
        self.sales: list[_Sale] = []
        self.is_member = False
        self.rate: Decimal | None = None
        self.subtotal: Decimal | None = None
        self.discount_total: Decimal | None = None
        self.total: Decimal | None = None
        self.tax_total: Decimal | None = None
        self.customer: Customer | None = None
        self.appointment: Appointment | None = None

    def issue(self, code: str, message: str, line_index: int | None = None) -> None:
        self.issues.append(PreviewIssue(code=code, message=message, line_index=line_index))


def _variant_description(service: Service, variant: ServiceVariant) -> str:
    label = (variant.label or "").strip()
    return f"{service.name} - {label}"[:300] if label else service.name[:300]


def _appointment_lines(
    session: Session,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    appointment: Appointment,
    ev: _Evaluation,
) -> list[LineIn]:
    rows = session.scalars(
        select(AppointmentService)
        .where(
            AppointmentService.organization_id == org,
            AppointmentService.appointment_id == appointment.id,
            AppointmentService.is_active.is_(True),
        )
        .order_by(AppointmentService.sort_order)
    ).all()
    lines: list[LineIn] = []
    for index, row in enumerate(rows):
        variant_id = row.variant_id
        if variant_id is None:
            variants = session.scalars(
                select(ServiceVariant).where(
                    ServiceVariant.service_id == row.service_id, ServiceVariant.status == "active"
                )
            ).all()
            if len(variants) != 1:
                ev.issue(
                    "variant_required",
                    "A service on this appointment has no chosen option; add it manually with its option.",
                    index,
                )
                continue
            variant_id = variants[0].id
        lines.append(LineIn(variant_id=variant_id, staff_id=appointment.staff_id))
    return lines


def evaluate(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: InvoiceCreate,
) -> _Evaluation:
    """Price a request without saving anything. Used by the preview and, again, by issuing."""
    ev = _Evaluation()
    tax = session.get(BranchTaxSettings, branch_id)
    ev.rate = tax.tax_rate_percent if tax else None
    if ev.rate is None:
        ev.issue(
            "tax_not_configured",
            "GST is not configured for this branch. An owner must set the tax rate in Billing settings "
            "before invoices can be issued.",
        )
    elif _registration_missing(tax):
        ev.issue(
            "gst_registration_missing",
            "This branch charges GST but has no GST registration number. An owner must enter it in "
            "Billing settings before invoices can be issued.",
        )

    customer_id = body.customer_id
    if body.appointment_id is not None:
        appointment = session.scalars(
            select(Appointment).where(
                Appointment.organization_id == org, Appointment.id == body.appointment_id
            )
        ).first()
        if appointment is None or appointment.branch_id != branch_id:
            raise NotFoundError()
        ev.appointment = appointment
        if appointment.status not in BILLABLE_APPOINTMENT_STATUSES:
            ev.issue(
                "appointment_not_billable",
                "Only an appointment that is in progress or completed can be billed.",
            )
        if customer_id is not None and customer_id != appointment.customer_id:
            ev.issue("customer_mismatch", "The customer does not match the appointment.")
        customer_id = appointment.customer_id
        already = session.scalar(
            select(func.count())
            .select_from(Invoice)
            .where(
                Invoice.organization_id == org,
                Invoice.appointment_id == appointment.id,
                Invoice.status == "issued",
            )
        )
        if already:
            ev.issue("appointment_already_invoiced", "This appointment already has an invoice.")
    if customer_id is not None:
        customer = session.scalars(
            select(Customer).where(Customer.organization_id == org, Customer.id == customer_id)
        ).first()
        if customer is None:
            raise NotFoundError()
        ev.customer = customer
        card = active_card(session, org, customer_id)
        ev.is_member = card_valid_at(session, org, card, branch_id)

    settings = settings_row(session, org)
    limit_percent = settings.discount_limit_percent if settings else None
    # Phase 8: a branch override (finance branch settings) replaces the organization's discount limit there.
    branch_limits = _branch_limits(session, org, branch_id)
    if branch_limits is not None and branch_limits.discount_limit_percent is not None:
        limit_percent = branch_limits.discount_limit_percent
    raw_lines = list(body.lines)
    if not raw_lines and ev.appointment is not None:
        raw_lines = _appointment_lines(session, org, branch_id, ev.appointment, ev)
    if not raw_lines and not body.sales:
        ev.issue("no_lines", "Add at least one service or product.")

    can_discount = ctx.has_permission(Perm.DISCOUNT_APPLY, org, branch_id)
    can_override_discount = ctx.has_permission(Perm.DISCOUNT_OVERRIDE, org, branch_id)
    can_override_price = ctx.has_permission(Perm.INVOICE_PRICE_OVERRIDE, org, branch_id)

    for index, raw in enumerate(raw_lines):
        row = session.execute(
            select(ServiceVariant, Service)
            .join(Service, Service.id == ServiceVariant.service_id)
            .where(ServiceVariant.organization_id == org, ServiceVariant.id == raw.variant_id)
        ).first()
        if row is None:
            ev.issue("service_not_found", "A selected service could not be found.", index)
            continue
        variant, service = row
        line = _Resolved(index, raw, variant, service)
        if variant.status != "active" or service.status != "active":
            ev.issue("service_not_billable", f"{service.name} is not an active service.", index)
        if raw.staff_id is not None:
            staff_ok = session.scalar(
                select(func.count())
                .select_from(StaffMember)
                .where(StaffMember.organization_id == org, StaffMember.id == raw.staff_id)
            )
            if not staff_ok:
                ev.issue("staff_not_found", "The selected stylist could not be found.", index)
        # One menu and one price for every branch (branch overrides are retired, master prompt 3.1).
        regular = variant.regular_price
        member = variant.member_price
        available = True
        base = decide_price(
            regular=regular,
            member=member,
            member_available=variant.member_available,
            is_starting_price=variant.is_starting_price,
            is_member=ev.is_member,
            available_at_branch=available,
            accept_regular=raw.accept_regular_price,
        )
        decision = decide_price(
            regular=regular,
            member=member,
            member_available=variant.member_available,
            is_starting_price=variant.is_starting_price,
            is_member=ev.is_member,
            available_at_branch=available,
            accept_regular=raw.accept_regular_price,
            manual_price=raw.unit_price,
        )
        if raw.unit_price is not None and base.status == "ok" and not can_override_price:
            ev.issue(
                "price_override_not_permitted",
                "You cannot change a price that is already published for this service.",
                index,
            )
        line.decision = decision
        if decision.status != "ok":
            ev.issue(
                decision.code or "price_unresolved", decision.message or "Price needed.", index
            )
        ev.lines.append(line)
        if decision.status == "ok" and decision.unit_price is not None and ev.rate is not None:
            gross = money(decision.unit_price * raw.quantity)
            if raw.discount_amount is not None:
                discount = money(raw.discount_amount)
            elif raw.discount_percent is not None:
                discount = percent_of(gross, raw.discount_percent)
            else:
                discount = ZERO
            if discount > ZERO:
                if not can_discount:
                    ev.issue("discount_not_permitted", "You cannot apply discounts.", index)
                elif limit_percent is None and not can_override_discount:
                    ev.issue(
                        "discount_limit_not_configured",
                        "No discount limit has been configured yet; the owner must apply this discount.",
                        index,
                    )
                elif (
                    limit_percent is not None
                    and gross > ZERO
                    and discount * 100 > gross * limit_percent
                    and not can_override_discount
                ):
                    ev.issue(
                        "discount_limit_exceeded",
                        f"This discount is above the configured limit of {limit_percent}%.",
                        index,
                    )
            try:
                line.amounts = line_amounts(decision.unit_price, raw.quantity, discount, ev.rate)
            except DiscountTooLargeError:
                ev.issue(
                    "discount_too_large", "The discount is more than the line is worth.", index
                )
                continue
            line.discount = discount
            line.discount_reason = raw.discount_reason
    if ev.appointment is not None:
        for line in ev.lines:
            line.started_at = ev.appointment.started_at
            line.ended_at = ev.appointment.completed_at
    for index, sale_in in enumerate(body.sales):
        sale = _Sale(index, sale_in)
        ev.sales.append(sale)
        if sale_in.product_id is not None:
            sellable = session.scalar(
                text("SELECT salonos_private.sellable_product(:o, :p)"),
                {"o": org, "p": sale_in.product_id},
            )
            if not sellable:
                ev.issue(
                    "product_not_sellable",
                    "The selected product is not an active retail product.",
                    index,
                )
                continue
        if ev.rate is not None:
            sale.amounts = line_amounts(sale_in.unit_price, sale_in.quantity, ZERO, ev.rate)
    everything: list[Any] = [*ev.lines, *ev.sales]
    complete = bool(everything) and all(item.amounts is not None for item in everything)
    if complete:
        ev.subtotal = sum((item.amounts.gross for item in everything), ZERO)
        ev.discount_total = sum((item.amounts.discount for item in everything), ZERO)
        ev.total = sum((item.amounts.net for item in everything), ZERO)
        ev.tax_total = sum((item.amounts.tax for item in everything), ZERO)
    return ev


def preview(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, body: InvoiceCreate
) -> InvoicePreview:
    require(ctx, Perm.INVOICE_CREATE, org, branch_id)
    _branch(session, org, branch_id)
    ev = evaluate(session, ctx, org, branch_id, body)
    settings = settings_row(session, org)
    lines = []
    for line in ev.lines:
        d = line.decision
        a = line.amounts
        lines.append(
            PreviewLine(
                index=line.index,
                variant_id=line.variant.id,
                service_id=line.service.id,
                description=_variant_description(line.service, line.variant),
                quantity=line.raw.quantity,
                price_basis=d.basis if d else None,
                unit_price=d.unit_price if d and d.status == "ok" else None,
                gross_amount=a.gross if a else None,
                discount_amount=a.discount if a else None,
                net_amount=a.net if a else None,
                tax_amount=a.tax if a else None,
                staff_id=line.raw.staff_id,
                status=d.status if d else "unavailable",
                code=d.code if d else None,
                message=d.message if d else None,
                regular_price=d.regular_price if d else None,
            )
        )
    return InvoicePreview(
        customer_id=ev.customer.id if ev.customer else None,
        is_member=ev.is_member,
        tax_rate_percent=ev.rate,
        lines=lines,
        sales=[
            PreviewSale(
                index=s.index,
                description=s.raw.description,
                quantity=s.raw.quantity,
                unit_price=s.raw.unit_price,
                net_amount=s.amounts.net if s.amounts else None,
                tax_amount=s.amounts.tax if s.amounts else None,
            )
            for s in ev.sales
        ],
        subtotal=ev.subtotal,
        discount_total=ev.discount_total,
        total=ev.total,
        tax_total=ev.tax_total,
        issues=ev.issues,
        can_issue=not ev.issues and ev.total is not None,
        allow_outstanding_balance=bool(settings and settings.allow_outstanding_balance),
    )


def pos_catalogue(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID | None,
) -> PosCatalogue:
    require(ctx, Perm.INVOICE_CREATE, org, branch_id)
    _branch(session, org, branch_id)
    card = active_card(session, org, customer_id) if customer_id is not None else None
    is_member = card_valid_at(session, org, card, branch_id)
    tax = session.get(BranchTaxSettings, branch_id)
    rows = session.execute(
        select(Service, ServiceCategory.name)
        .outerjoin(ServiceCategory, ServiceCategory.id == Service.category_id)
        .where(Service.organization_id == org, Service.status == "active")
        .order_by(ServiceCategory.name, Service.name)
    ).all()
    services: list[PosService] = []
    for service, category in rows:
        variants: list[PosVariant] = []
        for v in service.variants:
            if v.status != "active":
                continue
            regular = v.regular_price
            member = v.member_price
            d = decide_price(
                regular=regular,
                member=member,
                member_available=v.member_available,
                is_starting_price=v.is_starting_price,
                is_member=is_member,
                available_at_branch=True,
            )
            variants.append(
                PosVariant(
                    variant_id=v.id,
                    label=v.label,
                    regular_price=regular,
                    member_price=member if v.member_available else None,
                    member_available=v.member_available,
                    is_starting_price=v.is_starting_price,
                    price_status=d.status,
                    price_code=d.code,
                    price_message=d.message,
                    unit_price=d.unit_price if d.status == "ok" else None,
                )
            )
        if variants:
            services.append(
                PosService(
                    service_id=service.id,
                    name=service.name,
                    category=category,
                    audience=service.audience,
                    variants=variants,
                )
            )
    return PosCatalogue(
        is_member=is_member,
        card_not_valid_here=card is not None and not is_member,
        tax_configured=bool(
            tax and tax.tax_rate_percent is not None and not _registration_missing(tax)
        ),
        services=services,
    )


# --------------------------------------------------------------------------- reading invoices
def _sums(
    session: Session, invoice_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    if not invoice_ids:
        return {}
    rows = session.execute(
        select(
            Payment.invoice_id,
            func.coalesce(func.sum(case((Payment.kind == "payment", Payment.amount), else_=0)), 0),
            func.coalesce(func.sum(case((Payment.kind == "refund", Payment.amount), else_=0)), 0),
        )
        .where(Payment.invoice_id.in_(invoice_ids))
        .group_by(Payment.invoice_id)
    ).all()
    return {r[0]: (Decimal(r[1]), Decimal(r[2])) for r in rows}


def _payment_status(invoice: Invoice, paid: Decimal, refunded: Decimal) -> str:
    if refunded > 0:
        return "refunded" if refunded >= paid else "partially_refunded"
    if paid <= 0:
        return "unpaid"
    return "paid" if paid >= invoice.total else "partial"


def _summary_fields(invoice: Invoice, paid: Decimal, refunded: Decimal) -> dict[str, Any]:
    balance = money(invoice.total - paid) if invoice.status == "issued" else ZERO
    return {
        "id": invoice.id,
        "branch_id": invoice.branch_id,
        "invoice_number": invoice.invoice_number,
        "kind": invoice.kind,
        "status": invoice.status,
        "customer_id": invoice.customer_id,
        "customer_name": str(invoice.customer_snapshot.get("full_name", "")),
        "issued_at": invoice.issued_at,
        "total": invoice.total,
        "amount_paid": paid,
        "amount_refunded": refunded,
        "balance_due": balance,
        "payment_status": _payment_status(invoice, paid, refunded),
        "member_pricing_applied": invoice.member_pricing_applied,
    }


def get_invoice(
    session: Session, ctx: AuthContext, org: uuid.UUID, invoice_id: uuid.UUID
) -> Invoice:
    invoice = session.scalars(
        select(Invoice).where(Invoice.organization_id == org, Invoice.id == invoice_id)
    ).first()
    # RLS already hides other branches; the second check keeps the rule visible and testable here.
    if invoice is None or not ctx.has_permission(Perm.INVOICE_READ, org, invoice.branch_id):
        raise NotFoundError()
    return invoice


def to_read(session: Session, org: uuid.UUID, invoice: Invoice) -> InvoiceRead:
    lines = list(
        session.scalars(
            select(InvoiceLine)
            .where(InvoiceLine.invoice_id == invoice.id)
            .order_by(InvoiceLine.sort_order)
        )
    )
    payments = list(
        session.scalars(
            select(Payment)
            .where(Payment.invoice_id == invoice.id)
            .order_by(Payment.recorded_at, Payment.line_no)
        )
    )
    paid, refunded = _sums(session, [invoice.id]).get(invoice.id, (ZERO, ZERO))
    names = _names(
        session,
        org,
        [invoice.issued_by, *[p.recorded_by for p in payments], *[ln.discount_by for ln in lines]],
    )
    staff = {
        s.id: s.full_name
        for s in session.scalars(
            select(StaffMember).where(
                StaffMember.id.in_([ln.staff_id for ln in lines if ln.staff_id is not None])
            )
        )
    }
    line_reads = []
    for ln in lines:
        read = InvoiceLineRead.model_validate(ln)
        read.discount_by_name = names.get(ln.discount_by) if ln.discount_by else None
        read.staff_name = staff.get(ln.staff_id) if ln.staff_id else None
        line_reads.append(read)
    payment_reads = []
    for p in payments:
        pr = PaymentRead.model_validate(p)
        pr.recorded_by_name = names.get(p.recorded_by)
        payment_reads.append(pr)
    return InvoiceRead(
        **_summary_fields(invoice, paid, refunded),
        appointment_id=invoice.appointment_id,
        currency=invoice.currency,
        subtotal=invoice.subtotal,
        discount_total=invoice.discount_total,
        taxable_total=invoice.taxable_total,
        tax_total=invoice.tax_total,
        tax_rate_percent=invoice.tax_rate_percent,
        tax_treatment=invoice.tax_treatment,
        service_total=sum((ln.net_amount for ln in lines if ln.line_type != "product"), ZERO),
        sales_total=sum((ln.net_amount for ln in lines if ln.line_type == "product"), ZERO),
        client_feedback=invoice.client_feedback,
        client_source=invoice.client_source,
        seller=invoice.seller_snapshot,
        customer=invoice.customer_snapshot,
        note=invoice.note,
        issued_by=invoice.issued_by,
        issued_by_name=names.get(invoice.issued_by),
        cancelled_at=invoice.cancelled_at,
        cancelled_by=invoice.cancelled_by,
        cancel_reason=invoice.cancel_reason,
        lines=line_reads,
        payments=payment_reads,
    )


def list_invoices(
    session: Session,
    org: uuid.UUID,
    *,
    branch_id: uuid.UUID | None,
    customer_id: uuid.UUID | None,
    status: str | None,
    q: str | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[InvoiceSummary], int]:
    conditions = [Invoice.organization_id == org]
    if branch_id is not None:
        conditions.append(Invoice.branch_id == branch_id)
    if customer_id is not None:
        conditions.append(Invoice.customer_id == customer_id)
    if status:
        conditions.append(Invoice.status == status)
    if q:
        conditions.append(Invoice.invoice_number.ilike(f"%{q.strip()}%"))
    if start is not None:
        conditions.append(Invoice.issued_at >= start)
    if end is not None:
        conditions.append(Invoice.issued_at < end)
    total = session.scalar(select(func.count()).select_from(Invoice).where(*conditions)) or 0
    rows = session.scalars(
        select(Invoice)
        .where(*conditions)
        .order_by(Invoice.issued_at.desc(), Invoice.id)
        .limit(limit)
        .offset(offset)
    ).all()
    sums = _sums(session, [r.id for r in rows])
    items = [InvoiceSummary(**_summary_fields(r, *sums.get(r.id, (ZERO, ZERO)))) for r in rows]
    return items, int(total)


# --------------------------------------------------------------------------- writing
def _existing_by_key(session: Session, org: uuid.UUID, key: str) -> Invoice | None:
    return session.scalars(
        select(Invoice).where(Invoice.organization_id == org, Invoice.idempotency_key == key)
    ).first()


def _snapshots(
    branch: Branch, tax: BranchTaxSettings | None, customer: Customer
) -> tuple[dict[str, Any], dict[str, Any]]:
    seller = {
        "branch_name": branch.name,
        "branch_code": branch.branch_code,
        "legal_name": tax.legal_name if tax else None,
        "address": (tax.address if tax and tax.address else branch.address),
        "city": branch.city,
        "state": branch.state,
        "gst_registration_number": tax.gst_registration_number if tax else None,
        "timezone": branch.timezone,
    }
    buyer = {
        "full_name": customer.full_name,
        "phone": customer.phone,
        "customer_id": str(customer.id),
    }
    return seller, buyer


def _check_payments(payments: list[PaymentIn]) -> Decimal:
    return sum((money(p.amount) for p in payments), ZERO)


def _insert_payments(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    invoice: Invoice,
    payments: list[PaymentIn],
    key: str,
    request_hash: str,
    start_line: int = 1,
) -> None:
    for offset, p in enumerate(payments):
        session.add(
            Payment(
                id=uuid.uuid4(),
                organization_id=org,
                branch_id=invoice.branch_id,
                invoice_id=invoice.id,
                kind="payment",
                method=p.method,
                amount=money(p.amount),
                reference=p.reference,
                line_no=start_line + offset,
                idempotency_key=key,
                request_hash=request_hash,
                recorded_by=ctx.profile_id,
            )
        )
        session.flush()  # one statement per row so the ledger trigger sees the previous rows


def _audit_payments(
    session: Session, ctx: AuthContext, org: uuid.UUID, invoice: Invoice, payments: list[PaymentIn]
) -> None:
    for p in payments:
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="payment.recorded",
            resource_type="invoice",
            resource_id=invoice.id,
            organization_id=org,
            branch_id=invoice.branch_id,
            metadata={
                "invoice_number": invoice.invoice_number,
                "method": p.method,
                "amount": str(money(p.amount)),
            },
        )


def _stock_after(
    session: Session, ctx: AuthContext, org: uuid.UUID, invoice: Invoice, modes: tuple[str, ...]
) -> None:
    """Retail stock follows the owner's configured posting rule (inventory settings; unset = nothing automatic).

    A posting problem never blocks the sale: it is audited and the lines stay pending for a person to post.
    """
    from app.services import consumption_service  # local import: inventory consumes billing events

    for mode in modes:
        try:
            with session.begin_nested():
                consumption_service.post_invoice_stock(session, ctx, org, invoice, mode=mode)
        except Exception as exc:  # noqa: BLE001 - never fail the sale because stock could not be posted
            record_audit_event(
                session,
                actor_user_id=ctx.profile_id,
                action="stock.sale_posting_failed",
                resource_type="invoice",
                resource_id=invoice.id,
                organization_id=org,
                branch_id=invoice.branch_id,
                metadata={
                    "invoice_number": invoice.invoice_number,
                    "mode": mode,
                    "error": type(exc).__name__,
                },
            )


def _stock_reverse(session: Session, ctx: AuthContext, org: uuid.UUID, invoice: Invoice) -> None:
    from app.services import consumption_service

    try:
        with session.begin_nested():
            consumption_service.reverse_invoice_stock(session, ctx, org, invoice)
    except Exception as exc:  # noqa: BLE001
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="stock.sale_reversal_failed",
            resource_type="invoice",
            resource_id=invoice.id,
            organization_id=org,
            branch_id=invoice.branch_id,
            metadata={"invoice_number": invoice.invoice_number, "error": type(exc).__name__},
        )


def _new_invoice(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch: Branch,
    customer: Customer,
    *,
    kind: str,
    rows: list[dict[str, Any]],
    rate: Decimal,
    member_pricing: bool,
    appointment_id: uuid.UUID | None,
    note: str | None,
    key: str,
    request_hash: str,
    tax_treatment: str = "inclusive",
    client_feedback: str | None = None,
    client_source: str | None = None,
) -> Invoice:
    tax = session.get(BranchTaxSettings, branch.id)
    seller, buyer = _snapshots(branch, tax, customer)
    number = session.scalar(
        text("SELECT salonos_private.next_invoice_number(:o, :b)"), {"o": org, "b": branch.id}
    )
    subtotal = sum((r["gross_amount"] for r in rows), ZERO)
    discount = sum((r["discount_amount"] for r in rows), ZERO)
    net = sum((r["net_amount"] for r in rows), ZERO)
    tax_total = sum((r["tax_amount"] for r in rows), ZERO)
    invoice = Invoice(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch.id,
        kind=kind,
        invoice_number=str(number),
        customer_id=customer.id,
        appointment_id=appointment_id,
        subtotal=subtotal,
        discount_total=discount,
        total=net,
        taxable_total=net - tax_total,
        tax_total=tax_total,
        tax_rate_percent=rate,
        tax_treatment=tax_treatment,
        member_pricing_applied=member_pricing,
        seller_snapshot=seller,
        customer_snapshot=buyer,
        note=note,
        client_feedback=client_feedback,
        client_source=client_source,
        idempotency_key=key,
        request_hash=request_hash,
        issued_by=ctx.profile_id,
    )
    session.add(invoice)
    session.flush()
    for order, row in enumerate(rows):
        session.add(
            InvoiceLine(
                id=uuid.uuid4(),
                organization_id=org,
                branch_id=branch.id,
                invoice_id=invoice.id,
                sort_order=order,
                tax_rate_percent=rate,
                **row,
            )
        )
    session.flush()
    return invoice


def create_invoice(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    body: InvoiceCreate,
    key: str,
) -> tuple[InvoiceRead, bool]:
    """Issue an invoice (and optionally its payments) atomically. Returns (invoice, created); created is False on a replay."""
    require(ctx, Perm.INVOICE_CREATE, org, branch_id)
    branch = _branch(session, org, branch_id)
    request_hash = _hash({"branch": str(branch_id), "body": body.model_dump(mode="json")})
    existing = _existing_by_key(session, org, key)
    if existing is not None:
        if existing.request_hash != request_hash or existing.branch_id != branch_id:
            raise IdempotencyKeyReusedError()
        return to_read(session, org, get_invoice(session, ctx, org, existing.id)), False

    # A walk-in is saved as a customer record in the same transaction (it rolls back with the invoice).
    ev_body = body
    ev = evaluate(session, ctx, org, branch_id, ev_body)
    if body.walk_in is not None and ev.customer is None:
        pass  # priced as a non-member; the record is created below
    forbidden = [i for i in ev.issues if i.code in FORBIDDEN_ISSUES]
    if forbidden:
        raise ForbiddenError(
            forbidden[0].message, extra={"issues": [i.model_dump() for i in ev.issues]}
        )
    if ev.issues or ev.total is None or ev.rate is None:
        raise InvoiceBlockedError(extra={"issues": [i.model_dump() for i in ev.issues]})
    if body.payments and not ctx.has_permission(Perm.PAYMENT_RECORD, org, branch_id):
        raise ForbiddenError()
    settings = settings_row(session, org)
    allow_balance = bool(settings and settings.allow_outstanding_balance)
    paid = _check_payments(body.payments)
    if paid > ev.total:
        raise PaymentError("The payments are more than the invoice total.")
    if paid < ev.total and not allow_balance:
        raise PaymentError(
            "The payments must add up to the invoice total. Partial payment is not enabled "
            "(an owner can enable outstanding balances in Billing settings)."
        )

    rows: list[dict[str, Any]] = []
    now = _now()
    for line in ev.lines:
        d = line.decision
        a = line.amounts
        assert d is not None and a is not None and d.unit_price is not None and d.basis is not None  # noqa: S101
        note = line.raw.price_note or d.note
        rows.append(
            {
                "line_type": "service",
                "service_id": line.service.id,
                "variant_id": line.variant.id,
                "description": _variant_description(line.service, line.variant),
                "quantity": line.raw.quantity,
                "price_basis": d.basis,
                "unit_price": money(d.unit_price),
                "gross_amount": a.gross,
                "discount_amount": a.discount,
                "net_amount": a.net,
                "taxable_amount": a.taxable,
                "tax_amount": a.tax,
                "discount_reason": line.discount_reason if a.discount > ZERO else None,
                "discount_by": ctx.profile_id if a.discount > ZERO else None,
                "discount_at": now if a.discount > ZERO else None,
                "pricing_note": note if d.basis == "manual" or d.note else None,
                "staff_id": line.raw.staff_id,
                "service_started_at": line.started_at,
                "service_ended_at": line.ended_at,
            }
        )
    for sale in ev.sales:
        a = sale.amounts
        assert a is not None  # noqa: S101
        rows.append(
            {
                "line_type": "product",
                "service_id": None,
                "variant_id": None,
                "product_id": sale.raw.product_id,
                "description": sale.raw.description,
                "quantity": sale.raw.quantity,
                "price_basis": "sale",
                "unit_price": money(sale.raw.unit_price),
                "gross_amount": a.gross,
                "discount_amount": ZERO,
                "net_amount": a.net,
                "taxable_amount": a.taxable,
                "tax_amount": a.tax,
                "discount_reason": None,
                "discount_by": None,
                "discount_at": None,
                "pricing_note": None,
                "staff_id": None,
                "service_started_at": None,
                "service_ended_at": None,
            }
        )
    try:
        with session.begin_nested():
            customer = ev.customer
            if customer is None:
                assert body.walk_in is not None  # noqa: S101
                customer = Customer(
                    id=uuid.uuid4(),
                    organization_id=org,
                    full_name=body.walk_in.full_name,
                    phone=body.walk_in.phone,
                    created_by=ctx.profile_id,
                )
                session.add(customer)
                session.flush()
                link_to_creator_branches(session, ctx, org, customer.id)
            invoice = _new_invoice(
                session,
                ctx,
                org,
                branch,
                customer,
                kind="service",
                rows=rows,
                rate=ev.rate,
                member_pricing=any(r["price_basis"] == "member" for r in rows),
                appointment_id=body.appointment_id,
                note=body.note,
                key=key,
                request_hash=request_hash,
                client_feedback=body.client_feedback,
                client_source=body.client_source,
            )
            _insert_payments(session, ctx, org, invoice, body.payments, key, request_hash)
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    except IntegrityError as exc:
        return _after_conflict(session, ctx, org, branch_id, key, request_hash, exc)
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="invoice.created",
        resource_type="invoice",
        resource_id=invoice.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "invoice_number": invoice.invoice_number,
            "total": str(invoice.total),
            "lines": len(rows),
            "product_sales": len(ev.sales),
            "member_pricing": invoice.member_pricing_applied,
            "appointment_id": str(body.appointment_id) if body.appointment_id else None,
            "discounts": [
                {"amount": str(r["discount_amount"]), "reason": r["discount_reason"]}
                for r in rows
                if r["discount_amount"] > ZERO
            ],
            "manual_prices": [r["pricing_note"] for r in rows if r["price_basis"] == "manual"],
        },
    )
    _audit_payments(session, ctx, org, invoice, body.payments)
    _stock_after(session, ctx, org, invoice, ("on_invoice", "on_full_payment"))
    session.expire_all()
    return to_read(session, org, invoice), True


def _after_conflict(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    key: str,
    request_hash: str,
    exc: IntegrityError,
) -> tuple[InvoiceRead, bool]:
    """A unique constraint fired: either the same request raced itself (replay) or a real duplicate."""
    existing = _existing_by_key(session, org, key)
    if existing is not None:
        if existing.request_hash != request_hash or existing.branch_id != branch_id:
            raise IdempotencyKeyReusedError() from exc
        return to_read(session, org, get_invoice(session, ctx, org, existing.id)), False
    constraint = str(getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or "")
    if "appointment" in constraint:
        raise AppointmentInvoicedError() from exc
    if "membership_cards" in constraint:
        raise MembershipExistsError() from exc
    if getattr(exc.orig, "sqlstate", None) == "23514":
        raise _translate(exc) from exc
    raise ConflictError("The invoice could not be saved.") from exc


def add_payments(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    invoice_id: uuid.UUID,
    payments: list[PaymentIn],
    key: str,
) -> tuple[InvoiceRead, bool]:
    invoice = get_invoice(session, ctx, org, invoice_id)
    require(ctx, Perm.PAYMENT_RECORD, org, invoice.branch_id)
    request_hash = _hash(
        {"invoice": str(invoice_id), "payments": [p.model_dump(mode="json") for p in payments]}
    )
    prior = list(
        session.scalars(
            select(Payment).where(Payment.organization_id == org, Payment.idempotency_key == key)
        )
    )
    if prior:
        if any(p.request_hash != request_hash or p.invoice_id != invoice_id for p in prior):
            raise IdempotencyKeyReusedError()
        return to_read(session, org, invoice), False
    if invoice.status != "issued":
        raise ConflictError("This invoice is not open for payments.")
    paid, refunded = _sums(session, [invoice.id]).get(invoice.id, (ZERO, ZERO))
    due = invoice.total - paid  # a refund returns money; it does not re-open the invoice
    if due <= ZERO:
        raise PaymentError("This invoice has nothing left to pay.")
    if _check_payments(payments) > due:
        raise PaymentError("The payments are more than the amount still due.")
    try:
        with session.begin_nested():
            _insert_payments(session, ctx, org, invoice, payments, key, request_hash)
    except IntegrityError:
        prior = list(
            session.scalars(
                select(Payment).where(
                    Payment.organization_id == org, Payment.idempotency_key == key
                )
            )
        )
        if prior and all(p.request_hash == request_hash for p in prior):
            return to_read(session, org, invoice), False
        raise ConflictError("The payment could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    _audit_payments(session, ctx, org, invoice, payments)
    _stock_after(session, ctx, org, invoice, ("on_full_payment",))
    session.expire_all()
    return to_read(session, org, invoice), True


def refund(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    invoice_id: uuid.UUID,
    *,
    method: str,
    amount: Decimal,
    reason: str,
    reference: str | None,
    key: str,
) -> tuple[InvoiceRead, bool]:
    invoice = get_invoice(session, ctx, org, invoice_id)
    require(ctx, Perm.REFUND_APPROVE, org, invoice.branch_id)
    amount = money(amount)
    request_hash = _hash(
        {"invoice": str(invoice_id), "method": method, "amount": str(amount), "reason": reason}
    )
    prior = list(
        session.scalars(
            select(Payment).where(Payment.organization_id == org, Payment.idempotency_key == key)
        )
    )
    if prior:
        if any(p.request_hash != request_hash or p.invoice_id != invoice_id for p in prior):
            raise IdempotencyKeyReusedError()
        return to_read(session, org, invoice), False
    if invoice.status != "issued":
        raise ConflictError("This invoice is cancelled; nothing can be refunded.")
    settings = settings_row(session, org)
    refund_limit = settings.refund_limit_amount if settings is not None else None
    # Phase 8: a branch override (finance branch settings) replaces the organization's refund limit there.
    branch_limits = _branch_limits(session, org, invoice.branch_id)
    if branch_limits is not None and branch_limits.refund_limit_amount is not None:
        refund_limit = branch_limits.refund_limit_amount
    if refund_limit is None and lacks_override(ctx, Perm.REFUND_OVERRIDE, org, invoice.branch_id):
        raise ForbiddenError(
            "No refund limit has been configured yet; the owner must approve this refund.",
            extra={"issues": [{"code": "refund_limit_not_configured"}]},
        )
    if (
        refund_limit is not None
        and amount > refund_limit
        and not ctx.has_permission(Perm.REFUND_OVERRIDE, org, invoice.branch_id)
    ):
        raise ForbiddenError(
            f"This refund is above the configured limit of {refund_limit}.",
            extra={"issues": [{"code": "refund_limit_exceeded"}]},
        )
    paid, refunded = _sums(session, [invoice.id]).get(invoice.id, (ZERO, ZERO))
    if amount > paid - refunded:
        raise PaymentError("The refund is more than the amount received.")
    try:
        with session.begin_nested():
            session.add(
                Payment(
                    id=uuid.uuid4(),
                    organization_id=org,
                    branch_id=invoice.branch_id,
                    invoice_id=invoice.id,
                    kind="refund",
                    method=method,
                    amount=amount,
                    reference=reference,
                    reason=reason,
                    idempotency_key=key,
                    request_hash=request_hash,
                    recorded_by=ctx.profile_id,
                )
            )
            session.flush()
    except IntegrityError:
        raise ConflictError("The refund could not be saved.") from None
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="refund.recorded",
        resource_type="invoice",
        resource_id=invoice.id,
        organization_id=org,
        branch_id=invoice.branch_id,
        metadata={
            "invoice_number": invoice.invoice_number,
            "method": method,
            "amount": str(amount),
            "reason": reason,
        },
    )
    session.expire_all()
    return to_read(session, org, invoice), True


def cancel_invoice(
    session: Session, ctx: AuthContext, org: uuid.UUID, invoice_id: uuid.UUID, reason: str
) -> InvoiceRead:
    invoice = get_invoice(session, ctx, org, invoice_id)
    require(ctx, Perm.INVOICE_CANCEL, org, invoice.branch_id)
    if invoice.status != "issued":
        raise ConflictError("This invoice is already cancelled.")
    paid, refunded = _sums(session, [invoice.id]).get(invoice.id, (ZERO, ZERO))
    if paid - refunded != ZERO:
        raise ConflictError("Refund the received payments before cancelling the invoice.")
    try:
        with session.begin_nested():
            invoice.status = "cancelled"
            invoice.cancelled_at = _now()
            invoice.cancelled_by = ctx.profile_id
            invoice.cancel_reason = reason
            session.flush()
            if invoice.kind == "membership":
                card = session.scalars(
                    select(MembershipCard).where(
                        MembershipCard.invoice_id == invoice.id, MembershipCard.status == "active"
                    )
                ).first()
                if card is not None:
                    card.status = "revoked"
                    card.revoked_at = invoice.cancelled_at
                    card.revoked_by = ctx.profile_id
                    card.revoke_reason = (
                        f"Membership invoice {invoice.invoice_number} cancelled: {reason}"
                    )
                    session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="invoice.cancelled",
        resource_type="invoice",
        resource_id=invoice.id,
        organization_id=org,
        branch_id=invoice.branch_id,
        metadata={
            "invoice_number": invoice.invoice_number,
            "reason": reason,
            "total": str(invoice.total),
        },
    )
    _stock_reverse(session, ctx, org, invoice)
    session.expire_all()
    return to_read(session, org, invoice)


# --------------------------------------------------------------------------- membership
def issue_membership(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID,
    payments: list[PaymentIn],
    key: str,
) -> tuple[MembershipRead, bool]:
    require(ctx, Perm.MEMBERSHIP_ISSUE, org, branch_id)
    branch = _branch(session, org, branch_id)
    request_hash = _hash(
        {
            "branch": str(branch_id),
            "customer": str(customer_id),
            "payments": [p.model_dump(mode="json") for p in payments],
        }
    )
    existing = _existing_by_key(session, org, key)
    if existing is not None:
        if existing.request_hash != request_hash or existing.kind != "membership":
            raise IdempotencyKeyReusedError()
        card = session.scalars(
            select(MembershipCard).where(MembershipCard.invoice_id == existing.id)
        ).first()
        if card is None:
            raise ConflictError()
        return _card_read(session, org, card), False
    customer = session.scalars(
        select(Customer).where(Customer.organization_id == org, Customer.id == customer_id)
    ).first()
    if customer is None:
        raise NotFoundError()
    if active_card(session, org, customer_id) is not None:
        raise MembershipExistsError()
    tax = session.get(BranchTaxSettings, branch_id)
    settings = read_settings(session, org)
    blocking: list[dict[str, str]] = []
    if settings.membership_branch_scope is None:
        blocking.append(
            {
                "code": "membership_scope_not_configured",
                "message": "The owner has not decided where a membership card is valid "
                "(all branches or the issuing branch only). Set it in Billing settings first.",
            }
        )
    if settings.membership_fee_tax is None:
        blocking.append(
            {
                "code": "membership_fee_tax_not_configured",
                "message": "The owner has not decided whether GST applies to the membership fee. "
                "Set it in Billing settings first.",
            }
        )
    elif settings.membership_fee_tax == "taxable":
        if tax is None or tax.tax_rate_percent is None:
            blocking.append(
                {"code": "tax_not_configured", "message": "GST is not configured for this branch."}
            )
        elif _registration_missing(tax):
            blocking.append(
                {
                    "code": "gst_registration_missing",
                    "message": "This branch charges GST but has no GST registration number.",
                }
            )
    if blocking:
        raise InvoiceBlockedError(extra={"issues": blocking})
    taxable_fee = settings.membership_fee_tax == "taxable"
    fee_rate = (
        tax.tax_rate_percent if taxable_fee and tax and tax.tax_rate_percent is not None else ZERO
    )
    treatment = "inclusive" if taxable_fee else "not_applied"
    fee = settings.membership_fee
    if (
        payments
        and not ctx.has_permission(Perm.PAYMENT_RECORD, org, branch_id)
        and not ctx.has_permission(Perm.MEMBERSHIP_ISSUE, org, branch_id)
    ):
        raise ForbiddenError()
    if _check_payments(payments) != fee:
        raise PaymentError(
            f"The membership fee of {fee} must be collected in full when the card is issued."
        )
    amounts = line_amounts(fee, 1, ZERO, fee_rate)
    row = {
        "line_type": "membership",
        "service_id": None,
        "variant_id": None,
        "description": "Membership card (lifetime)",
        "quantity": 1,
        "price_basis": "fee",
        "unit_price": fee,
        "gross_amount": amounts.gross,
        "discount_amount": ZERO,
        "net_amount": amounts.net,
        "taxable_amount": amounts.taxable,
        "tax_amount": amounts.tax,
        "discount_reason": None,
        "discount_by": None,
        "discount_at": None,
        "pricing_note": None
        if taxable_fee
        else "GST not applied to the membership fee (owner setting)",
        "staff_id": None,
        "service_started_at": None,
        "service_ended_at": None,
    }
    try:
        with session.begin_nested():
            invoice = _new_invoice(
                session,
                ctx,
                org,
                branch,
                customer,
                kind="membership",
                rows=[row],
                rate=fee_rate,
                member_pricing=False,
                appointment_id=None,
                note=None,
                key=key,
                request_hash=request_hash,
                tax_treatment=treatment,
            )
            _insert_payments(session, ctx, org, invoice, payments, key, request_hash)
            card = MembershipCard(
                id=uuid.uuid4(),
                organization_id=org,
                customer_id=customer_id,
                invoice_id=invoice.id,
                issued_branch_id=branch_id,
                issued_by=ctx.profile_id,
            )
            session.add(card)
            session.flush()
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    except IntegrityError as exc:
        again = _existing_by_key(session, org, key)
        if again is not None and again.request_hash == request_hash:
            found = session.scalars(
                select(MembershipCard).where(MembershipCard.invoice_id == again.id)
            ).first()
            if found is not None:
                return _card_read(session, org, found), False
        constraint = str(getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or "")
        if "membership" in constraint:
            raise MembershipExistsError() from exc
        raise ConflictError("The membership could not be issued.") from exc
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="membership.issued",
        resource_type="membership_card",
        resource_id=card.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "customer_id": str(customer_id),
            "invoice_number": invoice.invoice_number,
            "fee": str(fee),
        },
    )
    _audit_payments(session, ctx, org, invoice, payments)
    session.expire_all()
    return _card_read(session, org, card), True


def revoke_membership(
    session: Session, ctx: AuthContext, org: uuid.UUID, card_id: uuid.UUID, reason: str
) -> MembershipRead:
    card = session.scalars(
        select(MembershipCard).where(
            MembershipCard.organization_id == org, MembershipCard.id == card_id
        )
    ).first()
    if card is None:
        raise NotFoundError()
    require(ctx, Perm.MEMBERSHIP_MANAGE, org, card.issued_branch_id)
    if card.status != "active":
        raise ConflictError("This membership card is already revoked.")
    try:
        with session.begin_nested():
            card.status = "revoked"
            card.revoked_at = _now()
            card.revoked_by = ctx.profile_id
            card.revoke_reason = reason
            session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="membership.revoked",
        resource_type="membership_card",
        resource_id=card.id,
        organization_id=org,
        branch_id=card.issued_branch_id,
        metadata={"customer_id": str(card.customer_id), "reason": reason},
    )
    return _card_read(session, org, card)


# --------------------------------------------------------------------------- collections
def _tz(branch: Branch) -> ZoneInfo:
    if not branch.timezone:
        raise UnprocessableError(
            "This branch has no time zone yet, so a business day cannot be determined. "
            "Set the branch time zone first.",
            extra={"reason": "branch_timezone_missing"},
        )
    try:
        return ZoneInfo(branch.timezone)
    except ZoneInfoNotFoundError as exc:
        raise UnprocessableError("The branch time zone is not valid.") from exc


def _day_totals(
    session: Session, org: uuid.UUID, branch_id: uuid.UUID, tz: str, day: date
) -> dict[str, Any]:
    params = {"o": org, "b": branch_id, "tz": tz, "d": day}
    methods = session.execute(
        text(
            "SELECT method, coalesce(sum(amount) FILTER (WHERE kind='payment'), 0), "
            "coalesce(sum(amount) FILTER (WHERE kind='refund'), 0) FROM salonos.payments "
            "WHERE organization_id = :o AND branch_id = :b AND (recorded_at AT TIME ZONE :tz)::date = :d "
            "GROUP BY method"
        ),
        params,
    ).all()
    inv = session.execute(
        text(
            "SELECT count(*), count(*) FILTER (WHERE kind='membership'), coalesce(sum(total), 0), "
            "coalesce(sum(discount_total), 0), coalesce(sum(tax_total), 0), "
            "coalesce(sum(total) FILTER (WHERE kind='membership'), 0) FROM salonos.invoices "
            "WHERE organization_id = :o AND branch_id = :b AND (issued_at AT TIME ZONE :tz)::date = :d"
        ),
        params,
    ).one()
    cancelled = session.scalar(
        text(
            "SELECT count(*) FROM salonos.invoices WHERE organization_id = :o AND branch_id = :b "
            "AND status = 'cancelled' AND (cancelled_at AT TIME ZONE :tz)::date = :d"
        ),
        params,
    )
    outstanding = session.scalar(
        text(
            "SELECT coalesce(sum(i.total - coalesce((SELECT sum(p.amount) FILTER (WHERE p.kind = 'payment') "
            "FROM salonos.payments p WHERE p.invoice_id = i.id), 0)), 0) FROM salonos.invoices i "
            "WHERE i.organization_id = :o AND i.branch_id = :b AND i.status = 'issued' "
            "AND (i.issued_at AT TIME ZONE :tz)::date = :d"
        ),
        params,
    )
    return {
        "methods": methods,
        "inv": inv,
        "cancelled": cancelled or 0,
        "outstanding": outstanding or ZERO,
    }


def collection_summary(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID, day: date | None
) -> CollectionSummary:
    require(ctx, Perm.REPORT_FINANCIAL, org, branch_id)
    branch = _branch(session, org, branch_id)
    tz = _tz(branch)
    day = day or datetime.now(tz).date()
    record_audit_event(  # D-15: report views are logged
        session,
        actor_user_id=ctx.profile_id,
        action="report.viewed",
        resource_type="report",
        organization_id=org,
        branch_id=branch_id,
        metadata={"report": "daily_collection", "day": str(day)},
    )
    totals = _day_totals(session, org, branch_id, str(branch.timezone), day)
    by_method = {m: (Decimal(r), Decimal(f)) for m, r, f in totals["methods"]}
    methods = [
        MethodTotals(
            method=m,
            received=by_method.get(m, (ZERO, ZERO))[0],
            refunded=by_method.get(m, (ZERO, ZERO))[1],
            net=by_method.get(m, (ZERO, ZERO))[0] - by_method.get(m, (ZERO, ZERO))[1],
        )
        for m in ("cash", "upi", "card")
    ]
    inv = totals["inv"]
    latest = session.scalars(
        select(CashReconciliation)
        .where(
            CashReconciliation.organization_id == org,
            CashReconciliation.branch_id == branch_id,
            CashReconciliation.business_date == day,
        )
        .order_by(CashReconciliation.recorded_at.desc())
    ).first()
    received = sum((m.received for m in methods), ZERO)
    refunded = sum((m.refunded for m in methods), ZERO)
    return CollectionSummary(
        branch_id=branch_id,
        business_date=day,
        timezone=str(branch.timezone),
        invoices_issued=int(inv[0]),
        membership_invoices=int(inv[1]),
        invoices_cancelled=int(totals["cancelled"]),
        invoiced_total=Decimal(inv[2]),
        discount_total=Decimal(inv[3]),
        tax_total=Decimal(inv[4]),
        membership_fees=Decimal(inv[5]),
        outstanding_from_day=Decimal(totals["outstanding"]),
        methods=methods,
        received_total=received,
        refunded_total=refunded,
        net_total=received - refunded,
        reconciliation=_recon_read(session, latest) if latest else None,
    )


def _recon_read(session: Session, row: CashReconciliation) -> ReconciliationRead:
    out = ReconciliationRead.model_validate(row)
    check = session.scalars(
        select(CashClosingCheck).where(CashClosingCheck.reconciliation_id == row.id)
    ).first()
    if check is not None:
        out.verified_by = check.verified_by
        out.verified_at = check.verified_at
        out.verify_note = check.note
    return out


def verify_closing(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    reconciliation_id: uuid.UUID,
    note: str | None,
) -> ReconciliationRead:
    """The Accountant verifies a day's closing: once, never one's own count, never a count a newer one replaced."""
    require(ctx, Perm.CASH_VERIFY, org, branch_id)
    row = session.scalars(
        select(CashReconciliation).where(
            CashReconciliation.organization_id == org,
            CashReconciliation.branch_id == branch_id,
            CashReconciliation.id == reconciliation_id,
        )
    ).first()
    if row is None:
        raise NotFoundError()
    if _recon_read(session, row).verified_at is not None:
        return _recon_read(session, row)
    if row.recorded_by == ctx.profile_id:
        raise ForbiddenError()
    newer = session.scalar(
        select(func.count())
        .select_from(CashReconciliation)
        .where(
            CashReconciliation.organization_id == org,
            CashReconciliation.branch_id == branch_id,
            CashReconciliation.business_date == row.business_date,
            CashReconciliation.recorded_at > row.recorded_at,
        )
    )
    if newer:
        raise ConflictError("A newer count replaced this closing; verify the latest one.")
    try:
        with session.begin_nested():
            session.add(
                CashClosingCheck(
                    id=uuid.uuid4(),
                    organization_id=org,
                    branch_id=branch_id,
                    reconciliation_id=row.id,
                    verified_by=ctx.profile_id,
                    note=note,
                )
            )
            session.flush()
    except IntegrityError as exc:
        again = _recon_read(session, row)
        if (
            again.verified_at is not None
        ):  # a concurrent verification won; the unique key keeps it to one
            return again
        raise ConflictError("This closing can no longer be verified.") from exc
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="cash.verified",
        resource_type="cash_reconciliation",
        resource_id=row.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "business_date": row.business_date.isoformat(),
            "variance": str(row.variance),
            "note": note,
        },
    )
    return _recon_read(session, row)


def reconcile_cash(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch_id: uuid.UUID,
    day: date,
    counted: Decimal,
    note: str | None,
) -> ReconciliationRead:
    require(ctx, Perm.CASH_RECONCILE, org, branch_id)
    branch = _branch(session, org, branch_id)
    _tz(branch)
    today = datetime.now(ZoneInfo(str(branch.timezone))).date()
    if day > today:
        raise UnprocessableError("A future day cannot be reconciled.")
    totals = _day_totals(session, org, branch_id, str(branch.timezone), day)
    cash = next((r for r in totals["methods"] if r[0] == "cash"), None)
    expected = money(Decimal(cash[1]) - Decimal(cash[2])) if cash else ZERO
    counted = money(counted)
    if counted != expected and not (note or "").strip():
        raise UnprocessableError(
            "The counted cash differs from the expected cash; give the reason in the note."
        )
    row = CashReconciliation(
        id=uuid.uuid4(),
        organization_id=org,
        branch_id=branch_id,
        business_date=day,
        expected_cash=expected,
        counted_cash=counted,
        variance=counted - expected,
        note=note,
        recorded_by=ctx.profile_id,
    )
    session.add(row)
    session.flush()
    session.refresh(row)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="cash.reconciled",
        resource_type="cash_reconciliation",
        resource_id=row.id,
        organization_id=org,
        branch_id=branch_id,
        metadata={
            "business_date": day.isoformat(),
            "expected": str(expected),
            "counted": str(counted),
            "variance": str(row.variance),
        },
    )
    return _recon_read(session, row)

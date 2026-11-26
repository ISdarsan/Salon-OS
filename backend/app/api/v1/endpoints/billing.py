"""Billing: POS pricing, invoices, payments, refunds, membership cards, collections and billing settings."""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission,
    require_branch_permission,
    require_org_member,
)
from app.core.context import AuthContext
from app.core.errors import ForbiddenError, UnprocessableError
from app.core.permissions import Perm
from app.schemas.billing import (
    IDEMPOTENCY_KEY,
    AddPayments,
    BillingSettingsRead,
    BillingSettingsWrite,
    CancelBody,
    CollectionSummary,
    InvoiceCreate,
    InvoicePreview,
    InvoiceRead,
    InvoiceSummary,
    MembershipIssue,
    MembershipRead,
    MembershipStatus,
    PosCatalogue,
    ReconcileBody,
    ReconciliationRead,
    RefundCreate,
    RevokeBody,
    TaxSettingsRead,
    TaxSettingsWrite,
    VerifyClosingBody,
)
from app.schemas.common import Page
from app.services import billing_service as svc
from app.services.audit_service import record_audit_event
from app.services.invoice_pdf import render_invoice_pdf

router = APIRouter(prefix="/organizations/{organization_id}", tags=["billing"])

DbSession = Annotated[Session, Depends(get_session)]
Member = Annotated[AuthContext, Depends(require_org_member)]
InvoiceReader = Annotated[AuthContext, Depends(require_any_org_permission(Perm.INVOICE_READ))]
BranchCreator = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVOICE_CREATE))]
BranchReporter = Annotated[AuthContext, Depends(require_branch_permission(Perm.REPORT_FINANCIAL))]
BranchConfigurer = Annotated[
    AuthContext, Depends(require_branch_permission(Perm.BILLING_CONFIGURE))
]
BranchIssuer = Annotated[AuthContext, Depends(require_branch_permission(Perm.MEMBERSHIP_ISSUE))]
BranchReconciler = Annotated[AuthContext, Depends(require_branch_permission(Perm.CASH_RECONCILE))]
BranchVerifier = Annotated[AuthContext, Depends(require_branch_permission(Perm.CASH_VERIFY))]
IdempotencyHeader = Annotated[
    str, Header(alias="Idempotency-Key", description="Unique per attempt; a retry reuses it.")
]


def _key(value: str) -> str:
    if not IDEMPOTENCY_KEY.match(value):
        raise UnprocessableError(
            "The Idempotency-Key header must be 8 to 64 letters, digits or . _ : - characters."
        )
    return value


def _created(response: Response, created: bool) -> None:
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    if not created:
        response.headers["Idempotent-Replay"] = "true"


# --------------------------------------------------------------------------- settings
@router.get("/billing/settings", response_model=BillingSettingsRead)
def get_settings(
    organization_id: uuid.UUID, ctx: Member, session: DbSession
) -> BillingSettingsRead:
    if not any(
        ctx.has_permission_anywhere_in(p, organization_id)
        for p in (
            Perm.INVOICE_CREATE,
            Perm.INVOICE_READ,
            Perm.MEMBERSHIP_ISSUE,
            Perm.BILLING_CONFIGURE,
        )
    ):
        raise ForbiddenError()
    return svc.read_settings(session, organization_id)


@router.put("/billing/settings", response_model=BillingSettingsRead)
def put_settings(
    organization_id: uuid.UUID, body: BillingSettingsWrite, ctx: Member, session: DbSession
) -> BillingSettingsRead:
    return svc.write_settings(session, ctx, organization_id, body)


@router.get("/branches/{branch_id}/billing/tax-settings", response_model=TaxSettingsRead)
def get_tax(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: BranchCreator, session: DbSession
) -> TaxSettingsRead:
    return svc.read_tax(session, organization_id, branch_id)


@router.put("/branches/{branch_id}/billing/tax-settings", response_model=TaxSettingsRead)
def put_tax(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: TaxSettingsWrite,
    ctx: BranchConfigurer,
    session: DbSession,
) -> TaxSettingsRead:
    return svc.write_tax(session, ctx, organization_id, branch_id, body)


# --------------------------------------------------------------------------- point of sale
@router.get("/branches/{branch_id}/billing/catalogue", response_model=PosCatalogue)
def pos_catalogue(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: BranchCreator,
    session: DbSession,
    customer_id: uuid.UUID | None = None,
) -> PosCatalogue:
    return svc.pos_catalogue(session, ctx, organization_id, branch_id, customer_id)


@router.post("/branches/{branch_id}/invoices/preview", response_model=InvoicePreview)
def preview_invoice(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: InvoiceCreate,
    ctx: BranchCreator,
    session: DbSession,
) -> InvoicePreview:
    return svc.preview(session, ctx, organization_id, branch_id, body)


@router.post(
    "/branches/{branch_id}/invoices",
    response_model=InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_invoice(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: InvoiceCreate,
    response: Response,
    ctx: BranchCreator,
    session: DbSession,
    idempotency_key: IdempotencyHeader,
) -> InvoiceRead:
    invoice, created = svc.create_invoice(
        session, ctx, organization_id, branch_id, body, _key(idempotency_key)
    )
    _created(response, created)
    return invoice


# --------------------------------------------------------------------------- reading
@router.get("/invoices", response_model=Page[InvoiceSummary])
def list_invoices(
    organization_id: uuid.UUID,
    ctx: InvoiceReader,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    customer_id: uuid.UUID | None = None,
    status_filter: Annotated[
        str | None, Query(alias="status", pattern="^(issued|cancelled)$")
    ] = None,
    q: Annotated[str | None, Query(max_length=40)] = None,
    issued_from: datetime | None = None,
    issued_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InvoiceSummary]:
    if branch_id is not None and not ctx.has_permission(
        Perm.INVOICE_READ, organization_id, branch_id
    ):
        raise ForbiddenError()
    for value, name in ((issued_from, "issued_from"), (issued_to, "issued_to")):
        if value is not None and value.tzinfo is None:
            raise UnprocessableError(f"{name} must include a timezone offset.")
    items, total = svc.list_invoices(
        session,
        organization_id,
        branch_id=branch_id,
        customer_id=customer_id,
        status=status_filter,
        q=q,
        start=issued_from,
        end=issued_to,
        limit=limit,
        offset=offset,
    )
    return Page[InvoiceSummary](items=items, total=total, limit=limit, offset=offset)


@router.get("/customers/{customer_id}/invoices", response_model=Page[InvoiceSummary])
def customer_invoices(
    organization_id: uuid.UUID,
    customer_id: uuid.UUID,
    ctx: InvoiceReader,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InvoiceSummary]:
    items, total = svc.list_invoices(
        session,
        organization_id,
        branch_id=None,
        customer_id=customer_id,
        status=None,
        q=None,
        start=None,
        end=None,
        limit=limit,
        offset=offset,
    )
    return Page[InvoiceSummary](items=items, total=total, limit=limit, offset=offset)


@router.get("/invoices/{invoice_id}", response_model=InvoiceRead)
def get_invoice(
    organization_id: uuid.UUID, invoice_id: uuid.UUID, ctx: InvoiceReader, session: DbSession
) -> InvoiceRead:
    return svc.to_read(
        session, organization_id, svc.get_invoice(session, ctx, organization_id, invoice_id)
    )


@router.get(
    "/invoices/{invoice_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def invoice_pdf(
    organization_id: uuid.UUID, invoice_id: uuid.UUID, ctx: InvoiceReader, session: DbSession
) -> Response:
    invoice = svc.get_invoice(session, ctx, organization_id, invoice_id)
    read = svc.to_read(session, organization_id, invoice)
    content = render_invoice_pdf(read)
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="invoice.pdf_generated",
        resource_type="invoice",
        resource_id=invoice.id,
        organization_id=organization_id,
        branch_id=invoice.branch_id,
        metadata={"invoice_number": invoice.invoice_number},
    )
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="invoice-{invoice.invoice_number}.pdf"',
            "Cache-Control": "no-store",
        },
    )


# --------------------------------------------------------------------------- payments, refunds, cancellation
@router.post(
    "/invoices/{invoice_id}/payments",
    response_model=InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def add_payments(
    organization_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: AddPayments,
    response: Response,
    ctx: InvoiceReader,
    session: DbSession,
    idempotency_key: IdempotencyHeader,
) -> InvoiceRead:
    invoice, created = svc.add_payments(
        session, ctx, organization_id, invoice_id, body.payments, _key(idempotency_key)
    )
    _created(response, created)
    return invoice


@router.post(
    "/invoices/{invoice_id}/refunds",
    response_model=InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def refund(
    organization_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: RefundCreate,
    response: Response,
    ctx: InvoiceReader,
    session: DbSession,
    idempotency_key: IdempotencyHeader,
) -> InvoiceRead:
    invoice, created = svc.refund(
        session,
        ctx,
        organization_id,
        invoice_id,
        method=body.method,
        amount=body.amount,
        reason=body.reason,
        reference=body.reference,
        key=_key(idempotency_key),
    )
    _created(response, created)
    return invoice


@router.post("/invoices/{invoice_id}/cancel", response_model=InvoiceRead)
def cancel(
    organization_id: uuid.UUID,
    invoice_id: uuid.UUID,
    body: CancelBody,
    ctx: InvoiceReader,
    session: DbSession,
) -> InvoiceRead:
    return svc.cancel_invoice(session, ctx, organization_id, invoice_id, body.reason)


# --------------------------------------------------------------------------- membership
@router.get("/customers/{customer_id}/membership", response_model=MembershipStatus)
def customer_membership(
    organization_id: uuid.UUID, customer_id: uuid.UUID, ctx: Member, session: DbSession
) -> MembershipStatus:
    if not any(
        ctx.has_permission_anywhere_in(p, organization_id)
        for p in (Perm.MEMBERSHIP_READ, Perm.INVOICE_CREATE, Perm.MEMBERSHIP_ISSUE)
    ):
        raise ForbiddenError()
    return svc.membership_status(session, organization_id, customer_id)


@router.post(
    "/branches/{branch_id}/memberships",
    response_model=MembershipRead,
    status_code=status.HTTP_201_CREATED,
)
def issue_membership(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: MembershipIssue,
    response: Response,
    ctx: BranchIssuer,
    session: DbSession,
    idempotency_key: IdempotencyHeader,
) -> MembershipRead:
    card, created = svc.issue_membership(
        session,
        ctx,
        organization_id,
        branch_id,
        body.customer_id,
        body.payments,
        _key(idempotency_key),
    )
    _created(response, created)
    return card


@router.post("/memberships/{card_id}/revoke", response_model=MembershipRead)
def revoke_membership(
    organization_id: uuid.UUID,
    card_id: uuid.UUID,
    body: RevokeBody,
    ctx: Member,
    session: DbSession,
) -> MembershipRead:
    return svc.revoke_membership(session, ctx, organization_id, card_id, body.reason)


# --------------------------------------------------------------------------- collections
@router.get("/branches/{branch_id}/billing/summary", response_model=CollectionSummary)
def collection_summary(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: BranchReporter,
    session: DbSession,
    day: Annotated[date | None, Query(alias="date")] = None,
) -> CollectionSummary:
    return svc.collection_summary(session, ctx, organization_id, branch_id, day)


@router.post(
    "/branches/{branch_id}/billing/reconciliations/{reconciliation_id}/verify",
    response_model=ReconciliationRead,
)
def verify_closing(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    reconciliation_id: uuid.UUID,
    body: VerifyClosingBody,
    ctx: BranchVerifier,
    session: DbSession,
) -> ReconciliationRead:
    return svc.verify_closing(
        session, ctx, organization_id, branch_id, reconciliation_id, body.note
    )


@router.post(
    "/branches/{branch_id}/billing/reconciliations",
    response_model=ReconciliationRead,
    status_code=status.HTTP_201_CREATED,
)
def reconcile(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: ReconcileBody,
    ctx: BranchReconciler,
    session: DbSession,
) -> ReconciliationRead:
    return svc.reconcile_cash(
        session, ctx, organization_id, branch_id, body.business_date, body.counted_cash, body.note
    )

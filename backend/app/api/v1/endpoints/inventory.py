"""Inventory: dashboard, products and stock, the ledger, purchasing, transfers, service consumption, retail
posting and the stock-sheet import. Every endpoint checks the caller's permission at the branch it touches
(or, for lists, lets row-level security narrow the rows to the branches the caller may see)."""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import (
    get_session,
    require_any_org_permission_of,
    require_branch_permission,
    require_org_member,
)
from app.core.context import AuthContext
from app.core.errors import NotFoundError, UnprocessableError
from app.core.permissions import Perm
from app.models import Invoice
from app.schemas.billing import IDEMPOTENCY_KEY
from app.schemas.common import Page, PageParams, page_params
from app.schemas.inventory import (
    BatchRead,
    BranchSettingRead,
    BranchSettingWrite,
    CancelBody,
    ConsumptionConfirm,
    ConsumptionPreview,
    ConsumptionRead,
    DashboardRead,
    DispatchBody,
    ImportApprove,
    ImportBatchRead,
    ImportMapping,
    ImportPreviewRead,
    LevelRead,
    MovementRead,
    PendingConsumption,
    PostingResult,
    ProductStockRead,
    ProfileRead,
    ProfileWrite,
    PurchaseOrderCreate,
    PurchaseOrderRead,
    ReceiptCreate,
    ReceiptRead,
    ReceiveBody,
    RetailProductRead,
    ReverseBody,
    ReviewBody,
    SettingsRead,
    SettingsWrite,
    StockEntry,
    SupplierRead,
    SupplierUpdate,
    SupplierWrite,
    TransferCreate,
    TransferRead,
)
from app.services import consumption_service as cons
from app.services import inventory_import as imports
from app.services import inventory_service as svc
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/organizations/{organization_id}", tags=["inventory"])

DbSession = Annotated[Session, Depends(get_session)]
Member = Annotated[AuthContext, Depends(require_org_member)]
Viewer = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.INVENTORY_READ, Perm.INVENTORY_REPORT, Perm.INVENTORY_PRODUCT_MANAGE
        )
    ),
]
SettingsReader = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.INVENTORY_READ,
            Perm.INVENTORY_REPORT,
            Perm.INVENTORY_CONFIGURE,
            Perm.INVENTORY_CONSUME,
            Perm.INVENTORY_ADJUST,
            Perm.INVOICE_CREATE,
        )
    ),
]
SupplierViewer = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.INVENTORY_READ,
            Perm.INVENTORY_SUPPLIER_MANAGE,
            Perm.INVENTORY_PURCHASE_CREATE,
            Perm.INVENTORY_RECEIVE,
        )
    ),
]
Reporter = Annotated[AuthContext, Depends(require_any_org_permission_of(Perm.INVENTORY_REPORT))]
ConsumeAny = Annotated[AuthContext, Depends(require_any_org_permission_of(Perm.INVENTORY_CONSUME))]
ConsumeOrOwn = Annotated[
    AuthContext,
    Depends(require_any_org_permission_of(Perm.INVENTORY_CONSUME, Perm.INVENTORY_CONSUME_OWN)),
]
ConsumeReviewer = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.INVENTORY_CONSUME_REVIEW))
]
TransferAny = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.INVENTORY_TRANSFER))
]
ImportViewer = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(Perm.INVENTORY_IMPORT_PREVIEW, Perm.INVENTORY_IMPORT_APPROVE)
    ),
]
ImportApprover = Annotated[
    AuthContext, Depends(require_any_org_permission_of(Perm.INVENTORY_IMPORT_APPROVE))
]
PurchaseAny = Annotated[
    AuthContext,
    Depends(
        require_any_org_permission_of(
            Perm.INVENTORY_READ,
            Perm.INVENTORY_PURCHASE_CREATE,
            Perm.INVENTORY_RECEIVE,
            Perm.INVENTORY_REPORT,
        )
    ),
]
BranchAdjuster = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_ADJUST))]
BranchViewer = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_READ))]
BranchManager = Annotated[
    AuthContext, Depends(require_branch_permission(Perm.INVENTORY_PRODUCT_MANAGE))
]
BranchBuyer = Annotated[
    AuthContext, Depends(require_branch_permission(Perm.INVENTORY_PURCHASE_CREATE))
]
BranchReceiver = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_RECEIVE))]
BranchTransferrer = Annotated[
    AuthContext, Depends(require_branch_permission(Perm.INVENTORY_TRANSFER))
]
BranchConsumer = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_CONSUME))]
BranchImporter = Annotated[
    AuthContext, Depends(require_branch_permission(Perm.INVENTORY_IMPORT_PREVIEW))
]
BranchBiller = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVOICE_CREATE))]
Paging = Annotated[PageParams, Depends(page_params)]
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


def _branch_ok(ctx: AuthContext, org: uuid.UUID, branch_id: uuid.UUID | None, *perms: str) -> None:
    """When a list is narrowed to one branch the caller must hold a viewing right there."""
    if branch_id is not None and not any(ctx.has_permission(p, org, branch_id) for p in perms):
        raise svc.ForbiddenError()


VIEW_PERMS = (Perm.INVENTORY_READ, Perm.INVENTORY_REPORT)


# --------------------------------------------------------------------------- settings
@router.get("/inventory/settings", response_model=SettingsRead)
def get_settings(
    organization_id: uuid.UUID, ctx: SettingsReader, session: DbSession
) -> SettingsRead:
    return svc.read_settings(session, organization_id)


@router.put("/inventory/settings", response_model=SettingsRead)
def put_settings(
    organization_id: uuid.UUID, body: SettingsWrite, ctx: Member, session: DbSession
) -> SettingsRead:
    return svc.write_settings(session, ctx, organization_id, body)


# --------------------------------------------------------------------------- suppliers
@router.get("/suppliers", response_model=Page[SupplierRead])
def list_suppliers(
    organization_id: uuid.UUID,
    ctx: SupplierViewer,
    session: DbSession,
    paging: Paging,
    q: str | None = None,
    supplier_status: Annotated[Literal["active", "inactive"] | None, Query(alias="status")] = None,
) -> Page[SupplierRead]:
    rows, total = svc.list_suppliers(
        session, organization_id, q, supplier_status, paging.limit, paging.offset
    )
    return Page(
        items=[SupplierRead.model_validate(r) for r in rows],
        total=total,
        limit=paging.limit,
        offset=paging.offset,
    )


@router.post("/suppliers", response_model=SupplierRead, status_code=status.HTTP_201_CREATED)
def create_supplier(
    organization_id: uuid.UUID, body: SupplierWrite, ctx: Member, session: DbSession
) -> SupplierRead:
    return SupplierRead.model_validate(svc.create_supplier(session, ctx, organization_id, body))


@router.get("/suppliers/{supplier_id}", response_model=SupplierRead)
def get_supplier(
    organization_id: uuid.UUID, supplier_id: uuid.UUID, ctx: SupplierViewer, session: DbSession
) -> SupplierRead:
    return SupplierRead.model_validate(svc.get_supplier(session, organization_id, supplier_id))


@router.patch("/suppliers/{supplier_id}", response_model=SupplierRead)
def update_supplier(
    organization_id: uuid.UUID,
    supplier_id: uuid.UUID,
    body: SupplierUpdate,
    ctx: Member,
    session: DbSession,
) -> SupplierRead:
    return SupplierRead.model_validate(
        svc.update_supplier(session, ctx, organization_id, supplier_id, body)
    )


# --------------------------------------------------------------------------- products and stock
@router.get("/inventory/products", response_model=Page[LevelRead])
def list_products(
    organization_id: uuid.UUID,
    ctx: Viewer,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    q: str | None = None,
    kind: Literal["consumable", "retail"] | None = None,
    state: Literal["low", "negative"] | None = None,
    in_stock_only: bool = False,
) -> Page[LevelRead]:
    _branch_ok(ctx, organization_id, branch_id, *VIEW_PERMS)
    rows, total = svc.list_levels(
        session,
        organization_id,
        branch_id=branch_id,
        q=q,
        kind=kind,
        state=state,
        include_zero=not in_stock_only,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.get("/inventory/products/{product_id}", response_model=ProductStockRead)
def product_detail(
    organization_id: uuid.UUID, product_id: uuid.UUID, ctx: Viewer, session: DbSession
) -> ProductStockRead:
    return svc.product_stock(session, ctx, organization_id, product_id)


@router.get("/inventory/products/{product_id}/profile", response_model=ProfileRead)
def get_profile(
    organization_id: uuid.UUID, product_id: uuid.UUID, ctx: Viewer, session: DbSession
) -> ProfileRead:
    return svc.get_profile(session, organization_id, product_id)


@router.put("/inventory/products/{product_id}/profile", response_model=ProfileRead)
def put_profile(
    organization_id: uuid.UUID,
    product_id: uuid.UUID,
    body: ProfileWrite,
    ctx: Member,
    session: DbSession,
) -> ProfileRead:
    return svc.put_profile(session, ctx, organization_id, product_id, body)


@router.put(
    "/branches/{branch_id}/inventory/products/{product_id}/settings",
    response_model=BranchSettingRead,
)
def put_branch_setting(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    product_id: uuid.UUID,
    body: BranchSettingWrite,
    ctx: BranchManager,
    session: DbSession,
) -> BranchSettingRead:
    return svc.put_branch_setting(session, ctx, organization_id, branch_id, product_id, body)


# --------------------------------------------------------------------------- dashboard and reports
@router.get("/inventory/overview", response_model=DashboardRead)
def overview(
    organization_id: uuid.UUID,
    ctx: Viewer,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
) -> DashboardRead:
    _branch_ok(ctx, organization_id, branch_id, *VIEW_PERMS)
    return svc.dashboard(session, ctx, organization_id, branch_id)


@router.get("/inventory/reports/movements")
def movement_report(
    organization_id: uuid.UUID,
    ctx: Reporter,
    session: DbSession,
    date_from: date,
    date_to: date,
    branch_id: uuid.UUID | None = None,
) -> dict[str, object]:
    _branch_ok(ctx, organization_id, branch_id, Perm.INVENTORY_REPORT)
    if date_to < date_from:
        raise UnprocessableError("The end date is before the start date.")
    rows = svc.movement_summary(
        session, organization_id, branch_id=branch_id, date_from=date_from, date_to=date_to
    )
    record_audit_event(  # D-15: report views are logged
        session,
        actor_user_id=ctx.profile_id,
        action="report.viewed",
        resource_type="report",
        organization_id=organization_id,
        branch_id=branch_id,
        metadata={"report": "inventory_movements", "from": str(date_from), "to": str(date_to)},
    )
    return {
        "date_from": str(date_from),
        "date_to": str(date_to),
        "branch_id": branch_id,
        "rows": rows,
    }


# --------------------------------------------------------------------------- the ledger
@router.post("/branches/{branch_id}/stock/entries", response_model=list[MovementRead])
def record_entry(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: StockEntry,
    ctx: Member,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> list[MovementRead]:
    rows, created = svc.record_entry(
        session, ctx, organization_id, branch_id, body, _key(idempotency_key)
    )
    _created(response, created)
    return rows


@router.get("/stock/movements", response_model=Page[MovementRead])
def list_movements(
    organization_id: uuid.UUID,
    ctx: Viewer,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    movement_type: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[MovementRead]:
    _branch_ok(ctx, organization_id, branch_id, *VIEW_PERMS)
    rows, total = svc.list_movements(
        session,
        ctx,
        organization_id,
        branch_id=branch_id,
        product_id=product_id,
        movement_type=movement_type,
        date_from=date_from,
        date_to=date_to,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.post("/stock/movements/{movement_id}/reverse", response_model=MovementRead)
def reverse_movement(
    organization_id: uuid.UUID,
    movement_id: uuid.UUID,
    body: ReverseBody,
    ctx: Member,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> MovementRead:
    read, created = svc.reverse_movement(
        session, ctx, organization_id, movement_id, body.reason, _key(idempotency_key)
    )
    _created(response, created)
    return read


@router.get("/stock/batches", response_model=list[BatchRead])
def list_batches(
    organization_id: uuid.UUID,
    ctx: Viewer,
    session: DbSession,
    branch_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    batch_status: Annotated[
        Literal["no_expiry", "ok", "expiring_soon", "expired"] | None, Query(alias="status")
    ] = None,
) -> list[BatchRead]:
    _branch_ok(ctx, organization_id, branch_id, *VIEW_PERMS)
    return svc.list_batches(
        session, organization_id, branch_id=branch_id, product_id=product_id, status=batch_status
    )


# --------------------------------------------------------------------------- purchasing
@router.post("/branches/{branch_id}/purchase-orders", response_model=PurchaseOrderRead)
def create_po(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: PurchaseOrderCreate,
    ctx: BranchBuyer,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> PurchaseOrderRead:
    read, created = svc.create_po(
        session, ctx, organization_id, branch_id, body, _key(idempotency_key)
    )
    _created(response, created)
    return read


@router.get("/purchase-orders", response_model=Page[PurchaseOrderRead])
def list_pos(
    organization_id: uuid.UUID,
    ctx: PurchaseAny,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    po_status: Annotated[
        Literal["draft", "ordered", "cancelled"] | None, Query(alias="status")
    ] = None,
    supplier_id: uuid.UUID | None = None,
) -> Page[PurchaseOrderRead]:
    rows, total = svc.list_pos(
        session,
        organization_id,
        branch_id=branch_id,
        status=po_status,
        supplier_id=supplier_id,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.get("/purchase-orders/{po_id}", response_model=PurchaseOrderRead)
def get_po(
    organization_id: uuid.UUID, po_id: uuid.UUID, ctx: PurchaseAny, session: DbSession
) -> PurchaseOrderRead:
    return svc.po_read(session, organization_id, [svc.get_po(session, organization_id, po_id)])[0]


@router.post("/purchase-orders/{po_id}/place", response_model=PurchaseOrderRead)
def place_po(
    organization_id: uuid.UUID, po_id: uuid.UUID, ctx: Member, session: DbSession
) -> PurchaseOrderRead:
    return svc.place_po(session, ctx, organization_id, po_id)


@router.post("/purchase-orders/{po_id}/cancel", response_model=PurchaseOrderRead)
def cancel_po(
    organization_id: uuid.UUID, po_id: uuid.UUID, body: CancelBody, ctx: Member, session: DbSession
) -> PurchaseOrderRead:
    return svc.cancel_po(session, ctx, organization_id, po_id, body.reason)


@router.post("/branches/{branch_id}/goods-receipts", response_model=ReceiptRead)
def create_receipt(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: ReceiptCreate,
    ctx: BranchReceiver,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> ReceiptRead:
    read, created = svc.create_receipt(
        session, ctx, organization_id, branch_id, body, _key(idempotency_key)
    )
    _created(response, created)
    return read


@router.get("/goods-receipts", response_model=Page[ReceiptRead])
def list_receipts(
    organization_id: uuid.UUID,
    ctx: PurchaseAny,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    purchase_order_id: uuid.UUID | None = None,
) -> Page[ReceiptRead]:
    rows, total = svc.list_receipts(
        session,
        organization_id,
        branch_id=branch_id,
        purchase_order_id=purchase_order_id,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


# --------------------------------------------------------------------------- transfers
@router.post("/branches/{branch_id}/transfers", response_model=TransferRead)
def create_transfer(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: TransferCreate,
    ctx: BranchTransferrer,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> TransferRead:
    read, created = svc.create_transfer(
        session, ctx, organization_id, branch_id, body, _key(idempotency_key)
    )
    _created(response, created)
    return read


@router.get("/inventory/branches")
def inventory_branches(
    organization_id: uuid.UUID,
    ctx: Annotated[
        AuthContext,
        Depends(
            require_any_org_permission_of(
                Perm.INVENTORY_TRANSFER, Perm.INVENTORY_READ, Perm.INVENTORY_REPORT
            )
        ),
    ],
    session: DbSession,
) -> list[dict[str, str]]:
    """The organization's active branches (id, name, code): the destinations a transfer may name."""
    return list(svc.transfer_branches(session, organization_id).values())


@router.get("/transfers", response_model=Page[TransferRead])
def list_transfers(
    organization_id: uuid.UUID,
    ctx: Annotated[
        AuthContext,
        Depends(
            require_any_org_permission_of(
                Perm.INVENTORY_TRANSFER, Perm.INVENTORY_READ, Perm.INVENTORY_REPORT
            )
        ),
    ],
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    transfer_status: Annotated[
        Literal["requested", "dispatched", "received", "cancelled"] | None, Query(alias="status")
    ] = None,
) -> Page[TransferRead]:
    rows, total = svc.list_transfers(
        session,
        organization_id,
        branch_id=branch_id,
        status=transfer_status,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.get("/transfers/{transfer_id}", response_model=TransferRead)
def get_transfer(
    organization_id: uuid.UUID, transfer_id: uuid.UUID, ctx: TransferAny, session: DbSession
) -> TransferRead:
    return svc._transfer_read(
        session, organization_id, [svc.get_transfer(session, organization_id, transfer_id)]
    )[0]


@router.post("/transfers/{transfer_id}/dispatch", response_model=TransferRead)
def dispatch_transfer(
    organization_id: uuid.UUID,
    transfer_id: uuid.UUID,
    ctx: Member,
    session: DbSession,
    body: DispatchBody | None = None,
) -> TransferRead:
    quantities = {line.line_id: line.quantity for line in (body.lines if body else [])}
    return svc.dispatch_transfer(session, ctx, organization_id, transfer_id, quantities)


@router.post("/transfers/{transfer_id}/receive", response_model=TransferRead)
def receive_transfer(
    organization_id: uuid.UUID,
    transfer_id: uuid.UUID,
    body: ReceiveBody,
    ctx: Member,
    session: DbSession,
) -> TransferRead:
    received = {line.line_id: line.received_quantity for line in body.lines}
    return svc.receive_transfer(session, ctx, organization_id, transfer_id, received, body.note)


@router.post("/transfers/{transfer_id}/cancel", response_model=TransferRead)
def cancel_transfer(
    organization_id: uuid.UUID,
    transfer_id: uuid.UUID,
    body: CancelBody,
    ctx: Member,
    session: DbSession,
) -> TransferRead:
    return svc.cancel_transfer(session, ctx, organization_id, transfer_id, body.reason)


# --------------------------------------------------------------------------- service consumption
@router.get("/branches/{branch_id}/consumption/pending")
def consumption_pending(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: BranchConsumer, session: DbSession
) -> dict[str, object]:
    trigger, rows = cons.pending(session, ctx, organization_id, branch_id)
    items: list[PendingConsumption] = rows
    return {"trigger": trigger, "items": items}


@router.get("/consumption/preview", response_model=ConsumptionPreview)
def consumption_preview(
    organization_id: uuid.UUID,
    ctx: ConsumeOrOwn,
    session: DbSession,
    appointment_service_id: uuid.UUID | None = None,
    invoice_line_id: uuid.UUID | None = None,
) -> ConsumptionPreview:
    if (appointment_service_id is None) == (invoice_line_id is None):
        raise UnprocessableError("Name exactly one appointment service or invoice line.")
    return cons.preview(session, ctx, organization_id, appointment_service_id, invoice_line_id)


@router.post("/consumption", response_model=ConsumptionRead)
def consumption_confirm(
    organization_id: uuid.UUID,
    body: ConsumptionConfirm,
    ctx: ConsumeOrOwn,
    session: DbSession,
    response: Response,
    idempotency_key: IdempotencyHeader,
) -> ConsumptionRead:
    read, created = cons.confirm(session, ctx, organization_id, body, _key(idempotency_key))
    _created(response, created)
    return read


@router.get("/consumption", response_model=Page[ConsumptionRead])
def consumption_list(
    organization_id: uuid.UUID,
    ctx: Annotated[
        AuthContext,
        Depends(
            require_any_org_permission_of(
                Perm.INVENTORY_CONSUME, Perm.INVENTORY_READ, Perm.INVENTORY_REPORT
            )
        ),
    ],
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
    consumption_status: Annotated[
        Literal["confirmed", "reversed"] | None, Query(alias="status")
    ] = None,
) -> Page[ConsumptionRead]:
    rows, total = cons.list_consumptions(
        session,
        organization_id,
        branch_id=branch_id,
        status=consumption_status,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.get("/consumption/review-queue", response_model=Page[ConsumptionRead])
def consumption_review_queue(
    organization_id: uuid.UUID,
    ctx: ConsumeReviewer,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
) -> Page[ConsumptionRead]:
    """Usage that went over the tolerance and nobody has reviewed yet (only branches the caller may review)."""
    rows, total = cons.list_consumptions(
        session,
        organization_id,
        branch_id=branch_id,
        status="confirmed",
        limit=paging.limit,
        offset=paging.offset,
        review_status="pending",
    )
    allowed = [
        r
        for r in rows
        if ctx.has_permission(Perm.INVENTORY_CONSUME_REVIEW, organization_id, r.branch_id)
    ]
    return Page(
        items=allowed,
        total=total if len(allowed) == len(rows) else len(allowed),
        limit=paging.limit,
        offset=paging.offset,
    )


@router.post("/consumption/{consumption_id}/review", response_model=ConsumptionRead)
def consumption_review(
    organization_id: uuid.UUID,
    consumption_id: uuid.UUID,
    body: ReviewBody,
    ctx: ConsumeReviewer,
    session: DbSession,
) -> ConsumptionRead:
    return cons.review(session, ctx, organization_id, consumption_id, body.note)


@router.post("/consumption/{consumption_id}/reverse", response_model=ConsumptionRead)
def consumption_reverse(
    organization_id: uuid.UUID,
    consumption_id: uuid.UUID,
    body: ReverseBody,
    ctx: ConsumeAny,
    session: DbSession,
) -> ConsumptionRead:
    return cons.reverse(session, ctx, organization_id, consumption_id, body.reason)


# --------------------------------------------------------------------------- retail products and posting
@router.get("/branches/{branch_id}/retail-products", response_model=list[RetailProductRead])
def retail_products(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: BranchBiller, session: DbSession
) -> list[RetailProductRead]:
    rows = session.execute(
        text(
            "SELECT id, name, brand, base_unit, retail_price FROM salonos_private.retail_products_for_sale(:o, :b)"
        ),
        {"o": organization_id, "b": branch_id},
    ).all()
    return [
        RetailProductRead(id=r[0], name=r[1], brand=r[2], base_unit=r[3], retail_price=r[4])
        for r in rows
    ]


def _invoice(session: Session, org: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
    invoice = session.scalars(
        select(Invoice).where(Invoice.organization_id == org, Invoice.id == invoice_id)
    ).first()
    if invoice is None:
        raise NotFoundError()
    return invoice


@router.get("/invoices/{invoice_id}/stock", response_model=PostingResult)
def invoice_stock(
    organization_id: uuid.UUID,
    invoice_id: uuid.UUID,
    ctx: Annotated[
        AuthContext,
        Depends(
            require_any_org_permission_of(
                Perm.INVOICE_READ, Perm.INVENTORY_READ, Perm.INVENTORY_ADJUST
            )
        ),
    ],
    session: DbSession,
) -> PostingResult:
    return cons.posting_status(
        session, organization_id, _invoice(session, organization_id, invoice_id)
    )


@router.post("/invoices/{invoice_id}/stock-posting", response_model=PostingResult)
def post_invoice_stock(
    organization_id: uuid.UUID, invoice_id: uuid.UUID, ctx: Member, session: DbSession
) -> PostingResult:
    """Explicitly post the retail stock of an invoice (needs inventory.adjust at the invoice's branch)."""
    return cons.post_invoice_stock(
        session, ctx, organization_id, _invoice(session, organization_id, invoice_id), mode="manual"
    )


# --------------------------------------------------------------------------- stock-sheet import
async def _body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > imports.MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")
    content = await request.body()
    if len(content) > imports.MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")
    if not content:
        raise UnprocessableError("The request body is empty; send the file's bytes.")
    return content


@router.post("/branches/{branch_id}/inventory/imports/inspect")
async def import_inspect(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    request: Request,
    ctx: BranchImporter,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
) -> dict[str, object]:
    content = await _body(request)
    return await run_in_threadpool(imports.inspect_file, content, filename)


@router.post("/branches/{branch_id}/inventory/imports/preview", response_model=ImportPreviewRead)
async def import_preview(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    request: Request,
    ctx: BranchImporter,
    session: DbSession,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    mapping: Annotated[str, Query(description="JSON-encoded ImportMapping")],
) -> ImportPreviewRead:
    try:
        parsed = ImportMapping.model_validate_json(mapping)
    except ValueError as exc:
        raise UnprocessableError("The column mapping is not valid.") from exc
    content = await _body(request)
    return await run_in_threadpool(
        imports.preview_import, session, ctx, organization_id, branch_id, content, filename, parsed
    )


@router.get("/inventory/imports", response_model=Page[ImportBatchRead])
def list_imports(
    organization_id: uuid.UUID,
    ctx: ImportViewer,
    session: DbSession,
    paging: Paging,
    branch_id: uuid.UUID | None = None,
) -> Page[ImportBatchRead]:
    rows, total = imports.list_imports(
        session, organization_id, branch_id, paging.limit, paging.offset
    )
    return Page(items=rows, total=total, limit=paging.limit, offset=paging.offset)


@router.get("/inventory/imports/{batch_id}", response_model=ImportPreviewRead)
def get_import(
    organization_id: uuid.UUID, batch_id: uuid.UUID, ctx: ImportViewer, session: DbSession
) -> ImportPreviewRead:
    return imports.read_import(session, organization_id, batch_id)


@router.post("/inventory/imports/{batch_id}/approve", response_model=ImportBatchRead)
def approve_import(
    organization_id: uuid.UUID,
    batch_id: uuid.UUID,
    body: ImportApprove,
    ctx: ImportApprover,
    session: DbSession,
) -> ImportBatchRead:
    return imports.approve_import(
        session, ctx, organization_id, batch_id, body.as_of_date, body.note
    )


@router.post("/inventory/imports/{batch_id}/reject", response_model=ImportBatchRead)
def reject_import(
    organization_id: uuid.UUID, batch_id: uuid.UUID, ctx: ImportApprover, session: DbSession
) -> ImportBatchRead:
    return imports.reject_import(session, ctx, organization_id, batch_id)

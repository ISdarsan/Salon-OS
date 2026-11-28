"""Stage 11: shelf zones, private shelf photos and the accuracy people actually measured. Counting happens in the
background worker; nothing here changes stock."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_session, require_branch_permission
from app.core.config import Settings, get_settings
from app.core.context import AuthContext
from app.core.errors import NotFoundError, PayloadTooLargeError
from app.core.permissions import Perm
from app.models import ShelfPhoto, ShelfZone
from app.schemas.vision import (
    AccuracyRead,
    PhotoDetail,
    PhotoRead,
    ZoneCreate,
    ZoneObservation,
    ZoneRead,
)
from app.services.vision import service

router = APIRouter(
    prefix="/organizations/{organization_id}/branches/{branch_id}", tags=["shelf vision"]
)
Db = Annotated[Session, Depends(get_session)]
Cfg = Annotated[Settings, Depends(get_settings)]
Adjuster = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_ADJUST))]
Viewer = Annotated[AuthContext, Depends(require_branch_permission(Perm.INVENTORY_READ))]


async def limited_body(request: Request, settings: Cfg) -> bytes:
    """The raw body, refused as soon as it is known to exceed the limit: by the declared length before reading anything,
    and again while streaming (a client may lie about, or omit, the length). Listed after the permission check, so a person
    without the right is refused before any bytes are read."""
    limit = settings.vision_max_upload_bytes
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise PayloadTooLargeError()
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > limit:
            raise PayloadTooLargeError()
        chunks.append(chunk)
    return b"".join(chunks)


@router.get(
    "/shelf-zones", response_model=list[ZoneRead], summary="Active shelf zones of the branch"
)
def list_zones(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: Viewer, session: Db
) -> list[ShelfZone]:
    return service.list_zones(session, organization_id, branch_id)


@router.post(
    "/shelf-zones",
    response_model=ZoneRead,
    status_code=status.HTTP_201_CREATED,
    summary="Define a zone: a rectangle on the fixed reference view that holds ONE product",
)
def create_zone(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: ZoneCreate,
    ctx: Adjuster,
    session: Db,
) -> ShelfZone:
    return service.create_zone(
        session,
        ctx,
        organization_id,
        branch_id,
        product_id=body.product_id,
        name=body.name,
        box=(body.x0, body.y0, body.x1, body.y1),
    )


@router.post("/shelf-zones/{zone_id}/retire", status_code=status.HTTP_204_NO_CONTENT)
def retire_zone(
    organization_id: uuid.UUID, branch_id: uuid.UUID, zone_id: uuid.UUID, ctx: Adjuster, session: Db
) -> Response:
    service.retire_zone(session, ctx, organization_id, branch_id, zone_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/shelf-photos",
    response_model=PhotoRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a shelf photo (raw JPEG or PNG body). It is queued; the worker checks quality and counts",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
def upload_photo(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Adjuster,
    data: Annotated[bytes, Depends(limited_body)],
    session: Db,
    settings: Cfg,
) -> ShelfPhoto:
    return service.upload_photo(session, ctx, settings, organization_id, branch_id, data)


@router.post("/shelf-photos/{photo_id}/retry", response_model=PhotoRead)
def retry_photo(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    photo_id: uuid.UUID,
    ctx: Adjuster,
    session: Db,
) -> ShelfPhoto:
    return service.retry_photo(session, ctx, organization_id, branch_id, photo_id)


@router.get("/shelf-photos", response_model=list[PhotoRead], summary="Recent shelf photos")
def list_photos(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    ctx: Viewer,
    session: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ShelfPhoto]:
    return service.list_photos(session, organization_id, branch_id, limit)


@router.get(
    "/shelf-photos/{photo_id}",
    response_model=PhotoDetail,
    summary="A photo with its counts per zone",
)
def get_photo(
    organization_id: uuid.UUID, branch_id: uuid.UUID, photo_id: uuid.UUID, ctx: Viewer, session: Db
) -> PhotoDetail:
    photo = service.get_photo(session, organization_id, branch_id, photo_id)
    return PhotoDetail(
        **PhotoRead.model_validate(photo).model_dump(),
        observations=[
            ZoneObservation(**o)
            for o in service.photo_observations(session, organization_id, photo_id)
        ],
    )


@router.get(
    "/shelf-photos/{photo_id}/image",
    summary="The private image, only for people who may read stock; never cached",
    response_class=Response,
)
def get_image(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    photo_id: uuid.UUID,
    ctx: Viewer,
    session: Db,
    settings: Cfg,
) -> Response:
    photo = service.get_photo(session, organization_id, branch_id, photo_id)
    path = service.storage_path(settings, photo.storage_key)
    if photo.deleted_at is not None or not path.is_file():
        raise NotFoundError()
    return Response(
        content=path.read_bytes(),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/shelf-vision/accuracy",
    response_model=AccuracyRead,
    summary="Vision counts against people's verified counts",
)
def accuracy(
    organization_id: uuid.UUID, branch_id: uuid.UUID, ctx: Viewer, session: Db
) -> dict[str, object]:
    return service.accuracy_summary(session, organization_id, branch_id)

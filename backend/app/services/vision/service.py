"""Shelf zones and private photos: what a person with the inventory rights may do. Nothing here changes stock."""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.context import AuthContext
from app.core.errors import ConflictError, NotFoundError, TooManyRequestsError, UnprocessableError
from app.models import Product, ShelfPhoto, ShelfZone
from app.services.audit_service import record_audit_event

MAX_PIXELS = 25_000_000  # refuse decompression bombs before decoding
ALLOWED = {"JPEG", "PNG"}


def storage_path(settings: Settings, key: str) -> Path:
    return Path(settings.vision_storage_dir) / key


# ------------------------------------------------------------------------------------------------ zones
def create_zone(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch: uuid.UUID,
    *,
    product_id: uuid.UUID,
    name: str,
    box: tuple[Decimal, Decimal, Decimal, Decimal],
) -> ShelfZone:
    product = session.scalars(
        select(Product).where(Product.organization_id == org, Product.id == product_id)
    ).first()
    if product is None:
        raise NotFoundError()
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise UnprocessableError("A zone must lie inside the image (fractions 0 to 1).")
    taken = session.scalar(
        select(ShelfZone.id).where(
            ShelfZone.organization_id == org,
            ShelfZone.branch_id == branch,
            ShelfZone.name == name,
            ShelfZone.status == "active",
        )
    )
    if taken is not None:
        raise ConflictError("A zone with this name already exists in this branch.")
    same_product = session.scalar(
        select(ShelfZone.id).where(
            ShelfZone.organization_id == org,
            ShelfZone.branch_id == branch,
            ShelfZone.product_id == product_id,
            ShelfZone.status == "active",
        )
    )
    if same_product is not None:
        raise ConflictError("This product already has a zone in this branch.")
    for other in list_zones(session, org, branch):
        if x0 < other.x1 and other.x0 < x1 and y0 < other.y1 and other.y0 < y1:
            raise ConflictError(
                "A zone may not overlap another active zone (units would count twice)."
            )
    zone = ShelfZone(
        organization_id=org,
        branch_id=branch,
        product_id=product_id,
        name=name,
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        created_by=ctx.profile_id,
    )
    session.add(zone)
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="shelf_zone.created",
        resource_type="shelf_zone",
        resource_id=zone.id,
        organization_id=org,
        branch_id=branch,
        metadata={"product_id": str(product_id)},
    )
    return zone


def list_zones(session: Session, org: uuid.UUID, branch: uuid.UUID) -> list[ShelfZone]:
    return list(
        session.scalars(
            select(ShelfZone)
            .where(
                ShelfZone.organization_id == org,
                ShelfZone.branch_id == branch,
                ShelfZone.status == "active",
            )
            .order_by(ShelfZone.name)
        )
    )


def retire_zone(
    session: Session, ctx: AuthContext, org: uuid.UUID, branch: uuid.UUID, zone_id: uuid.UUID
) -> None:
    zone = session.scalars(
        select(ShelfZone).where(
            ShelfZone.organization_id == org,
            ShelfZone.branch_id == branch,
            ShelfZone.id == zone_id,
            ShelfZone.status == "active",
        )
    ).first()
    if zone is None:
        raise NotFoundError()
    zone.status = "retired"  # old observations keep pointing at it
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="shelf_zone.retired",
        resource_type="shelf_zone",
        resource_id=zone_id,
        organization_id=org,
        branch_id=branch,
        metadata={},
    )


# ------------------------------------------------------------------------------------------------ photos
def _check_quota(
    session: Session, ctx: AuthContext, settings: Settings, incoming: int, now: datetime
) -> None:
    """Per-person quota over the last 24 hours, counted from what is already stored (so it survives restarts)."""
    used, size = session.execute(
        select(func.count(ShelfPhoto.id), func.coalesce(func.sum(ShelfPhoto.byte_size), 0)).where(
            ShelfPhoto.uploaded_by == ctx.profile_id,
            ShelfPhoto.uploaded_at > now - timedelta(hours=24),
        )
    ).one()
    if (
        used >= settings.vision_user_daily_photos
        or int(size) + incoming > settings.vision_user_daily_bytes
    ):
        raise TooManyRequestsError()


def upload_photo(
    session: Session,
    ctx: AuthContext,
    settings: Settings,
    org: uuid.UUID,
    branch: uuid.UUID,
    data: bytes,
    now: datetime | None = None,
) -> ShelfPhoto:
    """Validate the bytes really are a JPEG or PNG, apply the camera rotation and re-encode WITHOUT metadata (no GPS or
    device data is kept), store privately under a generated name and queue it for the worker."""
    if not data or len(data) > settings.vision_max_upload_bytes:
        raise UnprocessableError("The photo is empty or too large.")
    _check_quota(session, ctx, settings, len(data), now or datetime.now(UTC))
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in ALLOWED or probe.width * probe.height > MAX_PIXELS:
                raise UnprocessableError("Only JPEG or PNG photos of normal size are accepted.")
            image = ImageOps.exif_transpose(probe).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise UnprocessableError("The file is not a readable image.") from None
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    clean = buffer.getvalue()
    key = f"{uuid.uuid4().hex}.jpg"
    path = storage_path(settings, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(clean)
    now = now or datetime.now(UTC)
    try:
        photo = ShelfPhoto(
            organization_id=org,
            branch_id=branch,
            storage_key=key,
            sha256=hashlib.sha256(clean).hexdigest(),
            width=image.width,
            height=image.height,
            byte_size=len(clean),
            uploaded_by=ctx.profile_id,
            retain_until=now + timedelta(days=settings.vision_retention_days),
        )
        session.add(photo)
        session.flush()
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action="shelf_photo.uploaded",
            resource_type="shelf_photo",
            resource_id=photo.id,
            organization_id=org,
            branch_id=branch,
            metadata={"bytes": len(clean)},
        )
    except Exception:
        path.unlink(missing_ok=True)  # the file was created by this request
        raise
    return photo


def get_photo(
    session: Session, org: uuid.UUID, branch: uuid.UUID, photo_id: uuid.UUID
) -> ShelfPhoto:
    photo = session.scalars(
        select(ShelfPhoto).where(
            ShelfPhoto.organization_id == org,
            ShelfPhoto.branch_id == branch,
            ShelfPhoto.id == photo_id,
        )
    ).first()
    if photo is None:
        raise NotFoundError()
    return photo


def list_photos(
    session: Session, org: uuid.UUID, branch: uuid.UUID, limit: int = 50
) -> list[ShelfPhoto]:
    return list(
        session.scalars(
            select(ShelfPhoto)
            .where(ShelfPhoto.organization_id == org, ShelfPhoto.branch_id == branch)
            .order_by(ShelfPhoto.uploaded_at.desc())
            .limit(limit)
        )
    )


def retry_photo(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    branch: uuid.UUID,
    photo_id: uuid.UUID,
) -> ShelfPhoto:
    photo = session.scalars(
        select(ShelfPhoto).where(
            ShelfPhoto.organization_id == org,
            ShelfPhoto.branch_id == branch,
            ShelfPhoto.id == photo_id,
            ShelfPhoto.status == "failed",
        )
    ).first()
    if photo is None:
        raise NotFoundError()
    photo.status = "queued"
    photo.reject_reason = None
    photo.error_code = None
    photo.processed_at = None
    session.flush()
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="shelf_photo.retry",
        resource_type="shelf_photo",
        resource_id=photo.id,
        organization_id=org,
        branch_id=branch,
        metadata={},
    )
    return photo


def photo_observations(
    session: Session, org: uuid.UUID, photo_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            "SELECT o.id, o.zone_id, z.name, o.product_id, p.name, o.counted_units, o.mean_score, o.boxes, "
            "o.verified_units, o.model_version, coalesce(l.quantity, 0) "
            "FROM salonos.shelf_observations o "
            "LEFT JOIN salonos.shelf_zones z ON z.organization_id = o.organization_id AND z.id = o.zone_id "
            "JOIN salonos.products p ON p.organization_id = o.organization_id AND p.id = o.product_id "
            "LEFT JOIN salonos.stock_levels l ON l.organization_id = o.organization_id AND l.branch_id = o.branch_id "
            "AND l.product_id = o.product_id WHERE o.organization_id = :o AND o.photo_id = :p ORDER BY z.name"
        ),
        {"o": org, "p": photo_id},
    ).all()
    return [
        {
            "observation_id": r[0],
            "zone_id": r[1],
            "zone_name": r[2],
            "product_id": r[3],
            "product_name": r[4],
            "counted_units": r[5],
            "mean_score": None if r[6] is None else float(r[6]),
            "boxes": r[7],
            "verified_units": r[8],
            "model_version": r[9],
            "ledger_quantity": str(r[10]),
        }
        for r in rows
    ]


def accuracy_summary(session: Session, org: uuid.UUID, branch: uuid.UUID) -> dict[str, Any]:
    """How the vision counts fared against what people verified on the shelf (only verified counts are measurable)."""
    row = session.execute(
        text(
            "SELECT count(*), count(*) FILTER (WHERE verified_units = counted_units), "
            "count(*) FILTER (WHERE verified_units <> counted_units), "
            "count(*) FILTER (WHERE abs(verified_units - counted_units) <= 1), "
            "coalesce(avg(abs(verified_units - counted_units)), 0) FROM salonos.shelf_observations "
            "WHERE organization_id = :o AND branch_id = :b AND source = 'vision' AND verified_at IS NOT NULL"
        ),
        {"o": org, "b": branch},
    ).one()
    total = int(row[0])
    unverified = int(
        session.scalar(
            text(
                "SELECT count(*) FROM salonos.shelf_observations WHERE organization_id = :o AND branch_id = :b "
                "AND source = 'vision' AND verified_at IS NULL"
            ),
            {"o": org, "b": branch},
        )
        or 0
    )
    return {
        "verified": total,
        "unverified": unverified,
        "verified_share": None
        if total + unverified == 0
        else round(total / (total + unverified), 4),
        "confirmed": int(row[1]),
        "corrected": int(row[2]),
        "correction_rate": None if total == 0 else round(int(row[2]) / total, 4),
        "within_one_rate": None if total == 0 else round(int(row[3]) / total, 4),
        "mean_absolute_error": round(float(row[4]), 3),
        "target_within_one": 0.9,  # DEFAULT pilot target (master section 6); the true value is reported, hit or not
    }

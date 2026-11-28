"""The background half of the vision flow: queued photo -> quality gate -> detector -> count per zone -> observation.

An observation is EVIDENCE: it feeds scenario S1 (a person is asked to check), and never changes stock by itself.
Failures keep a short code only. With no detector configured nothing is processed and nothing is invented."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import Database
from app.services.vision import quality
from app.services.vision.counting import Zone, count_zones
from app.services.vision.detector import Detector, DetectorError
from app.services.vision.service import storage_path

logger = logging.getLogger(__name__)
PHOTOS_PER_CYCLE = 5


def _claim(database: Database) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str] | None:
    with database.admin_connection() as conn:
        row = conn.execute(
            text(
                "UPDATE salonos.shelf_photos SET status = 'processing' WHERE id = ("
                "SELECT id FROM salonos.shelf_photos WHERE status = 'queued' AND deleted_at IS NULL "
                "ORDER BY uploaded_at LIMIT 1 FOR UPDATE SKIP LOCKED) "
                "RETURNING id, organization_id, branch_id, storage_key"
            )
        ).first()
        conn.commit()
    return None if row is None else (row[0], row[1], row[2], row[3])


def _finish(
    database: Database,
    photo_id: uuid.UUID,
    status: str,
    *,
    reason: str | None = None,
    error: str | None = None,
    q: dict[str, object] | None = None,
    version: str | None = None,
) -> None:
    with database.admin_connection() as conn:
        conn.execute(
            text(
                "UPDATE salonos.shelf_photos SET status = :s, reject_reason = :r, error_code = :e, "
                "quality = coalesce(cast(:q as jsonb), quality), model_version = :v, processed_at = now() WHERE id = :i"
            ),
            {
                "s": status,
                "r": reason,
                "e": error,
                "q": None if q is None else json.dumps(q),
                "v": version,
                "i": photo_id,
            },
        )
        conn.commit()


def process_photos(
    database: Database,
    settings: Settings,
    detector: Detector | None,
    *,
    limit: int = PHOTOS_PER_CYCLE,
) -> int:
    """Returns the number of photos finished (counted, rejected or failed)."""
    if detector is None:
        return 0
    with (
        database.admin_connection() as conn
    ):  # a photo claimed by a worker that died is marked failed after an hour
        conn.execute(
            text(
                "UPDATE salonos.shelf_photos SET status = 'failed', error_code = 'worker_interrupted', "
                "processed_at = now() WHERE status = 'processing' AND uploaded_at < now() - interval '1 hour'"
            )
        )
        conn.commit()
    done = 0
    for _ in range(limit):
        claimed = _claim(database)
        if claimed is None:
            break
        photo_id, org, branch, key = claimed
        path = storage_path(settings, key)
        try:
            with Image.open(path) as img:
                q = quality.assess(img.convert("RGB"), settings)
            if not q.ok:
                _finish(database, photo_id, "rejected", reason=q.reasons[0], q=q.as_dict())
                done += 1
                continue
            found = detector.detect(path)
            with database.admin_connection() as conn, Session(conn) as session:
                zones = [
                    Zone(r[0], r[1], r[2], r[3], r[4], r[5])
                    for r in session.execute(
                        text(
                            "SELECT id, product_id, x0, y0, x1, y1 FROM salonos.shelf_zones WHERE organization_id = :o "
                            "AND branch_id = :b AND status = 'active'"
                        ),
                        {"o": org, "b": branch},
                    )
                ]
                counts = count_zones(
                    found.detections,
                    found.width,
                    found.height,
                    zones,
                    settings.vision_score_threshold,
                )
                for c in counts:
                    session.execute(
                        text(
                            "INSERT INTO salonos.shelf_observations (organization_id, branch_id, product_id, "
                            "counted_units, source, image_ref, model_version, photo_id, zone_id, mean_score, boxes) "
                            "VALUES (:o, :b, :p, :n, 'vision', :ref, :v, :ph, :z, :ms, cast(:bx as jsonb))"
                        ),
                        {
                            "o": org,
                            "b": branch,
                            "p": c.product_id,
                            "n": c.count,
                            "ref": f"shelf_photo:{photo_id}",
                            "v": detector.version[:80],
                            "ph": photo_id,
                            "z": c.zone_id,
                            "ms": None if c.mean_score is None else Decimal(str(c.mean_score)),
                            "bx": json.dumps(c.boxes),
                        },
                    )
                session.commit()
            _finish(database, photo_id, "done", q=q.as_dict(), version=detector.version[:80])
        except DetectorError as error:
            logger.error("shelf photo not counted: %s", error.code)
            _finish(database, photo_id, "failed", error=error.code)
        except Exception as error:  # a broken file or a database problem: record the class, go on
            logger.error("shelf photo failed: %s", type(error).__name__)
            _finish(database, photo_id, "failed", error=type(error).__name__[:60])
        done += 1
    return done


def purge_expired(database: Database, settings: Settings, now: datetime | None = None) -> int:
    """Retention: delete the image file of every photo past its date. Counts, boxes and verdicts stay (no image in them)."""
    now = now or datetime.now(UTC)
    with database.admin_connection() as conn:
        rows = conn.execute(
            text(
                "SELECT id, storage_key FROM salonos.shelf_photos WHERE deleted_at IS NULL AND retain_until <= :n "
                "LIMIT 200"
            ),
            {"n": now},
        ).all()
        for photo_id, key in rows:
            storage_path(settings, key).unlink(missing_ok=True)  # a file this system wrote itself
            conn.execute(
                text("UPDATE salonos.shelf_photos SET deleted_at = :n WHERE id = :i"),
                {"n": now, "i": photo_id},
            )
        conn.commit()
    return len(rows)

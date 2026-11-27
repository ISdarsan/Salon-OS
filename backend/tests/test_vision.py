# ruff: noqa: F811
"""Stage 11: shelf photos -> quality gate -> counts per zone -> evidence -> scenario S1 -> a person's verdict.

The detector is a scripted fake here (its real accuracy is measured separately on the existing local data, see
docs/master/stage-11.md). Everything else is the real code. Synthetic images only; no people appear in any of them."""

from __future__ import annotations

import io
import json
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.services.notification_provider import FakeProvider
from app.services.notification_worker import run_cycle
from app.services.vision import pipeline
from app.services.vision.counting import Detection, Zone, count_zones
from app.services.vision.detector import Detected, DetectorError
from tests.agent_business_helpers import stocked
from tests.agent_helpers import AG
from tests.api_helpers import auth
from tests.test_phase4_migration import scratch_url  # noqa: F401
from tests.test_scenarios import _case_for, _level, _pipeline, _run_case

W, H = 800, 1000


# ------------------------------------------------------------------------------------------------ helpers
def sharp_jpeg(brightness: int = 128, size: tuple[int, int] = (W, H), exif: bool = False) -> bytes:
    """A high-contrast pattern (sharp); `brightness` shifts it darker or lighter."""
    image = Image.new("RGB", size, (brightness,) * 3)
    draw = ImageDraw.Draw(image)
    amp = min(brightness, 255 - brightness, 100)
    for x in range(0, size[0], 16):
        for y in range(0, size[1], 16):
            if (x // 16 + y // 16) % 2:
                v = brightness + amp
                draw.rectangle((x, y, x + 15, y + 15), fill=(v, v, v))
            else:
                v = brightness - amp
                draw.rectangle((x, y, x + 15, y + 15), fill=(v, v, v))
    out = io.BytesIO()
    if exif:
        data = Image.Exif()
        data[0x010F] = "SyntheticCameraMaker"
        data[0x8825] = {1: "N", 2: (12.0, 0.0, 0.0)}  # a GPS block that must NOT survive
        image.save(out, format="JPEG", exif=data)
    else:
        image.save(out, format="JPEG")
    return out.getvalue()


class ScriptedDetector:
    version = "scripted-detector:test/1"

    def __init__(self, detections: list[Detection] | Exception) -> None:
        self.script = detections
        self.calls = 0

    def detect(self, path: Path) -> Detected:
        self.calls += 1
        if isinstance(self.script, Exception):
            raise self.script
        return Detected(W, H, self.script)

    def close(self) -> None:
        pass


def box(cx: float, cy: float, score: float = 0.9, half: float = 20) -> Detection:
    """A detection centred at fractions (cx, cy) of the image."""
    x, y = cx * W, cy * H
    return Detection(x - half, y - half, x + half, y + half, score)


@pytest.fixture
def settings(ag: AG, tmp_path: Path) -> Iterator[Settings]:
    s = Settings(_env_file=None, environment="test", vision_storage_dir=str(tmp_path))  # type: ignore[call-arg]
    ag.api.client.app.dependency_overrides[get_settings] = lambda: s  # type: ignore[attr-defined]
    yield s
    ag.api.client.app.dependency_overrides.pop(get_settings, None)  # type: ignore[attr-defined]


def _url(ag: AG, tail: str) -> str:
    return ag.api.url(f"/branches/{ag.world.branch_a1}/{tail}")


def _upload(ag: AG, who: Any, data: bytes) -> Any:
    return ag.api.client.post(
        _url(ag, "shelf-photos"),
        content=data,
        headers={**auth(ag.keys, who), "Content-Type": "application/octet-stream"},
    )


def _zone(
    ag: AG, product: uuid.UUID, name: str, box_: tuple[float, float, float, float]
) -> uuid.UUID:
    response = ag.api.post(
        ag.world.manager_a1,
        f"/branches/{ag.world.branch_a1}/shelf-zones",
        {
            "product_id": str(product),
            "name": name,
            "x0": box_[0],
            "y0": box_[1],
            "x1": box_[2],
            "y1": box_[3],
        },
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


def _observations(ag: AG, photo: str) -> list[Any]:
    return list(
        ag.admin.execute(
            text(
                "SELECT zone_id, counted_units, mean_score, model_version, boxes FROM salonos.shelf_observations "
                "WHERE photo_id = :p ORDER BY counted_units"
            ),
            {"p": photo},
        ).all()
    )


def _photo_row(ag: AG, photo: str) -> Any:
    ag.admin.rollback()
    return ag.admin.execute(
        text(
            "SELECT status, reject_reason, error_code, quality FROM salonos.shelf_photos WHERE id = :p"
        ),
        {"p": photo},
    ).one()


# ------------------------------------------------------------------------------------------------ counting
def test_a_unit_is_counted_in_the_zone_holding_its_centre_once_and_low_scores_are_ignored() -> None:
    left = Zone(
        uuid.uuid4(), uuid.uuid4(), Decimal("0"), Decimal("0"), Decimal("0.5"), Decimal("1")
    )
    right = Zone(
        uuid.uuid4(), uuid.uuid4(), Decimal("0.5"), Decimal("0"), Decimal("1"), Decimal("1")
    )
    found = [
        box(0.25, 0.5),
        box(0.49, 0.5),
        box(0.50, 0.5),
        box(0.75, 0.5, score=0.4),
        box(0.9, 0.2),
    ]
    counts = {c.zone_id: c for c in count_zones(found, W, H, [left, right], 0.5)}
    assert (
        counts[left.id].count == 2 and counts[right.id].count == 2
    )  # 0.50 belongs to the right zone only
    assert counts[left.id].boxes[0][4] == 0.9 and counts[left.id].mean_score == 0.9
    assert counts[right.id].boxes and all(
        b[0] <= 1 for b in counts[right.id].boxes
    )  # normalised evidence


# ------------------------------------------------------------------------------------------------ zones and upload
def test_zones_hold_one_product_and_are_validated(ag: AG, settings: Settings) -> None:
    product = stocked(ag.admin, ag.world, "Zone Product", "5", None)
    _zone(ag, product, "Shelf 1", (0, 0, 0.5, 1))
    base = f"/branches/{ag.world.branch_a1}/shelf-zones"
    body = {"product_id": str(product), "name": "Shelf 1", "x0": 0, "y0": 0, "x1": 0.5, "y1": 1}
    assert ag.api.post(ag.world.manager_a1, base, body).status_code == 409  # same name, same branch
    assert ag.api.post(
        ag.world.manager_a1, base, {**body, "name": "B", "x0": 0.6, "x1": 0.5}
    ).status_code in (409, 422)
    assert (
        ag.api.post(
            ag.world.manager_a1, base, {**body, "name": "C", "product_id": str(uuid.uuid4())}
        ).status_code
        == 404
    )
    assert ag.api.post(ag.world.customer_a, base, {**body, "name": "D"}).status_code == 403
    assert ag.api.get(ag.world.manager_a1, base).status_code == 200
    # another branch's manager can neither list nor create here
    assert ag.api.get(ag.manager_a2, base).status_code == 403


def test_upload_accepts_a_photo_strips_metadata_and_stores_it_privately(
    ag: AG, settings: Settings
) -> None:
    response = _upload(ag, ag.world.manager_a1, sharp_jpeg(exif=True))
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    row = ag.admin.execute(
        text("SELECT storage_key, retain_until FROM salonos.shelf_photos WHERE id = :p"),
        {"p": body["id"]},
    ).one()
    stored = Path(settings.vision_storage_dir) / row[0]
    assert (
        re.fullmatch(r"[0-9a-f]{32}\.jpg", row[0]) and stored.is_file()
    )  # a generated name, nothing from the user
    with Image.open(stored) as img:
        exif = img.getexif()
        assert 0x8825 not in exif and 0x010F not in exif  # no GPS block, no camera make
    assert (
        timedelta(days=29) < row[1] - datetime.now(UTC) <= timedelta(days=30)
    )  # the retention setting


def test_upload_refuses_non_images_huge_files_and_people_without_the_right(
    ag: AG, settings: Settings
) -> None:
    assert _upload(ag, ag.world.manager_a1, b"not an image at all").status_code == 422
    assert _upload(ag, ag.world.manager_a1, b"").status_code == 422
    tiny = Settings(
        _env_file=None,
        environment="test",
        vision_storage_dir=settings.vision_storage_dir,
        vision_max_upload_bytes=100_000,
    )  # type: ignore[call-arg]
    ag.api.client.app.dependency_overrides[get_settings] = lambda: tiny  # type: ignore[attr-defined]
    assert _upload(ag, ag.world.manager_a1, sharp_jpeg(size=(4000, 4000))).status_code == 422
    ag.api.client.app.dependency_overrides[get_settings] = lambda: settings  # type: ignore[attr-defined]
    assert _upload(ag, ag.world.customer_a, sharp_jpeg()).status_code == 403
    assert _upload(ag, ag.manager_a2, sharp_jpeg()).status_code == 403  # another branch


# ------------------------------------------------------------------------------------------------ the worker
def test_a_photo_is_counted_per_zone_and_the_evidence_is_stored(ag: AG, settings: Settings) -> None:
    left = stocked(ag.admin, ag.world, "Left Product", "9", None)
    right = stocked(ag.admin, ag.world, "Right Product", "9", None)
    z_left = _zone(ag, left, "Left", (0, 0, 0.5, 1))
    _zone(ag, right, "Right", (0.5, 0, 1, 1))
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    detector = ScriptedDetector(
        [box(0.2, 0.3), box(0.3, 0.6), box(0.4, 0.8), box(0.7, 0.5), box(0.8, 0.5, 0.3)]
    )
    assert pipeline.process_photos(ag.database, settings, detector) >= 1
    status, reason, error, quality = _photo_row(ag, photo)
    assert (status, reason, error) == ("done", None, None) and quality["ok"] is True
    obs = {r[0]: r for r in _observations(ag, photo)}
    assert (
        obs[z_left][1] == 3
        and obs[z_left][3] == "scripted-detector:test/1"
        and len(obs[z_left][4]) == 3
    )
    assert sorted(r[1] for r in obs.values()) == [1, 3]  # the 0.3-score unit is not counted
    detail = ag.api.get(
        ag.world.manager_a1, f"/branches/{ag.world.branch_a1}/shelf-photos/{photo}"
    ).json()
    assert {o["zone_name"] for o in detail["observations"]} == {"Left", "Right"}
    assert "evidence" in detail["note"] and "Nothing changes stock" in detail["note"]
    levels = ag.admin.execute(
        text("SELECT sum(quantity) FROM salonos.stock_levels WHERE product_id IN (:a, :b)"),
        {"a": left, "b": right},
    ).scalar_one()
    assert levels == 18  # counting never touches stock


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (lambda: _jpeg(Image.new("RGB", (W, H), (128, 128, 128))), "too_blurry"),
        (lambda: sharp_jpeg(size=(200, 200)), "bad_framing"),
    ],
)
def test_a_bad_photo_is_rejected_with_the_reason_and_never_counted(
    ag: AG, settings: Settings, data: Any, reason: str
) -> None:
    product = stocked(ag.admin, ag.world, f"Reject {reason}", "5", None)
    _zone(ag, product, f"Z {reason}", (0, 0, 1, 1))
    photo = _upload(ag, ag.world.manager_a1, data()).json()["id"]
    detector = ScriptedDetector([box(0.5, 0.5)])
    pipeline.process_photos(ag.database, settings, detector)
    status, why, _e, quality = _photo_row(ag, photo)
    assert status == "rejected" and why == reason and reason in quality["reasons"]
    assert _observations(ag, photo) == [] and detector.calls == 0  # the model was never even asked


def _jpeg(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="JPEG")
    return buf.getvalue()


def test_a_too_dark_photo_is_rejected(ag: AG, settings: Settings) -> None:
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg(brightness=12)).json()["id"]
    pipeline.process_photos(ag.database, settings, ScriptedDetector([]))
    status, _why, _e, quality = _photo_row(ag, photo)
    assert status == "rejected" and "too_dark" in quality["reasons"]


def test_detector_failure_is_recorded_and_nothing_is_invented(ag: AG, settings: Settings) -> None:
    product = stocked(ag.admin, ag.world, "Fail Product", "5", None)
    _zone(ag, product, "Fail Zone", (0, 0, 1, 1))
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    pipeline.process_photos(
        ag.database, settings, ScriptedDetector(DetectorError("detector_exited"))
    )
    status, _r, error, _q = _photo_row(ag, photo)
    assert (status, error) == ("failed", "detector_exited") and _observations(ag, photo) == []


def test_without_a_detector_photos_wait_in_the_queue(ag: AG, settings: Settings) -> None:
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    assert pipeline.process_photos(ag.database, settings, None) == 0
    assert _photo_row(ag, photo)[0] == "queued"


def test_the_worker_cycle_counts_photos(ag: AG, settings: Settings) -> None:
    product = stocked(ag.admin, ag.world, "Cycle Product", "5", None)
    _zone(ag, product, "Cycle Zone", (0, 0, 1, 1))
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    report = run_cycle(
        ag.database, settings, FakeProvider(), detector=ScriptedDetector([box(0.5, 0.5)])
    )
    assert report.photos_processed >= 1 and not [e for e in report.errors if e.startswith("vision")]
    assert _photo_row(ag, photo)[0] == "done"


# ------------------------------------------------------------------------------------------------ S1, end to end
def test_real_flow_photo_to_approved_adjustment_and_the_measured_correction_rate(
    ag: AG, settings: Settings
) -> None:
    product = stocked(ag.admin, ag.world, "Flow Colour Tube", "10", None)
    _zone(ag, product, "Flow Shelf", (0, 0, 1, 1))
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    detector = ScriptedDetector([box(0.1 * (i + 1), 0.5) for i in range(4)])  # the detector sees 4
    pipeline.process_photos(ag.database, settings, detector)
    _pipeline(ag)  # S1: shelf count (4) below the ledger (10)
    obs = _observations(ag, photo)[0]
    assert obs[1] == 4
    observation_id = ag.admin.execute(
        text("SELECT id FROM salonos.shelf_observations WHERE photo_id = :p"), {"p": photo}
    ).scalar_one()
    case = _case_for(ag, "S1", "observation_id", str(observation_id))
    assert case is not None and case["findings"]["counted_units"] == 4
    assert case["findings"]["model_version"] == "scripted-detector:test/1"
    detail = _run_case(ag, ag.world.manager_a1, case["id"])
    pid = next(p["id"] for p in detail["proposals"] if p["action_key"] == "inventory.shelf_recount")
    assert ag.api.post(ag.world.owner_a, f"/agent-proposals/{pid}/approve", {}).status_code == 200
    assert _level(ag, product) == 10  # nothing moved yet
    # the person looked: 5 units on the shelf (the detector said 4) and 8 in total stock
    done = ag.api.post(
        ag.world.owner_a,
        f"/agent-proposals/{pid}/execute",
        {"parameters": {"decision": "adjust", "verified_quantity": "8", "shelf_count_seen": 5}},
    )
    assert done.status_code == 201, done.text
    assert _level(ag, product) == 8
    verdict = ag.admin.execute(
        text("SELECT verified_units, verified_by FROM salonos.shelf_observations WHERE id = :o"),
        {"o": observation_id},
    ).one()
    assert verdict[0] == 5 and verdict[1] is not None
    summary = ag.api.get(
        ag.world.manager_a1, f"/branches/{ag.world.branch_a1}/shelf-vision/accuracy"
    ).json()
    assert (
        summary["verified"] >= 1
        and summary["corrected"] >= 1
        and summary["target_within_one"] == 0.9
    )
    assert 0 < summary["correction_rate"] <= 1 and summary["within_one_rate"] is not None


def test_a_verdict_can_be_recorded_once_and_only_by_someone_with_the_right(
    ag: AG, settings: Settings
) -> None:
    product = stocked(ag.admin, ag.world, "Verdict Product", "10", None)
    ag.admin.execute(
        text(
            "INSERT INTO salonos.shelf_observations (organization_id, branch_id, product_id, counted_units, source) "
            "VALUES (:o, :b, :p, 3, 'vision')"
        ),
        {"o": ag.world.org_a, "b": ag.world.branch_a1, "p": product},
    )
    ag.admin.commit()
    oid = ag.admin.execute(
        text("SELECT id FROM salonos.shelf_observations WHERE product_id = :p"), {"p": product}
    ).scalar_one()
    call = "SELECT salonos_private.record_shelf_verdict(:o, :n)"
    with ag.database.transaction(ag.manager_a2.auth_user_id) as s:  # another branch
        assert s.execute(text(call), {"o": oid, "n": 3}).scalar_one() == "not_found"
    with ag.database.transaction(ag.world.manager_a1.auth_user_id) as s:
        assert s.execute(text(call), {"o": oid, "n": 3}).scalar_one() == "recorded"
    with ag.database.transaction(ag.world.manager_a1.auth_user_id) as s:
        assert s.execute(text(call), {"o": oid, "n": 9}).scalar_one() == "already_recorded"


# ------------------------------------------------------------------------------------------------ privacy and retention
def test_images_are_private_and_deleted_after_the_retention_period(
    ag: AG, settings: Settings
) -> None:
    photo = _upload(ag, ag.world.manager_a1, sharp_jpeg()).json()["id"]
    image_url = _url(ag, f"shelf-photos/{photo}/image")
    ok = ag.api.client.get(image_url, headers=auth(ag.keys, ag.world.manager_a1))
    assert ok.status_code == 200 and ok.headers["cache-control"] == "private, no-store"
    assert ag.api.client.get(image_url).status_code in (401, 403)  # anonymous
    assert ag.api.client.get(image_url, headers=auth(ag.keys, ag.manager_a2)).status_code == 403
    assert (
        ag.api.client.get(image_url, headers=auth(ag.keys, ag.world.customer_a)).status_code == 403
    )
    key = ag.admin.execute(
        text("SELECT storage_key FROM salonos.shelf_photos WHERE id = :p"), {"p": photo}
    ).scalar_one()
    path = Path(settings.vision_storage_dir) / key
    assert path.is_file()
    assert (
        pipeline.purge_expired(ag.database, settings, datetime.now(UTC) + timedelta(days=31)) >= 1
    )
    assert not path.exists()
    assert (
        ag.api.client.get(image_url, headers=auth(ag.keys, ag.world.manager_a1)).status_code == 404
    )
    ag.admin.rollback()
    assert ag.admin.execute(
        text("SELECT deleted_at FROM salonos.shelf_photos WHERE id = :p"), {"p": photo}
    ).scalar_one()


def test_no_face_emotion_or_agpl_detector_is_present() -> None:
    """Master section 6: shelf products only; no face, emotion or demographic model; no AGPL detector dependency."""
    root = Path(__file__).resolve().parents[1]
    banned = re.compile(
        r"ultralytics|yolov?\d|deepface|face[-_]recognition|facenet|mediapipe|dlib|insightface\b",
        re.I,
    )
    lock = (root / "requirements" / "runtime.lock").read_text(encoding="utf-8")
    assert not banned.search(lock)
    for source in (root / "app" / "services" / "vision").glob("*.py"):
        text_ = source.read_text(encoding="utf-8")
        assert not banned.search(text_.replace("no face, emotion or demographic model", "")), (
            source.name
        )
    labels = json.dumps(["product_unit"])
    assert "person" not in labels


# ------------------------------------------------------------------------------------------------ migration
def test_0033_round_trip(scratch_url: str) -> None:
    from alembic import command
    from sqlalchemy import create_engine

    from tests.test_phase4_migration import _config

    config = _config(scratch_url)
    command.upgrade(config, "0032_scenarios")
    engine = create_engine(scratch_url)
    with engine.begin() as c:
        org = c.execute(
            text(
                "INSERT INTO salonos.organizations (name, slug) VALUES ('S', 'syn-0033') RETURNING id"
            )
        ).scalar_one()
        branch = c.execute(
            text(
                "INSERT INTO salonos.branches (organization_id, name, branch_code) VALUES (:o, 'B', 'B1') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        product = c.execute(
            text(
                "INSERT INTO salonos.products (organization_id, name, base_unit, status) VALUES (:o, 'P', 'piece', 'active') RETURNING id"
            ),
            {"o": org},
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO salonos.shelf_observations (organization_id, branch_id, product_id, counted_units, source) "
                "VALUES (:o, :b, :p, 2, 'manual')"
            ),
            {"o": org, "b": branch, "p": product},
        )
    command.upgrade(config, "0033_vision")
    with engine.connect() as c:
        assert c.execute(text("SELECT to_regclass('salonos.shelf_zones') IS NOT NULL")).scalar_one()
        assert c.execute(
            text("SELECT counted_units, verified_units FROM salonos.shelf_observations")
        ).one() == (2, None)
    command.downgrade(config, "0032_scenarios")
    with engine.connect() as c:
        assert c.execute(text("SELECT to_regclass('salonos.shelf_photos') IS NULL")).scalar_one()
        assert c.execute(text("SELECT count(*) FROM salonos.shelf_observations")).scalar_one() == 1
    command.upgrade(config, "head")
    engine.dispose()

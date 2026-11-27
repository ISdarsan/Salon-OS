"""Count detections inside shelf zones. The detector knows one class (`product_unit`): it cannot tell products apart, so
a zone (one branch, one product, a rectangle on the reference view) is what gives a count its meaning."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Detection:
    x0: float
    y0: float
    x1: float
    y1: float
    score: float


@dataclass(frozen=True)
class Zone:
    id: uuid.UUID
    product_id: uuid.UUID
    x0: Decimal
    y0: Decimal
    x1: Decimal
    y1: Decimal


@dataclass(frozen=True)
class ZoneCount:
    zone_id: uuid.UUID
    product_id: uuid.UUID
    count: int
    mean_score: float | None
    boxes: list[
        list[float]
    ]  # normalised x0, y0, x1, y1, score, so the evidence is independent of image size


def count_zones(
    detections: list[Detection], width: int, height: int, zones: list[Zone], threshold: float
) -> list[ZoneCount]:
    """A unit belongs to the zone holding its centre (so a unit is never counted in two zones)."""
    kept = [d for d in detections if d.score >= threshold]
    out: list[ZoneCount] = []
    for zone in zones:
        inside = [
            d
            for d in kept
            if zone.x0 <= Decimal(str((d.x0 + d.x1) / 2 / width)) < zone.x1
            and zone.y0 <= Decimal(str((d.y0 + d.y1) / 2 / height)) < zone.y1
        ]
        out.append(
            ZoneCount(
                zone.id,
                zone.product_id,
                len(inside),
                round(sum(d.score for d in inside) / len(inside), 3) if inside else None,
                [
                    [
                        round(d.x0 / width, 4),
                        round(d.y0 / height, 4),
                        round(d.x1 / width, 4),
                        round(d.y1 / height, 4),
                        round(d.score, 3),
                    ]
                    for d in inside
                ],
            )
        )
    return out

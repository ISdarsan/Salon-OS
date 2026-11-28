"""Honest accuracy report for the shelf detector on the EXISTING local validation set (Stage 11, master section 6).

Runs the real detector through the same `SubprocessDetector` the worker uses, on the 13 validation images of the Phase 11
prototype, and compares with the human boxes. Pure Python (no numpy). Nothing is uploaded; nothing is tuned to the result.

    python scripts/vision_eval.py --python <interpreter with torch> --detector-dir datasets/phase11 \
        --checkpoint datasets/shelf_v1/detector_v1/runs/baseline2/final.pt \
        --coco datasets/shelf_v1/detector_v1/coco_val.json --images datasets/shelf_v1/detector_v1/images \
        [--threshold 0.5] [--cols 2 --rows 3] [--out report.json]

Zones: the validation images carry no product identities, so a "zone" here is a cell of a fixed grid over the image. That
tests counting inside a region, which is what a real shelf zone needs, but it is NOT a test of per-product zones.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.vision.detector import SubprocessDetector  # noqa: E402


def iou(a: list[float], b: list[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match(preds: list[tuple[list[float], float]], gts: list[list[float]], thr: float) -> list[bool]:
    """Greedy by score: each prediction is a true positive if it takes a still-free ground-truth box at IoU >= 0.5."""
    taken = [False] * len(gts)
    out: list[bool] = []
    for box, _score in sorted(preds, key=lambda p: -p[1]):
        best, best_i = 0.0, -1
        for i, g in enumerate(gts):
            if not taken[i] and (v := iou(box, g)) > best:
                best, best_i = v, i
        hit = best >= thr and best_i >= 0
        if hit:
            taken[best_i] = True
        out.append(hit)
    return out


def average_precision(rows: list[tuple[float, bool]], total_gt: int) -> float:
    """All-point interpolated AP at IoU 0.5 over the whole set."""
    rows = sorted(rows, key=lambda r: -r[0])
    tp = fp = 0
    precisions: list[float] = []
    recalls: list[float] = []
    for _s, hit in rows:
        tp += hit
        fp += not hit
        precisions.append(tp / (tp + fp))
        recalls.append(tp / total_gt)
    ap, prev_r = 0.0, 0.0
    for i, r in enumerate(recalls):
        ap += (r - prev_r) * max(precisions[i:])
        prev_r = r
    return ap


def main() -> int:
    ap_ = argparse.ArgumentParser()
    ap_.add_argument("--python", required=True)
    ap_.add_argument("--detector-dir", required=True)
    ap_.add_argument("--checkpoint", required=True)
    ap_.add_argument("--coco", required=True)
    ap_.add_argument("--images", required=True)
    ap_.add_argument("--threshold", type=float, default=0.5)
    ap_.add_argument("--cols", type=int, default=2)
    ap_.add_argument("--rows", type=int, default=3)
    ap_.add_argument("--out")
    args = ap_.parse_args()

    coco = json.loads(Path(args.coco).read_text(encoding="utf-8"))
    gts: dict[int, list[list[float]]] = {}
    for a in coco["annotations"]:
        x, y, w, h = a["bbox"]
        gts.setdefault(a["image_id"], []).append([x, y, x + w, y + h])

    started = time.perf_counter()
    detector = SubprocessDetector(args.python, args.detector_dir, args.checkpoint)
    load_s = time.perf_counter() - started
    per_image = []
    ap_rows: list[tuple[float, bool]] = []
    tp = fp = fn = 0
    times: list[float] = []
    zone_errors: list[int] = []
    zone_errors_whole: list[int] = []
    zone_gt_counts: list[int] = []
    try:
        for img in coco["images"]:
            t0 = time.perf_counter()
            found = detector.detect(Path(args.images) / img["file_name"])
            times.append(time.perf_counter() - t0)
            gt = gts.get(img["id"], [])
            preds = [([d.x0, d.y0, d.x1, d.y1], d.score) for d in found.detections]
            hits_all = match(preds, gt, 0.5)
            ordered = sorted(preds, key=lambda p: -p[1])
            ap_rows += [(s, h) for (_b, s), h in zip(ordered, hits_all, strict=True)]
            kept = [p for p in preds if p[1] >= args.threshold]
            hits = match(kept, gt, 0.5)
            tp += sum(hits)
            fp += len(hits) - sum(hits)
            fn += len(gt) - sum(hits)
            w, h = found.width, found.height
            for cx in range(args.cols):
                for cy in range(args.rows):
                    box = (
                        w * cx / args.cols,
                        h * cy / args.rows,
                        w * (cx + 1) / args.cols,
                        h * (cy + 1) / args.rows,
                    )

                    def inside(
                        b: list[float], box: tuple[float, float, float, float] = box
                    ) -> bool:
                        mx, my = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                        return box[0] <= mx < box[2] and box[1] <= my < box[3]

                    n_gt = sum(inside(g) for g in gt)
                    n_pred = sum(inside(p[0]) for p in kept)
                    zone_errors.append(n_pred - n_gt)
                    zone_gt_counts.append(n_gt)
            zone_errors_whole.append(len(kept) - len(gt))
            per_image.append(
                {
                    "file": img["file_name"],
                    "gt": len(gt),
                    "predicted": len(kept),
                    "error": len(kept) - len(gt),
                }
            )
    finally:
        detector.close()

    total_gt = sum(len(v) for v in gts.values())
    n = len(zone_errors)
    nonempty = [e for e, g in zip(zone_errors, zone_gt_counts, strict=True) if g > 0]
    report = {
        "model_version": detector.version,
        "images": len(coco["images"]),
        "ground_truth_boxes": total_gt,
        "score_threshold": args.threshold,
        "precision": round(tp / (tp + fp), 4),
        "recall": round(tp / (tp + fn), 4),
        "ap50": round(average_precision(ap_rows, total_gt), 4),
        "grid_zones": {
            "grid": f"{args.cols}x{args.rows}",
            "zones": n,
            "mean_abs_error": round(sum(abs(e) for e in zone_errors) / n, 3),
            "share_within_1": round(sum(abs(e) <= 1 for e in zone_errors) / n, 4),
            "share_within_2": round(sum(abs(e) <= 2 for e in zone_errors) / n, 4),
            "share_exact": round(sum(e == 0 for e in zone_errors) / n, 4),
            "non_empty_zones": len(nonempty),
            "non_empty_share_within_1": round(
                sum(abs(e) <= 1 for e in nonempty) / len(nonempty), 4
            ),
            "mean_gt_per_zone": round(sum(zone_gt_counts) / n, 2),
        },
        "whole_image_zones": {
            "mean_abs_error": round(
                sum(abs(e) for e in zone_errors_whole) / len(zone_errors_whole), 3
            ),
            "share_within_1": round(
                sum(abs(e) <= 1 for e in zone_errors_whole) / len(zone_errors_whole), 4
            ),
            "share_within_10_percent": round(
                sum(abs(r["error"]) <= 0.1 * max(r["gt"], 1) for r in per_image) / len(per_image), 4
            ),
        },
        "latency_s": {
            "model_load_and_ready": round(load_s, 2),
            "first_image": round(times[0], 2),
            "median_warm_per_image": round(statistics.median(times[1:]), 2),
        },
        "human_correction_rate": "not measurable yet: no person has verified a count (0 verdicts)",
        "per_image": per_image,
    }
    text = json.dumps(report, indent=1)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

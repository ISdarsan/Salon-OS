# Stage 11: Vision, connected to scenario S1

Branch `stage-11-vision` (from `stage-10-agents`). Local only, not pushed. Hosted database untouched (D-017). Synthetic test data; accuracy measured on the existing local Phase 11 validation photos only. Migration 0033. No new Python dependency (Pillow was already locked); torch stays out of the API.

## What was built (D-072 to D-075)
Flow: upload photo -> queued -> **worker**: quality gate (sharpness, light, size/framing) -> detector process -> count per **shelf zone** -> `shelf_observations` (evidence) -> scenario S1 (Stage 10) -> a person approves -> the person gives the **shelf count they saw** and the verified stock -> the normal adjustment service. Stock is never adjusted automatically.
* Zones: a rectangle (fractions of the image) on a fixed reference view, one branch, one product. A unit is counted in the zone holding its centre, once.
* Photos: only JPEG/PNG, verified by decoding, rotated by the camera tag, re-encoded **without metadata** (GPS and device data are dropped), stored privately under a generated name, never cached, shown only to people with `inventory.read` at that branch. Retention setting `VISION_RETENTION_DAYS` (default 30, the owner decides): the worker deletes the file; counts, boxes and verdicts stay.
* Detector: `SubprocessDetector` runs the Phase 11 torchvision Faster R-CNN in its own process (settings `VISION_PYTHON`, `VISION_DETECTOR_DIR`, `VISION_CHECKPOINT`). All empty = vision off: photos wait, nothing is invented. Model version, image, boxes and the human verdict are stored.
* Verdict: executor parameter `shelf_count_seen` records what a person saw (once, by a definer function); `GET .../shelf-vision/accuracy` reports confirmed, corrected, correction rate and share within +/-1 from those verdicts.
* Worker: `python -m app.cli worker` now also processes photos and purges expired ones.
* API (8 routes, authz registry updated): zones (list, create, retire), photo upload (raw body), list, detail with counts, image, accuracy.

## Real accuracy (existing local data, nothing tuned): `backend/scripts/vision_eval.py`
Model `baseline2/final.pt` through the same code path the worker uses, 13 validation images, 504 human boxes, score threshold 0.5:

| Metric | Result |
|---|---|
| Precision / recall | **0.792 / 0.875** (the Phase 11 report says .792/.875) |
| AP50 | **0.858** (report: 0.857) |
| Whole-image count within +/-10% | 6 of 13 (46%); mean absolute error 5.0 units per image |
| **Share of zones within +/-1** (78 grid cells, 2x3 per image) | **73.1%** (non-empty cells only: 60.4%); exact 51.3%; within +/-2: 83.3% |
| Human correction rate | **not measurable yet**: no person has verified a count (0 verdicts) |

**The default pilot target (90% of zones within +/-1) is NOT met (73.1%).** Limits: the validation photos carry no product identities, so the zones are grid cells, not per-product zones; 13 images, about 7 independent scenes, one place and one day; 3 validation frames are near-duplicates of training frames (optimistic); the detector over-counts back-row and partly hidden units and is not reliable for stock decisions (the Phase 11 decision B stands). Needed to improve: more photos on other days, light and branches, an untouched independent test set, then retraining.
Speed on the RTX 3050 (4 GB): model ready in 6.6 s, first image 1.2 s, median 0.4 s per photo.

## Scenario latency with the real local model (`gemma3:4b`), D-071
Seconds from "case started" to "case ready" (all agent steps, real model calls). Cold = model unloaded first, warm = already loaded.

| Scenario | Cold, vision idle | Warm, vision idle | Cold, vision running | Warm, vision running |
|---|---|---|---|---|
| S1 | 16.3 | 6.5 | 51.4 | 7.9 |
| S2 | 0.18 | 0.17 | 0.21 | 0.14 |
| S3 | 15.2 | 10.2 | 73.1 | 11.6 |
| S4 | 0.16 | 0.16 | 0.27 | 0.16 |
| S5 | 0.15 | 0.15 | 0.15 | 0.16 |

Reading: a cold start while the detector competes for the 4 GB GPU is the worst case (51 to 73 s); warm runs take 6 to 12 s. S2, S4 and S5 finish in about 0.2 s because their agents appear to have made no model call in these runs (not verified why; likely nothing for the model to judge). One transient provider error was retried automatically in the first cold run. Run `python -m app.cli warmup` before a demo.

## Licences (to check before commercial use; not legal advice)
* Code: torchvision BSD-3-Clause; Pillow HPND; no Ultralytics/YOLO (AGPL) and no face or emotion library (tested by `test_no_face_emotion_or_agpl_detector_is_present`).
* Weights: COCO-pretrained torchvision weights fine-tuned locally; the pretrained-weights terms (P11-03) and the **photo data** (own store photos, product packaging and brand marks, printed advertising portraits on fixtures) still need an owner check. **Not verified.**
* People: the model has one class (`product_unit`); there is no face detection, identification, emotion or demographic inference. Staff should not be photographed; the dataset has no recognisable faces.

## Tests
`tests/test_vision.py` (16): counting rule; zone validation and permissions; upload (stripped GPS and camera tags, generated name, retention date, non-image, empty and oversize refused, no-right and other-branch refused); per-zone counts and stored evidence while stock stays untouched; blurry, tiny and dark photos rejected without calling the model; detector failure recorded; no detector means queued; worker cycle; **real flow photo -> S1 -> approval -> adjustment -> measured correction rate**; verdict once and only with the right; private image and retention deletion; migration 0033 round trip with existing observations. Pins updated (111 tables, authz registry and matrix).

## Not verified / limits
Frontend (no screens to draw zones or review counts), real camera uploads, other branches, the owner's retention choice, the data and weights licences, and any accuracy beyond the 13 validation images. Zones assume the same camera view each time; the quality gate checks size and aspect only, not that the view matches the reference.

## Decisions needed
Retention days; who photographs (not staff faces); licence check of weights and data; permission to collect more photos across days, light and branches for an independent test set.

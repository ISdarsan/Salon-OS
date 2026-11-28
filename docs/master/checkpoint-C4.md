# Checkpoint C4 (Stages 10 and 11)

Local only. Hosted database untouched. Nothing pushed, merged or deployed. Reviewed by a separate review agent (read-only); confirmed findings fixed (D-076).

## What works
* **S1 to S5 end to end**: detector -> event -> case with code findings (before any model) -> a person starts it (202) -> background worker runs only the relevant agents as that person -> proposal -> human approval -> executor acts once. Rejection, expiry, replay and model-down are tested.
* **Vision**: private photo -> quality gate -> background count per zone -> evidence -> S1 -> person confirms or corrects (`shelf_count_seen`) -> normal stock adjustment. Never automatic.
* Demo: `python -m app.cli warmup`; scripts in `docs/demo/SCENARIOS_S1_S5.md`.

## Real results
* Full backend suite on the Stage 11 code: 1952 passed; the one failure (undocumented new settings) was fixed and re-checked. Full suite after the review fixes: **1958 passed, 0 failed** (23 min).
* Detector on the existing 13 validation photos: precision 0.792, recall 0.875, AP50 0.858. **Zones within +/-1: 73.1%, target 90% NOT met.** Human correction rate: not measurable yet (no human verdicts).
* Scenario latency (local `gemma3:4b`): warm 6 to 12 s for the model-using scenarios S1 and S3, 0.2 s for S2, S4, S5; cold with the detector running 51 to 73 s. Details in `stage-11.md`.

## Review outcome (fixed)
Stuck work after a disabled requester or a crashed worker (cases, photos, and purge of a stuck photo's image); detector hang or crash (timeout, kill, fresh process); detector limits starving new facts; overlapping zones and two zones for one product; verdict race and a swallowed verdict result; accuracy now shows how many counts are unverified; customer first name out of S5 findings; no "stylist changed" message when nothing changed or the booking is cancelled; upload pixel cap lowered to 25 MP.
Not fixed: no per-user upload quota and the body is read before the size check (use a proxy limit); definer message functions check a branch right, not an approved proposal (only the executor calls them); one failing event can delay others by up to three cycles; the fixed reference view is not checked against each photo.

## Not verified
Real camera photos, the frontend, other branches, data and weights licences, a real message provider, accuracy beyond 13 photos, why S2/S4/S5 made no model call in the live runs.

## How to check
`cd backend && REQUIRE_DB_TESTS=1 python -m pytest tests -q` (about 22 min); `python scripts/vision_eval.py ...` (see its docstring); live latency: `RUN_LIVE_LLM=1 [LIVE_WITH_VISION=1] python -m pytest tests/live/test_live_scenarios.py -q -s`.

## Decisions needed
Retention days for photos; message template wording and who approves S2/S3; permission to collect more photos for an independent test set; licence check of weights and data; D-055 and D-067 items from C3.

## Reminder
Credential rotation (D-017) is still postponed and is a hard blocker before real data, push, deploy, staging or other users.

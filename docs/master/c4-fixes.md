# C4 fixes: report

Branch `c4-fixes` (local, from `stage-11-vision`). Nothing pushed, merged or deployed; hosted database untouched; no `.env` read. Decisions D-077 to D-084.

## What was done, per item

| # | Item | Result |
|---|------|--------|
| 1 | Why S2, S4, S5 made no model call; use the model where it adds value | Cause: an agent called the model only for what its own window analysis found; a case run takes findings from the case, so that analysis was empty and the model step was skipped. Now `with_case` always adds model ranking, explanation and drafts for the case; code still decides facts. Live proof below. |
| 2 | Orchestrator handles routing, conflicts, escalation, trace in all five scenarios | Each scenario is one Orchestrator step; result and case detail carry `oversight` (routing table, conflicts, escalations to Manager or Admin, numbered trace). |
| 3 | Manager approves and executes S2 and S3, including own case, audited | Done, enforced in the database (migration 0034). Everything else keeps the separation rule. |
| 4 | D-055 completed; D-067 (a), (b) | Manager loses payroll and advance rights; two-step leave with booking-clash alert; HR drafts salaries, the Admin approves (migration 0035). |
| 5 | Reorder limit set by the Admin; unset means Admin only | Done (migration 0036). **Left unset: no number invented.** |
| 6 | Approved proposal required to queue messages; upload size before reading; per-user quota; one failing event does not delay others | Migration 0037 (functions plus an outbox trigger); streaming size limiter (413) and 24-hour quota (429); event isolation was already in the code and is now tested. |
| 7 | Frontend lint, types, tests, build | All pass (numbers below). Fixed: leave statuses and clash alert, salary drafts, reorder limit field (saving the form would have cleared it), Manager self-decision in the approvals card. |
| 8 | Retention 30 days; templates marked as drafts | Retention default and `.env.example` are 30 (tested). Eight template keys registered as drafts; a real provider is never handed an unapproved one. |
| 9 | PROGRESS.md corrected | Rewritten. |
| demo | Shelf zones and photo upload, counts with verification, cases with progress and traces, approvals, KPI dashboard | Built, with `GET /agent-kpis` reading real rows only. |

## Live runs of the model (local gemma3:4b, synthetic data)

Recorded in `docs/master/live-c4-fixes.json` (10 runs, cold and warm). Every scenario made model calls (2 per case) and finished `ready` with a trace of 6 or 7 events.

| Scenario | Cold s | Warm s | Items | Text from the model |
|----------|-------:|-------:|------:|---------------------|
| S1 | 25.3 | 17.4 | 2 | 2 of 2 |
| S2 | 20.3 | 14.9 | 2 | 2 of 2 |
| S3 | 31.3 | 26.3 | 2 | 2 of 2 |
| S4 | 21.6 | 18.4 | 2 | 1 of 2 cold, 0 of 2 warm |
| S5 | 41.3 | 24.3 | 8 | 8 of 8 |

Honest reading: the model is now used in every scenario, but the recorded run produced **no drafts** (drafts 0 everywhere), and S4 notes often fall back to code text. The 4B model is the limit, not the plumbing. Times are far above the earlier 0.2 s because the model now really runs.

## Things the owner should know

* **Manager loses the branch margin report** (it reads payroll cost, which the Manager no longer holds). Decide whether a cost-free margin view is wanted (D-079).
* **Reorder limit is unset**: until the Admin sets an amount, only the Admin can approve a reorder (D-080).
* **Quota numbers (200 photos, 1 GB per person per day) are technical defaults**, not business values (D-082). Concurrent uploads can overshoot slightly.
* **No template is approved**: a real provider would send nothing until each wording is approved and registered (D-083).
* The vision target (90% of zones within one unit) is still **missed: 73.1%** on 13 photos (D-075). Detector precision and recall are measured offline and not on the KPI screen.
* Time on the KPI page starts when a case opens, not at the raw event: the application role cannot read raw events.
* The real-stack browser suite was not extended: the live stack has no scenario data. The new browser test uses a stubbed API; each scenario is proven end to end by the backend tests.
* Credential rotation (D-017) is still a hard blocker before real data, push, deploy, staging or other users. C5 was not started.

## Test results

Backend 1978 passed, 18 skipped (live-model tests are opt-in); frontend 350 passed; one stubbed-API browser test passed. Details in `PROGRESS.md`.

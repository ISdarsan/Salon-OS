# Why case drafts were empty: diagnosis (Phase A1)

Tool: `backend/scripts/draft_diagnosis.py` (synthetic cases, local Ollama only, no database). It sends exactly what production sends (system text, JSON schema, token cap), keeps the raw answer, then applies the production validation. Raw data: `draft-diagnosis-fixed.json`.

## Causes found
| Suspect | Finding |
|---|---|
| Token limit | Not the cause. Completions were 58-166 tokens against caps of 240 (one item) and 390 (two). |
| Timeout | Not the cause. No call timed out (3.6-20 s). |
| Output schema / parse | Not the cause. Every answer parsed. |
| Validation | Not the cause. In 12 probe answers no draft was rejected (no unsupported number, no forbidden phrase). `llm_step.reason` also never rejects an empty draft; it only drops text that fails the checks. |
| Stale evidence | **Partly the cause of "zero drafts everywhere".** `live-c4-fixes.json` was recorded at 12:10, before the commit (12:19) that added "put the wording in the draft field (never in note)". With that instruction S3 drafts are produced by both models. |
| Prompt and schema order (code problem) | `draft` was the last field and the S2/S5 task text did not say where the wording goes. gemma3:4b spent its words in `note`. Fixed: `DraftJudgement` now asks for `draft` right after `ref`, and the S2/S5 task text names the field. |
| Measurement error (found while testing) | The first llama3.1:8b numbers were invalid: the gateway's RAM guard silently downgraded the quality tier to gemma3:4b (the result said `gemma3:4b`). The probe now records `tier_used` and sets the RAM guard to 0 for the measurement only. |

## Comparison on the same cases (2 runs each, after the fix)
| Case (drafts that should exist) | gemma3:4b | llama3.1:8b |
|---|---|---|
| S2 customer notice (1) | 0 of 2 runs | 2 of 2 |
| S3 complaint follow-up (1) | 2 of 2 | 1 of 2 (one empty) |
| S5 win-back (1 consenting customer) | 0 of 2 | 2 of 2 (and correctly empty for the non-consenting one) |
| Draft rate | 2 of 6 | 5 of 6 |
| Rejected drafts | 0 | 0 |
| Latency per call | 3.6-9.1 s | 8.9-19.7 s |

## Reading
* Code problem (fixed): prompt wording and field order; stale recording.
* Model limit: gemma3:4b still leaves the S2 and S5 draft empty even when told which field to use (4 of 4 runs). llama3.1:8b writes them (5 of 6) at about 2-3x the latency. Neither model produced a draft that failed validation.
* Both models were probed only on synthetic wording; this says nothing about quality on real customers.
* Config, not code: set `LLM_AGENT_ROUTES={"customer_experience":{"tier":"quality"}}` to use llama3.1:8b for the drafting agent. It needs the free RAM the guard asks for (default 3 GB); otherwise it falls back to gemma3:4b and says so. Not changed by default.

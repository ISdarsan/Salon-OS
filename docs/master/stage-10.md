# Stage 10: Agents and scenarios S1 to S5

Branch `stage-10-agents`. Local only, not pushed. Hosted database untouched (D-017). Synthetic data only. Migration 0032. No LangGraph (D-066).

## What was built
* **Events and cases (D-068).** Detectors write one deduplicated `business_events` row per fact. A dispatcher creates a `scenario_case` whose findings are computed by code and stored before any model runs, plus a step per relevant agent from a fixed routing table. Broken events are retried 3 times then parked.
* **Background runs as the requester (D-069).** A person with `agent.run` starts a case (202). The worker runs the steps as that person (live rights, kill switch and disabled agents apply). Per-agent progress and Orchestrator child runs are returned by `GET /scenario-cases/{id}`.
* **Proposals and executors (D-070).** S1 `inventory.shelf_recount`, S2 `scheduling.reassign_booking`, S3 `cx.complaint_followup`, S4 `inventory.reorder_review` (existing), S5 `cx.winback_offer`. Code builds them from the findings; a person approves; the executor acts once through the normal services. Customer free text never enters a case.
* **Worker wiring.** `python -m app.cli worker` now also detects, dispatches and runs queued cases.
* **Demo warm-up (D-071).** `python -m app.cli warmup`. Demo scripts: `docs/demo/SCENARIOS_S1_S5.md`.
* **Latency harness (D-071).** `tests/live/test_live_scenarios.py` (opt-in): cold and warm per scenario, optionally with the vision detector running.

## Done-when checks (S1 to S5 with traces, approvals, rejection, expiry, replay, model-down)
`tests/test_scenarios.py` (21 tests): each scenario end to end; findings exist before any run; only relevant agents run; dedupe; rejection and expiry refuse execution and change nothing; replay adds no second proposal and a second execute is refused; model down keeps code findings and proposals (explanation falls back to code text); disabled agent fails only its step; revoked rights stop the run; no-`agent.run`, other-branch and other-organisation access refused; direct writes denied; migration 0032 round trip; trace shows the `scenario.case` read.

## Results
Full backend suite: **1937 passed, 0 failed** (20 min). ruff, ruff format, mypy clean. Pins updated (109 tables, authz registry and matrix, agent tool and action sets).

## Not verified / limits
* Real-model latency (warm, cold, with vision) is measured in the Stage 11 report once the detector exists.
* Scenario tests use the simulated model; real-model behaviour is only covered by the opt-in live test.
* The Admin approves and executes S2 and S3 (the starting Manager cannot approve their own proposal). Frontend untouched.
* S2 detects leave and today's absence only; S4 uses fixed-quantity mappings only.

## Decisions needed
Template wording for follow-up and win-back messages; who may approve S2/S3.

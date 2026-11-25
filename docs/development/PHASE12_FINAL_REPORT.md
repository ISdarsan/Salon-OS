# Phase 12 final report — AI Agents & Orchestration

> **Update 2026-11-25 (language-model milestone).** The first version of this report described deterministic Python
> analysers as "agents". They contained no language model and were not an AI product. The agents now make real model
> calls; read `docs/architecture/PHASE12_LLM_DESIGN.md` first. Where this report and that document differ, that document
> is current. Test counts at the foot of this section are the latest.

Date 2026-11-25. Status: **complete locally**. Not committed, not pushed, not deployed; no hosted migration.
Details: `docs/architecture/PHASE12_DESIGN.md` (sections 10-18), `PHASE12_EXECUTION_LOG.md`, `DATABASE_SCHEMA.md`.

## Delivered
- **Foundation** (migration 0016): code registry, read-only tool allowlists, runs executed as the requesting human under RLS, append-only tool-call trail, proposals, audit.
- **Risk policy / enablement / kill switch** (0017): tiers fixed in code (advisory vs consequential, fail closed); per-organization enablement (no row = disabled, owner-only `agent.configure`, audited, checked at create and execute); global `AGENTS_KILL_SWITCH`.
- **Agents**: Inventory, Scheduling, Quality, Customer Experience (evidence, confidence, uncertainty, limitations, freshness on every finding).
- **Orchestrator**: fixed goal routing, child runs one level deep, skipped/failed agents reported as limitations, conflicts reported not resolved, proposes nothing itself.
- **Frontend**: overview, owner enable/disable, validated run form (Idempotency-Key), run results, proposals approve/reject; backend remains authoritative.
- **Evaluation framework** with coverage catalogue and result invariants.

## Safety verification
Agents are read-only; every consequential effect is only a proposal; approval records a decision and executes nothing; consequential decisions need a different human with `agent.approve` plus the action permission at the branch; proposals are decidable only for completed runs; agents cannot change their risk tier (database-enforced); customer messages are drafts marked `not_sent`.

## Results
Backend 1603 passed at the full run plus 2 tests added or fixed afterwards and re-run (5 live tests skipped unless `RUN_LIVE_LLM=1`); ruff and strict mypy clean; frontend 335 tests passed, typecheck clean, lint 0 errors, build OK; baseline1 sha256 verified. See the log for commands.

## Language-model milestone
All five agents make real model calls through a gateway (Ollama `gemma3:4b` default, `llama3.1:8b` opt-in quality tier, Gemini and LM Studio adapters mock-tested only). Code still computes every fact and owns permissions, tools, proposals and approval; the model prioritises, explains, drafts and plans, and every claim is checked against the data. With no model available a run fails honestly. Measured on the target laptop (single runs): warm single agent 7-16 s, two-agent briefing about 31 s, cold start about +10 s; the earlier latency targets are **not met** with a local 4B model. Gemini has not been benchmarked (no key).

## Known limitations
Local runs are slow and sequential; orchestrator children are not parallel; no streaming or progress in the browser; a small model can still rank findings poorly; at most 8 findings per run are judged by the model; No supplier lead-time data (no reorder quantities suggested); no executor for approved proposals; synchronous runs; synthetic-data tests only; English strings only; preset goals use fixed routing (free-text requests are model-planned); a sole owner cannot approve their own consequential proposal; frontend tests must run from the upper-case path `D:\SalonOS\frontend`.

## Reproduce
Backend: `cd backend; $env:REQUIRE_DB_TESTS=1; .venv\Scripts\python -m pytest -q -p no:cacheprovider`, then `ruff check .`, `mypy app tests`. Frontend (from `D:\SalonOS\frontend`): `npx vitest run; npx tsc -b; npx oxlint; npm run build`.

## Future work
Executor for approved proposals behind a separate review; queue/worker for long runs; supplier lead-time data; other-language strings; decision on agent access for further roles; review and commit the work in logical commits.

## Exact next step
Review the diff, then (with your approval) commit in logical groups. Credential rotation, repo privacy and push approval remain pending from earlier phases.

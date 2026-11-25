# Phase 12 execution log (no secrets)

Started 2026-11-25. Branch `ui/premium-redesign`, HEAD 1c4a8cc. Nothing committed, pushed or deployed; no hosted migration.

| Stage | Status |
|---|---|
| 1 Audit and resume | COMPLETE |
| 2 Risk policy + organization enablement + kill switch (migration 0017) | COMPLETE |
| 3 Shared agent contract | COMPLETE |
| 4 Inventory Agent | COMPLETE |
| 5 Scheduling Agent | COMPLETE |
| 6 Quality Agent | COMPLETE |
| 7 Customer Experience Agent | COMPLETE |
| 8 Orchestrator | COMPLETE |
| 9 Frontend | COMPLETE |
| 10 Evaluation and testing | COMPLETE |
| 11 Documentation | COMPLETE |
| 12 Final verification | COMPLETE |
| 13 Language-model milestone (gateway, five LLM-powered agents, UI, live benchmark) | COMPLETE locally |

## Log
- Stage 1: 13+ modified tracked files and Phase 12 foundation files untracked; latest migration was 0016_agent_runtime. Frontend tests need the upper-case drive path `D:\SalonOS\frontend`.
- Stages 2-8 (backend): migration `0017_agent_policy` (+ `agent_organization_settings`, `agent.configure`, immutable proposal risk, advisory self-decision rule); business agents under `backend/app/services/agents/business/`; goldens regenerated (`UPDATE_AUTHZ_MATRIX=1`), diff limited to `agent.configure` and the enablement PUT route. Counts updated: 92 tables, 107 permissions.
- Stage 9: pages `AgentsPage`, `AgentRunPage`, `AgentProposalsPage`, components in `frontend/src/components/agents/`, service `agentsService.ts`, strings `en.agents.ts`; 22 new tests in `frontend/src/pages/agents.test.tsx`.
- Stage 10: evaluation catalogue `services/agents/evaluation.py` and `test_agent_evaluation.py`.
- Migration status: 0016 and 0017 applied only to throw-away local test databases. No hosted migration.
- Decisions: advisory proposals self-decidable (audited `self_decided`); consequential need a different human with `agent.approve` + action permission; proposals decidable only for completed runs; missing risk = consequential; no org row = disabled; kill switch overrides.

## Commands and results (2026-11-25)
| Command | Result |
|---|---|
| `cd backend; REQUIRE_DB_TESTS=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider` | 1522 passed (16 m 19 s) |
| `ruff check .` / `ruff format --check .` | clean / 280 files formatted |
| `mypy app tests` (strict) | no issues, 279 files |
| `cd D:\SalonOS\frontend; npx vitest run` | 20 files, 329 passed |
| `npx tsc -b` | no errors |
| `npx oxlint` | warnings only (react-refresh export warnings), 0 errors |
| `npm run build` | built; only the pre-existing chunk-size warning |
| baseline1 sha256 (`datasets/shelf_v1/detector_v1/runs/baseline1.sha256`, run from `detector_v1`) | all 6 files OK |
| secrets grep over changed code/docs | no matches |
| `git status` | only modified/untracked files; HEAD unchanged at 1c4a8cc; no push |

## Language-model milestone (2026-11-25)
The earlier stages produced deterministic analysers with no model, so they were not AI agents. This milestone adds a
provider-independent gateway (Ollama default, Gemini and LM Studio adapters mock-tested only) and puts a real model call
in every agent, with code validating every claim. Design, limits and measured numbers: `docs/architecture/PHASE12_LLM_DESIGN.md`.
- Migration `0018_llm_usage` (append-only, no prompt/answer columns): 93 tables. Applied only to throw-away local test databases.
- New owner-only routes `GET /agent-llm`, `POST /agent-llm/warmup` (authz goldens regenerated; diff = those two routes, owner only).
- Evaluation gate now also requires every result to say whether a model was used (`reasoning`), and the orchestrator `unsupported` outcome.
- Frontend: reasoning panel (model, time, tokens, refused claims), per-finding analysis, model-call list, next steps, LLM failure messages, optional `question` / orchestrator `request` fields.
- Opt-in live benchmark `backend/tests/live` (`RUN_LIVE_LLM=1`, synthetic data, real Ollama).
- A live run showed gemma3:4b refusing a plain briefing as "unsupported"; planner prompt and schema order were changed (route before `supported`) and re-measured.

| Command | Result |
|---|---|
| `cd backend; REQUIRE_DB_TESTS=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider` | 1603 passed, 1 failed (`.env.example` missing 9 LLM names; fixed), 5 skipped (live) in 15 m 34 s; targeted rerun of the fixed tests passed |
| `ruff check .` / `ruff format --check .` / `mypy app tests` | clean / 302 files formatted / no issues, 301 files |
| `cd D:\SalonOSrontend; npx vitest run` | 20 files, 335 passed |
| `npx tsc -b` / `npx oxlint` / `npm run build` | no errors / warnings only, 0 errors / built (pre-existing chunk-size warning) |
| live benchmark (`RUN_LIVE_LLM=1`, gemma3:4b, cold start first) | 5 passed; wall times in the design document |
| baseline1 sha256, secrets grep, `git status` | all OK; no matches; HEAD still 1c4a8cc, nothing staged, no push |

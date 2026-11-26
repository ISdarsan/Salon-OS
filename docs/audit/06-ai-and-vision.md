# 06 - Agents, language models and computer vision

Labels: **VERIFIED** (read in code) or **INFERRED**. Paths under `backend/app/services/` unless stated.

## Plain answer first
* The agents are **real code with a real language-model call**, not hard-coded replies: deterministic analysers compute every fact; a model (local Ollama by default) ranks, explains and drafts; code validates the answer and falls back to its own text when validation fails. VERIFIED (`agents/business/llm_step.py` module docstring and structure).
* Of the five required agents only **one proposal type actually executes**: a draft purchase order. All other approved proposals only record the decision; nothing sends a message or moves a booking. VERIFIED (`agents/executor.py:119`, one entry).
* There is **no LangGraph, no Groq, no agent-to-agent runtime beyond a one-level Orchestrator**, and **no vision in the product**: the shelf detector is a separate research prototype outside the repository. Nothing in this audit was fabricated to hide that.
* Events do not trigger runs yet: a person (or a scheduled call) starts a run; there is no event outbox. INFERRED from the absence of an event table in the 95 tables (`02-database.md`) and no trigger code in `run_service.py`.

## 1. Agents (VERIFIED, `agents/registry.py`, `agents/business/*`)
| Agent (key) | What its code analyses | Proposable actions (risk tier, approver permission) | What executes after approval |
|---|---|---|---|
| Inventory (`business/inventory.py`) | low and unusual stock from the ledger and thresholds | `inventory.reorder_review` (consequential, `inventory.purchase.create`) | **Draft purchase order** (`executor.py`, idempotent via a partial unique index) |
| Scheduling (`business/scheduling.py`) | schedule gaps, clashes, capacity findings | `scheduling.rebalance_review` (consequential, `appointment.assign`); `scheduling.capacity_note` (advisory) | nothing |
| Quality (`business/quality.py`) | patterns in complaints/reviews with sample sizes | `quality.pattern_review` (advisory) | nothing |
| Customer Experience (`business/customer_experience.py`) | complaint and review follow-up candidates | `cx.service_recovery_contact` (consequential, `complaint.manage`) | nothing (no message is sent) |
| Orchestrator (`business/orchestrator.py`) | starts sub-agents (one level deep, `registry.py` `validate_orchestration`); no tools of its own (`allowed_tools=frozenset()`) | none | nothing |

## 2. How a run works (VERIFIED)
1. **Start**: `run_service` creates a run idempotently (dedupe key includes the run id), enforcing `AGENTS_KILL_SWITCH`, the registry flag and the organization's per-agent switch before and again at execution (`run_service.py:260` comment).
2. **State**: runs move through a transition table enforced in code **and** a database trigger; `agent_tool_calls`, `agent_proposal_executions` and related trails are append-only (migrations 0016, 0019).
3. **Tools**: only read-only tools can be registered (`registry.py` docstring); the model may select from the agent's allowlist, but the backend executes the tool and logs it.
4. **Model call**: through the LLM gateway (`llm/gateway.py`): providers Ollama, LM Studio (OpenAI-compatible), Gemini (off by default); ordered fallbacks; per-call timeout and bounded retries; one local call at a time; a hosted provider never gets a prompt unless `LLM_EXTERNAL_ENABLED` is on and never one holding customer data unless `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL` is on (kept `false`).
5. **Validation**: unknown references, numbers not in the code-computed facts, forbidden phrases and over-stated confidence are rejected and replaced by the baseline text, recorded in `reasoning.issues` (`llm_step.py` docstring). If no model is available the run fails with `llm_unavailable` (DEPLOYMENT_GUIDE) rather than inventing output.
6. **Proposals**: created by code only for candidates whose judgement passed; each has a risk tier (unknown tier fails closed to consequential), an approver permission and an expiry (`AGENT_APPROVAL_TTL_HOURS`). A human decides in the UI (`/agents/proposals`); approval records the decision (`approval_service.py`).
7. **Logging**: runs, tool calls, proposals, decisions, executions and LLM usage (tokens, price settings) are stored; `GET /agent-runs` etc. read them (routes in `04-features.md`).

## 3. Prompts and state
Prompts are built in code in `agents/business/llm_step.py` and the agent modules (not stored in the database). State lives in `agent_runs` and related tables; no state is kept in memory between runs. INFERRED for the exact prompt text (not reproduced here to keep this document short).

## 4. Approvals
Approver permission per action (table above). Separation: a consequential proposal cannot be decided by the person who started the run (`agents/approval_service.py:81-86`); advisory ones can. The decider needs `agent.approve` and the action's own permission (`:88-93`). VERIFIED. Expiry of unapproved proposals exists (`AGENT_APPROVAL_TTL_HOURS`).

## 5. Differences from the master prompt (section 5)
Missing: event outbox triggers, scenarios S1-S6 end to end, an executor for reassignments and customer messages, a Quality agent that reads vision counts, an `Orchestrator` that routes by event. Present and reusable: runtime, registry, gateway, approval service, executor, kill switch, audit trails.

## 6. Computer vision (VERIFIED from files, not run)
* **Where**: `datasets/phase11/` (scripts: `train.py`, `tv_frcnn.py`, `evaluate.py`, `detector_api.py`) and `datasets/shelf_v1/` (154 selected images, COCO labels, reports). Both folders are git-ignored; nothing is in the repository and the backend does not import them. No `torch`/`torchvision` appears in the backend or frontend dependency files (grep).
* **Model**: torchvision Faster R-CNN, one class `product_unit`; it counts product units, it does not identify products. `detector_api.py` is only an interface for plugging a detector in.
* **Data**: 40 annotated images from one location on one day (2026-11-14), split 27 train / 13 validation by source video; 154 curated images exist for further labelling.
* **Accuracy recorded in `PHASE11_FINAL_REPORT.md`** (not re-run in this audit): AP50 0.831 to 0.885 depending on labels and baseline, AP50:95 0.42 to 0.46, count within +/-10% on 6 of 13 validation images, about +10% count bias, clear over-fitting (train AP50 0.974 vs validation 0.857). The report itself says it is not reliable for stock decisions and claims no real accuracy gain.
* **Licence**: the pretrained weights licence is recorded as open (P11-03). The code path is torchvision (BSD-style); no AGPL detector is present (no YOLO/Ultralytics reference in the repository dependencies). The licence of the weights and the data must still be checked before commercial use.
* **Faces**: no face detection or recognition exists anywhere (grep); the detector is trained on shelf products only.
* **Is anything fake or hard-coded?** No part of the vision pipeline is faked in the product, because none is in the product. The prototype's numbers are real measurements on a small set and are reported as such.

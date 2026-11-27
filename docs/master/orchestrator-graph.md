# Orchestrator as a LangGraph state graph (Phase 2, D-088)

Owner-approved in the final prompt; supersedes D-008. The Orchestrator can run as a LangGraph graph (**default**) or as the
classic loop (`ORCHESTRATOR_ENGINE=classic`). Both run the **same step functions** in
`backend/app/services/agents/business/orchestrator.py` over one `OrchestrationState`; LangGraph only sequences them
(`orchestrator_graph.py`). Code still decides every fact; the model only words and plans.

## The graph

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	prepare(prepare)
	route(route)
	inventory(inventory)
	scheduling(scheduling)
	quality(quality)
	customer_experience(customer_experience)
	conflict_check(conflict_check)
	synthesise(synthesise)
	escalation_and_trace(escalation_and_trace)
	assemble(assemble)
	__end__([<p>__end__</p>]):::last
	__start__ --> prepare;
	conflict_check --> synthesise;
	customer_experience --> route;
	escalation_and_trace --> assemble;
	inventory --> route;
	prepare -. &nbsp;end&nbsp; .-> __end__;
	prepare -.-> route;
	quality --> route;
	route -.-> conflict_check;
	route -.-> customer_experience;
	route -.-> inventory;
	route -.-> quality;
	route -.-> scheduling;
	scheduling --> route;
	synthesise --> escalation_and_trace;
	assemble --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Node | What it does (existing code, unchanged) |
|---|---|
| `prepare` | route: a fixed table for a preset goal, or the model's plan cut down to registered agents for a request; an unsupported request ends the graph here |
| `route` | picks the next specialist from the route; when none is left goes to `conflict_check` |
| `inventory`, `scheduling`, `quality`, `customer_experience` | one specialist each, as an ordinary child run: same enablement, kill switch, permissions and branch scope as before |
| `conflict_check` | deterministic cross-agent conflicts and the honest list of what is missing |
| `synthesise` | the local model words the combined briefing; code checks every figure and drops claims that do not hold |
| `escalation_and_trace` | for a case: conflicts against the case facts, escalations and the trace (code only) |
| `assemble` | builds the output, with `engine: "graph"` and `graph_path` (the nodes visited, in order) |

## What is deliberately not used

* **No checkpointer.** The graph is compiled with `checkpointer=None`, so LangGraph creates no tables and stores no state.
  Persistent state is only the existing case, run and proposal tables (test: no table appears or exists with "checkpoint" in its name).
* **No interrupts.** Approval is not a graph node. The graph ends when the proposals are written and waiting; a person approves in the
  existing database flow and the deterministic executor acts once (D-069, D-070). Test: no interrupt nodes; nothing is approved or executed by the graph.
* **No tracing.** `LANGSMITH_*` and `LANGCHAIN_*` tracing is forced off in code before LangGraph is imported and API keys and endpoints are
  removed from the process environment. Tests: a subprocess started with tracing and keys set reports tracing disabled and no keys; a full graph run
  makes no network connection except to this computer (any other address or name lookup would raise).
* Nothing else changed: gateway (Ollama tiers), permissions, proposals, approvals, executor, audit.

## Results (measured; `tests/test_orchestrator_graph.py` and the existing scenario tests run on both engines)

| Suite | classic | graph |
|---|---|---|
| orchestrator, orchestrator-LLM, five scenarios, registry, evaluation (89 tests) | 89 passed | 89 passed |
| graph-specific tests (path, parity of results on two goals, early end, no checkpointer or tables, no interrupts, tracing off, no outside connection) | n/a | 8 passed |

Switch engine for the tests with `TEST_ORCHESTRATOR_ENGINE=classic|graph`; CI runs the default and then the classic engine for the same three scenario files.
Decision: all passed with identical safeguards, so **graph is the default**; `classic` stays selectable by configuration.
Live model behaviour (drafts, latency) is unaffected by the engine and is reported in `draft-diagnosis.md` and `PROGRESS.md`; it was not re-measured per engine.

## Dependency record (owner-approved; free, open source, permissive)

`langgraph==1.2.24` (MIT), pinned by hash in `backend/requirements/*.lock`. It pulls in: `langgraph-checkpoint 4.3.2` (MIT), `langgraph-prebuilt 1.1.3` (MIT),
`langgraph-sdk 0.4.14` (MIT), `langchain-core 1.8.5` (MIT), `langchain-protocol 0.0.22` (MIT), `langsmith 0.16.2` (MIT; installed but tracing is forced off),
`jsonpatch 1.48` and `jsonpointer 3.12` (BSD-3), `orjson 3.13.0` (MPL-2.0 file-level, dual with Apache-2.0/MIT), `ormsgpack 1.13.1` (Apache-2.0 or MIT),
`tenacity 9.2.1` (Apache-2.0), `uuid-utils 0.19.0` (BSD-3), `xxhash 4.1.0` (BSD-2), `zstandard 0.25.0` (BSD-3), `httpx 0.29.0` (BSD-3), `requests 2.34.2` (Apache-2.0),
`requests-toolbelt 1.0.0` (Apache-2.0), `distro 1.9.0` (Apache-2.0), `sniffio 1.3.1` (MIT or Apache-2.0), `urllib3 2.8.0` (MIT). Licences read from the installed package metadata.

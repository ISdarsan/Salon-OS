# Phase 12 — language-model milestone: how the agents think

Status: implemented and verified locally on 2026-11-25. Not committed, not pushed, no hosted migration, no model
downloaded, no paid usage, no hosted provider called.

## 1. What changed and why

Until this milestone the five agents were deterministic Python. They produced correct, safe, well-labelled analysis, but
there was no language model anywhere, so calling them "AI agents" was wrong. They now reason with a real model.

The rule that keeps this safe is a split of responsibilities:

| Code decides (never the model) | The model does |
|---|---|
| Every number, threshold, stock quantity, schedule conflict, who is on leave | Decides which findings matter most, and in what order |
| Which tools exist, which an agent may use, tenant/branch scope, permissions | Chooses among the *permitted* read-only tools when a question is asked |
| Whether anything may be proposed, the risk tier, the approval rule | Says whether a person should look at a finding (a request, not a proposal) |
| That nothing is executed, sent, ordered or changed | Explains in plain words, states what it is unsure of, drafts a careful message |
| Idempotency, audit trail, kill switch, org enablement | Plans which agents a free-text request needs, and writes the combined summary |

The model never sees a database, a tool handle or a secret. It receives a compact JSON of facts the code already
computed, and it answers in a fixed JSON schema.

## 2. The gateway (`backend/app/services/llm/`)

Provider-independent, standard library only (no new dependency).

* **Providers:** Ollama (default, local; NDJSON streaming, JSON-schema constrained output), Gemini (optional hosted; key is
  sent only in the `x-goog-api-key` header), an OpenAI-compatible adapter for LM Studio (optional). Gemini and LM Studio are
  implemented and unit-tested against recorded/mocked wire formats only. **They have not been run against the real
  services.**
* **Routing:** a primary provider, ordered fallbacks, and per-agent overrides (`LLM_AGENT_ROUTES`), including a model tier.
* **Tiers:** `default` = `gemma3:4b`. `quality` = `llama3.1:8b`, explicit opt-in only. Never both loaded at once: before
  using a local model the gateway unloads any other resident Ollama model. The quality tier needs free RAM above
  `LLM_MIN_FREE_RAM_GB` (default 3 GB); otherwise it falls back to the default tier and records why.
* **Privacy:** every request carries a sensitivity (`none`, `personal`, `customer`). A hosted provider is refused unless
  `LLM_EXTERNAL_ENABLED=true`, and *never* receives `personal` or `customer` data unless `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL=true`
  as well (default false, to stay false until the privacy/consent decision is made). Free-text user questions count as
  personal. Hosted tests must use synthetic data.
* **Concurrency:** local calls run one at a time (parallel local calls did not help on the target laptop); hosted calls may
  run up to 2 at once. Queue timeout, a total deadline per call (cold start included), bounded retries with backoff for
  retryable errors only, and one schema-repair retry for invalid JSON.
* **Cost/usage:** every attempt (including failures) is metered into `llm_usage` (counts and timings, no prompt or answer)
  and shown on the run page. An optional price table estimates cost; it is blank by default and never invented.
* **Warm model:** nothing warms up at startup. An owner can press warm-up (`POST /agent-llm/warmup`) and see the cold-start
  time. After use Ollama keeps the model for `OLLAMA_KEEP_ALIVE` (default 10 minutes) and then unloads it.
* **Kill switch:** `AGENTS_KILL_SWITCH` and `LLM_ENABLED=false` both stop all model calls.

## 3. The reasoning step (`agents/business/llm_step.py`)

1. The analyser computes facts and builds *candidates* (`c1`, `c2`, …): the finding, its code-computed numbers, the code's own
   one-line evidence as a fallback, the code's confidence, and whether a proposal is even allowed for it.
2. At most 8 candidates (most severe first, chosen by code) go to the model in one call. The rest are shown as found,
   without model judgement, and the result says so.
3. The model returns, per candidate: priority, whether a person should act, a short note, what it is unsure of, a
   confidence. Customer Experience also returns a draft message.
4. `reason()` validates the answer against the facts:
   * unknown, duplicate or missing candidate refs are recorded and ignored;
   * any number in the text that is not in the input facts is rejected (0 and 1 are free): the code's own evidence is
     shown instead;
   * agent-specific forbidden wording (e.g. an order quantity for Inventory; refund, discount, compensation, promise,
     guarantee, links and email addresses in a customer draft) is rejected;
   * the confidence can only be *lowered* from the code's value;
   * a proposal is created **by code** only where the model's judgement passed validation *and* asked for one *and* the
     candidate is allowed to be proposed.
5. Every rejected claim is recorded in the result (`reasoning.issues`) and shown in the UI.

If no provider can answer, the run **fails honestly** (`llm_unavailable` / `llm_invalid_output`). There is no silent
deterministic fake: a result that says a model reasoned is always true, and a result without one says so
(`reasoning.mode = skipped_no_candidates` when there was nothing to judge, so no call was made).

## 4. Per agent

| Agent | Model call | Tool selection by the model | Notes |
|---|---|---|---|
| Inventory | judges low/unusual stock, orders by priority | optional `inventory.movement_summary` when a `question` is given | never suggests quantity, supplier or price |
| Scheduling | judges conflicts, assignment issues, overload, gaps | optional `scheduling.leave_facts` | staff names → sensitivity `personal` |
| Quality | judges recurring complaint/review patterns | chooses among complaint and review statistics | branch-level only; no individual blame; counts are not causes |
| Customer Experience | judges follow-ups and writes draft messages | chooses among open complaints and low reviews | raw complaint text is **never** sent; only code facts and a first name; drafts stay `not_sent`, checked, else a fixed template |
| Orchestrator | plans a free-text request into agents and sub-questions; writes the combined summary and next steps | n/a | model may only pick registered agents; code orders, de-duplicates and runs them as ordinary child runs with full permission checks; unknown agents are ignored; an unsupported request starts nothing; conflicts stay code-computed |

Tool selection only happens when the person supplies a `question`. Without one there is nothing to interpret and the
default tools run.

## 5. Tests

Normal tests never need a model: an autouse simulated provider (`tests/llm_sim.py`) answers like a cooperative model, and
tests replace it to play a careless or hostile one (invented numbers, invented agents, offers in drafts, claims that something
was done, provider failure). Local HTTP servers emulate the Ollama, Gemini and OpenAI wire formats for the adapter tests.
The simulated model is **not** evidence that the real model behaves well. That is the job of the opt-in live benchmark
(`tests/live`, `RUN_LIVE_LLM=1`, synthetic data only).

## 6. Measured on the target laptop (RTX 3050 4 GB, 15.7 GB RAM, about 2–4 GB free)

Real model, real gateway, full agent run through the API and database, synthetic data, `gemma3:4b`, model unloaded
before the first run. Wall-clock seconds are for the whole run (data reads included).

| Agent (data) | Whole run | Model time | Model load | First token | Model calls | Notes |
|---|---|---|---|---|---|---|
| Inventory (2 low products) — **cold** | 22.3 s | 21.5 s | 9.6 s | 10.4 s | 1 | first run after unloading the model |
| Scheduling (conflict + unassigned) | 7.2 s | 6.6 s | 0.01 s | 0.67 s | 1 | warm |
| Quality (4 recurring complaints) | 7.5 s | 6.9 s | 0.01 s | 0.70 s | 1 | warm; two model confidences lowered by code |
| Customer Experience (1 overdue complaint, 1 low review) | 15.7 s | 14.9 s | 0.01 s | 0.76 s | 1 | warm; writes two drafts, which is most of the time |
| Orchestrator, request "briefing on stock and open customer issues" | 31.4 s | 12.0 s (own 2 calls) | 0.01 s | 0.64 s | 2 own + 1 per child | routed to Inventory and Customer Experience, ran them in turn, then wrote the summary |

Single runs on one machine, not averages. Honest reading: with a 4B local model a warm single agent takes about 7–16 s and
a two-agent briefing about 30 s; a cold start adds about 10 s. **This does not meet the 2–4 s (simple agent) or 5–8 s
(orchestrator) targets.** The first word of a model answer arrives in under a second once warm, but the UI cannot show
it yet (see limitations). The UI acknowledgement time and failure time with no model running were not measured.

Earlier standalone benchmark of the model itself: `gemma3:4b` about 18–21 tokens/s, warm first token about 0.45 s, 8/8
valid JSON; `llama3.1:8b` about 9–11 tokens/s, noticeably better tool selection and planning, cold load about 23 s;
`phi3` rejected (invalid JSON). The orchestrator planner was tuned after the first live run showed the 4B model refusing a
plain "stock and open customer issues" briefing as unsupported; with the route listed before the `supported` flag, a short
example and a "prefer answering" rule it routed 5 of 5 supported probes to sensible agents, refused 3 of 3 action
requests, and followed a prompt injection to non-existent agents which the code then dropped. That is a handful of
probes, not a benchmark.

**Not measured:** Gemini speed or quality (no key); LM Studio (not installed); `llama3.1:8b` inside the agents; anything
under concurrent load.

## 7. Limitations

* Local multi-agent runs are sequential and will not meet the 5–8 s orchestrator target on this machine; the numbers above
  are the honest ones. Latency targets are targets, not claims.
* Orchestrator children run one after another because each child shares the request's database session. The gateway
  already supports two hosted calls at once; real parallel children need a session per child.
* Runs are synchronous: the browser shows no progress or streaming while a run executes. Streaming exists at the provider
  level (first-token times are measured) but needs a background job to reach the UI.
* A 4B model is weak at arithmetic and threshold judgement, which is exactly why code owns those. It can still pick a poor
  priority order or give a vague note; validation catches false claims, not mediocre judgement.
* At most 8 findings per run are reasoned about; the rest are listed unjudged.
* Fail-honest policy: with no model available the agents do not run. This is deliberate; it may be relaxed to a clearly
  labelled "analysis only" mode later if wanted.
* Nothing executes an approved proposal.

## 8. What is needed to benchmark Gemini

1. A free-tier API key from the owner, placed in `GEMINI_API_KEY` (in `backend/.env`, never committed).
2. The model id in `GEMINI_MODEL`, confirmed against that account.
3. `LLM_EXTERNAL_ENABLED=true` and either `LLM_PRIMARY_PROVIDER=gemini` or `LLM_FALLBACK_PROVIDERS=gemini`.
4. Synthetic data only (the live tests are synthetic). `LLM_ALLOW_CUSTOMER_DATA_EXTERNAL` stays false, so under the default
   privacy settings only Inventory and Quality (sensitivity `none`) may use Gemini; Scheduling, Customer Experience and the
   orchestrator (which carry names or free text) are refused for a hosted provider and say so. Route just those two agents
   with `LLM_AGENT_ROUTES`, e.g. `{"inventory": {"provider": "gemini"}, "quality": {"provider": "gemini"}}`.
5. A written privacy/consent decision before any real customer-identifiable data may go to a hosted provider.

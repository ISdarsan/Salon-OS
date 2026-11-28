# SalonOS: setup, architecture, KPIs and accuracy

Only measured results are stated. All data is synthetic except the local shelf photos used for the vision measurement.

## 1. Setup
Needs Windows with Python 3.13, Node.js and Ollama (`ollama pull gemma3:4b`; `llama3.1:8b` optional). Install the backend from `backend/requirements/all.lock` (hash-pinned) into `backend/.venv`, and the frontend with `npm ci`. Then `.\scripts\dev.ps1 reset`. The database is an embedded local PostgreSQL; no account or paid service is needed. Testing steps: `TEST_GUIDE.md`.

## 2. Architecture
* **Frontend:** React and TypeScript.
* **Backend:** FastAPI, SQLAlchemy, Alembic.
* **Database:** PostgreSQL with forced row-level security; the application connects through a restricted role. Permissions are checked in the API and again in the database.
* **Worker:** detects business events, opens cases, runs them as the branch Manager, sends queued messages (fake provider locally).
* **Agents:** an Orchestrator (a LangGraph state graph, diagram in `orchestrator-graph.md`) and four specialists: inventory, scheduling, quality, customer experience.
* **Model:** local only, through Ollama. Code computes the facts; the model ranks, explains and drafts, and code checks its figures.
* **Control:** agents only propose. A person approves; a deterministic executor performs the action once; all of it is audited.
* **Vision:** a separate process counts products in shelf photos. A count is an observation, never an automatic stock change.

## 3. KPIs and measurements
| Measure | Result | Conditions |
|---|---|---|
| Scenario cases opened and run with no person starting them | 5 of 5 ready, 6 proposals, all pending | demo data, local `gemma3:4b`, walkthrough |
| Actions executed without approval | 0 observed | same walkthrough and the tests |
| API latency | p50 135 ms, p95 234 ms, p99 318 ms; 0 errors in 1,650 requests | 8 clients, 30 s, read endpoints, small data, laptop (`load-test-results.json`) |
| Backup and restore | 8 of 8 checks | throw-away local database |

Business KPIs such as revenue, retention or time saved were **not** measured: there has been no trial with real use.

## 4. Accuracy
### Vision (13 local validation photos)
| Precision | Recall | AP50 | Zones within +/-1 | Target |
|---|---|---|---|---|
| 0.792 | 0.875 | 0.858 | 73.1% | 90% (**not met**) |

The sample is very small, and the licences of the photo data and weights are not yet confirmed (D-075).

### Drafting model (the same six synthetic cases)
| Model | Drafts written | Time per call |
|---|---|---|
| `gemma3:4b` | 2 of 6 | 3.6 to 9.1 s |
| `llama3.1:8b` | 5 of 6 | 8.9 to 19.7 s |

No draft failed validation. This measures whether a draft was produced, not how good it is; no human quality rating was done (`draft-diagnosis.md`).

## 5. Test evidence and limits
Test counts, gaps and everything unverified are in `RELEASE_CHECKLIST.md`.

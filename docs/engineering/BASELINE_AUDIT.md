# SalonOS baseline audit (Phase 0)

Date 2026-11-26. Branch `ui/premium-redesign`, HEAD `f03b368`. Nothing pushed, deployed or migrated on a hosted database.

**How to read this document.** It is a structural audit: directory and migration inventory, keyword and TODO scans, the
route registry, and the test results recorded during the previous sessions. It is **not** a line-by-line review of every
module, and it does not re-prove business logic. Status values say what was actually established; "implemented but
unverified" means code exists and the existing tests pass, but no independent end-to-end check was made in this audit.

## 1. Repository structure

| Area | What is there |
|---|---|
| `backend/app` | FastAPI app: `api/v1/endpoints` (17 route modules), `models`, `schemas`, `repositories`, `services` (about 55 service modules, plus `agents/`, `llm/`, `reporting/` packages), `core` (config, permissions), `db` |
| `backend/alembic/versions` | 18 hand-written migrations, 0001 foundation to 0018 llm_usage |
| `backend/tests` | pytest suite with a throw-away embedded PostgreSQL; authz goldens in `tests/authz/`; opt-in live model tests in `tests/live/` |
| `frontend/src` | React + TypeScript + Vite; pages for access, auth, billing, catalogue, dashboard, feedback, finance, inventory, portal, products, reports, schedule, team, workforce, agents |
| `docs/` | `architecture/` (design per phase), `development/` (acceptance reports), `requirements/` (client requirements, owner decisions, open questions). `docs/engineering/` and `docs/product/` did not exist before this audit |
| `datasets/`, `videos/` | Phase 11 shelf-vision data (git-ignored by the owner's `.gitignore` change; not committed) |
| `.github/workflows/ci.yml` | one CI workflow. No Dockerfile or compose file exists |

## 2. Test baseline (recorded, not re-run in this audit)

| Check | Result (last full run, 2026-11-26) |
|---|---|
| Backend `pytest` (`REQUIRE_DB_TESTS=1`) | 1605 passed, 5 skipped (opt-in live-model tests), 0 failed, 15 m 23 s |
| `ruff check`, `ruff format --check`, strict `mypy app tests` | clean (302 files formatted, 301 typed) |
| Frontend `vitest` | 20 files, 335 passed |
| `tsc -b`, `oxlint`, `vite build` | no errors; oxlint warnings only (react-refresh exports); pre-existing chunk-size warning |
| Gemini live benchmark | **not obtained**: see section 9 |

## 3. Phase-by-phase completion matrix (against the master prompt)

| Prompt phase | State found | Evidence |
|---|---|---|
| 1 Domain model and database | Largely present: 93 tables at audit time (95 after migrations 0019-0020), forced RLS, append-only ledgers, decimal money, check constraints | migrations 0001-0018, `DATABASE_SCHEMA.md`, migration and RLS tests |
| 2 Multi-tenant security | Present and heavily tested: server-side `AuthContext`, per-branch grants, RLS, authz golden files (313 routes classified) | `test_authz_registry.py`, `test_rls_isolation.py` |
| 3 Authentication and user management | **Partial.** Sign-in is delegated to Supabase Auth; the backend verifies JWTs. Identity-provider invitation is explicitly NOT implemented (`access_service.py` says so). No backend password-reset, email-verification or session-revocation flow | `access_service.py` docstring, no auth endpoint module |
| 4 Salon, branch, catalogue, staff, products | Present (catalogue, staff, mapping, products, branch settings) | `catalogue.py`, `staff.py`, `products.py` |
| 5 Appointments and scheduling | Present, including availability rules, leave and attendance | `appointment_service`, `availability`, `schedule_service` |
| 6 Customer and staff portals | Present (portal endpoints and pages) | `portal.py`, `pages/portal` |
| 7 POS, billing, payments, refunds | Present; configuration gaps by design (GST rate, limits unset, billing blocks when unconfigured). **No credit-note entity** (keyword absent); no payment-provider integration | `billing_service`, `billing_math`; zero hits for `credit_note`, razorpay, stripe |
| 8 Memberships | Present as code (67 files mention it); benefit rules are unset owner decisions | tests exist |
| 9 Inventory and procurement | Present (ledger, purchasing, transfers, consumption). Purchase-order and goods-receipt code exists | `inventory_service`, 0006 |
| 10 Shelf vision | Research prototype only (dataset, baseline detector with sha256-pinned checkpoint). Not connected to inventory, correctly | `datasets/shelf_v1`, `PHASE11_KICKOFF.md` |
| 11 Finance, expenses, advances, payroll | Present (0010, 0011, calc and payment services) | `payroll_calc`, `advance_service` |
| 12 Complaints and reviews | Present (0012) | `complaint_service`, `review_service` |
| 13 Reports and churn | Reports present (0013). **Churn: not implemented** (2 incidental keyword hits, no model) | `services/reporting`, grep |
| 14 Agentic framework | Present: registry, read-only tools, proposals, approval, enablement, kill switch, five LLM-powered agents, provider gateway (Ollama default; Gemini and LM Studio mock-tested). **LangGraph not used** (section 7) | commit f03b368 |
| 15 Notifications and integrations | **Mostly missing.** `notification_service` is in-app only. No email, SMS, WhatsApp, payment or webhook integration | zero hits for smtp, twilio, webhook |
| 16 API contracts and frontend | Present; OpenAPI generated by FastAPI; frontend tests stub the API, so contract drift is not caught by them | `vitest` stubs `apiClient` |
| 17 Testing and quality gates | Strong unit, service, authz, migration and RLS coverage. **Cross-module workflows A-J are not implemented as dedicated end-to-end tests** (some are covered piecemeal) | to be mapped in the first batch |
| 18 Performance and operations | **Mostly missing:** no Docker, no deployment or backup guide, no structured logging or metrics beyond request-id middleware, no background job system, synchronous agent runs | no infra files |
| 19 Production readiness | Not yet assessed beyond this audit | n/a |

## 4. Feature matrix

| Feature | Existing implementation | Status | Missing work | Verification |
|---|---|---|---|---|
| Multi-tenant isolation and RLS | forced RLS, `AuthContext`, branch grants | Complete and verified | none known | 1605 backend tests incl. RLS and authz goldens |
| Roles and permissions | permission-based, three business roles plus HR and Accountant add-ons | Complete and verified | roles named in the master prompt (Admin, Receptionist, Inventory manager) map to permission bundles, not separate roles: confirm with owner | authz tests |
| Sign-in, JWT verification | Supabase JWT verification | Implemented but unverified against a live identity provider | hosted integration postponed (credential rotation pending) | local verifier tests only |
| Invitation, password reset, email verification, session revoke | delegated to Supabase; backend invitation not built | Missing | design with owner after rotation | none |
| Catalogue, staff, products | endpoints, services, pages | Complete and verified (unit level) | none known | tests |
| Appointments and availability | rules engine, conflicts, leave | Complete and verified (unit level) | DST edge cases not specifically audited | tests |
| Customer and staff portals | endpoints and pages | Implemented but unverified end to end | | tests |
| Billing, invoices, payments | invoice math, PDF, payments | Partially implemented | credit notes; payment-provider integration; GST rate, discount and refund limits unconfigured (owner decisions) | tests |
| Refunds | present (32 files reference it) | Implemented but unverified | refund limit decision | tests |
| Memberships | present | Partially implemented | benefit and expiry rules undecided | tests |
| Inventory and procurement | ledger, POs, receipts, transfers | Complete and verified (unit level) | inventory agent proposals do not yet create real purchase orders (proposal-only by design) | tests |
| Shelf vision | research baseline | Blocked / research prototype | real-world validation; review workflow; integration | sha256 pinned baseline |
| Expenses, advances, payroll | services and payments | Implemented but unverified (policies undecided) | payroll policies unset | tests |
| Complaints and reviews | services and pages | Complete and verified (unit level) | | tests |
| Reports and analytics | registry-driven reports | Complete and verified (unit level) | reconciliation proof against raw tables not audited | tests |
| Churn prediction | none | Missing | definition, baseline model, evaluation | n/a |
| Agent runtime and five LLM agents | f03b368 | Complete and verified (local model); hosted unverified | Gemini benchmark; Orchestrator routing quality on a 4B model | tests; live Ollama runs |
| LangGraph orchestration | not used | Missing (by evaluation, section 7) | decision | n/a |
| Notifications (email, SMS, WhatsApp) | in-app only | Missing | provider selection (owner decision) | n/a |
| Payment provider and webhooks | none | Missing / Blocked by external dependency | provider choice | n/a |
| Docker, deployment, backup, monitoring | none | Missing | all of Phase 18 | n/a |
| Background jobs | none; runs are synchronous | Missing | needed for long agent runs and notifications | n/a |
| End-to-end workflows A-J | piecemeal in service tests | Partially implemented | dedicated cross-module tests | to build |

## 5. Security findings (preliminary, from inspection and the existing tests)

* **Good:** server-side authorization, RLS, authz goldens, secrets kept out of code, hosted providers off by default,
  privacy gating for LLM calls, append-only audit and usage tables.
* **Open:** (rate limiting, logging and the dependency scan are now done locally, see addendum 14); no webhook signature
  handling (nothing to sign yet); identity-provider flows unbuilt; the exposed Supabase credentials from earlier phases
  still require rotation (owner action) and must not be used.
* **To do in Phase 19:** CORS review for production, file-upload review (dependency audit and log-redaction test: done, addendum 14).

## 6. Performance and reliability risks

* Agent runs are synchronous and, with a local 4B model, take roughly 7-31 s (measured earlier); no background queue.
* Reports rely on RLS per-row policy cost on large tables (recorded in earlier phases: about 5 s at 30k invoices).
* Structured logging added (addendum 14); still no metrics or tracing.

## 7. LangGraph evaluation (conclusion, with reasons)

The current runtime already has: typed per-agent input and output schemas, a code registry, tool allowlists enforced per
call, human approval with separation of duties, an append-only run, tool-call and audit trail, idempotent runs, bounded
execution, and a one-level child-run orchestrator. Its flows are short (one reasoning call per agent; plan, children, summary
for the orchestrator) and synchronous. LangGraph would add value for **long-lived, interruptible, multi-step workflows with
checkpointing** (for example an approval that waits for days and resumes). That need does not exist yet because no executor
for approved proposals exists. Adding it now would be a wrapper around linear code and a new dependency. **Recommendation:
do not adopt LangGraph now; revisit when an approved-proposal executor or a background job system is built**, and then
evaluate it against a simple persisted state machine. This is a recommendation for the owner to confirm, not a final decision.

## 8. Prioritised defects and blockers

| Severity | Item | Dependency |
|---|---|---|
| Blocker (owner) | Supabase credentials exposed earlier must be rotated before any hosted integration | owner |
| Blocker (owner) | GST rates and registrations, discount and refund limits, membership rules, payroll and commission policies, cancellation policy, data retention | owner decisions (see `docs/requirements/OPEN_QUESTIONS.md`) |
| Blocker (external) | Payment and notification provider selection | owner |
| High | No credit-note mechanism for invoice corrections | design after GST decision |
| High | No deployment, backup, restore or monitoring material; no Docker | none |
| High | Authentication management flows (invitation, reset, verification, revocation) not built | rotation, identity provider decision |
| Medium | Cross-module chains for C, G, H, J now exist; the other workflows are partly chained (see `WORKFLOW_TRACEABILITY.md`) | none |
| Medium | Rate limiting is in memory per process; container images not scanned; Python deps unpinned | shared store, Docker, lockfile |
| Medium | Frontend tests stub the API; no contract test against the real OpenAPI schema | none |
| Medium | Churn analytics absent | data definition |
| Low | Orchestrator routing quality depends on a 4B local model | optional quality tier |

## 9. External dependency recorded today: Gemini

The Gemini benchmark runner and tests work (guards and offline paths verified). A run with a free-tier key today could not
produce numbers: the model id `gemini-3.8-flash` exists on that account (metadata lookup succeeded, 1,048,576 input and
65,536 output token limits, `generateContent` supported), but inference returned **HTTP 429 (rate limited) and then HTTP 503
"high demand" on 8 consecutive attempts over about four minutes**. This is provider-side capacity, not a defect found in
SalonOS. One open check remains: the model's metadata lists `generateContent` but not `streamGenerateContent`, which the
gateway's Gemini adapter uses. That could not be confirmed while the service returned 503. If streaming is unsupported the
adapter needs a non-streaming path (and then time-to-first-token cannot be measured for Gemini).

## 10. Proposed execution order

1. Documentation foundation: this audit, `OPEN_BUSINESS_DECISIONS.md`, feature matrix (derive from section 4).
2. Cross-module end-to-end workflow tests (A-J), mapping what existing tests already cover and filling the gaps. This is
   the cheapest way to find real integration defects before adding features.
3. Gemini adapter: confirm streaming support when the service is available; add a non-streaming fallback if required.
4. Credit notes after the owner supplies the GST decision.
5. Operations: Dockerfile and compose, structured logging, configuration validation, backup and restore guide, deployment guide.
6. Authentication management (after credential rotation and an identity-provider decision).
7. Notifications and payment-provider interfaces with sandbox or mock providers (after provider selection).
8. Churn baseline analytics.
9. Background jobs, then revisit LangGraph (section 7).
10. Final production-readiness review.

## 11. First implementation batch (not started)

* `backend/tests/e2e/` with workflows A-J as API-level tests on the throw-away database, one file per workflow, each
  asserting persisted state, audit records and tenant isolation. Expected behaviour: failures found become a defect list
  here, fixed only where they are regressions or clear bugs.
* `docs/product/OPEN_BUSINESS_DECISIONS.md` consolidated from `docs/requirements/OPEN_QUESTIONS.md` and
  `OWNER_DECISIONS.md`.
* A Gemini streaming-capability check once the service responds.

## 12. Addendum 2026-11-26 (continuation session)

* **Workflow definitions A-J recovered** verbatim from the transcript; mapping in `WORKFLOW_TRACEABILITY.md`.
* **Gemini adapter** (`providers/gemini.py`): streaming is attempted first and, only on a definite 404/400 before any data,
  falls back once to `generateContent` (remembered per provider instance). 429, 5xx and timeouts never fall back, so an
  overloaded provider is not called twice. Google's reference documents `streamGenerateContent` for the Gemini API, and
  `supportedGenerationMethods` from the models endpoint is not treated as authoritative for streaming (other models'
  listings omit it too). Whether `gemini-3.8-flash` accepts streaming is still unverified against the live service.
* **Bug found by the new tests and fixed:** `http_json` let a raw `JSONDecodeError` escape on a non-JSON 200 body; it now
  raises a retryable `provider_bad_response` (shared by the Ollama, Gemini and LM Studio list/plain calls).
* Re-run results for this session are recorded in `docs/engineering/TEST_RESULTS_2026-11-26.md`.

## 13. Addendum 2026-11-26 (batch 2)
* Added: approved-proposal executor (migration 0019), branch business hours (migration 0020), workflow J isolation tests
  (generated from the route registry), credit-note design, Docker/deployment/backup documents, production readiness.
* A full-suite run on the tree before these changes passed (exit 0, 8 skipped). A run including them found 3 failures, all
  explained: two hard-coded table counts (93, now 95) and a model/migration drift on the new tables (missing indexes in the
  models, CHAR type, one missing foreign key in the migration). All fixed; results in `TEST_RESULTS_2026-11-26.md`.

## 14. Addendum 2026-11-26 (chains, rate limiting, logging, dependency scan)
* **Chains:** workflows C (`test_workflow_c_visit.py`, 4 tests), G (`test_workflow_g_payroll.py`, 7 cases) and H (`test_workflow_h_complaints.py`, 3 tests) now
  verify persisted state, a failure or rollback path and tenant/permission scope. Test-design findings: payroll advances can only be requested for the
  current or a future month; SUBMITTED to RESOLVED is a legal complaint transition; the front-desk role may read `/complaints/summary`.
* **Rate limiting:** `app/core/ratelimit.py` middleware, `RATE_LIMITING.md`. Per process, in memory; a shared store is the multi-instance follow-up.
* **Logging:** `app/core/logging.py`, `LOGGING.md`. Review of the first draft found two leaks that tests now pin: PostgreSQL error text echoes the
  query (`LINE 1: SELECT ...`) and stack frames carried absolute machine paths; both are stripped.
* **Dependency scan:** `DEPENDENCY_SECURITY_REPORT.md`. Python: no known vulnerabilities (60 packages). npm: 4 moderate (one dev-tool chain), fixed by a shadcn patch update.
  Containers not scanned (no tooling). None of this makes the product production-ready.

# Feature matrix

Maintained from the Phase 0 audit (`docs/engineering/BASELINE_AUDIT.md`, section 4, which has the full table with
evidence). This file is the living status; update it as work lands.

Statuses: Complete and verified, Implemented but unverified, Partially implemented, Broken, Missing, Blocked by external dependency.

| Feature | Existing implementation | Status | Missing work | Verification |
|---|---|---|---|---|
| Multi-tenant isolation (RLS) | forced RLS, server-side `AuthContext` | Complete and verified | none known | backend suite, RLS and authz golden tests |
| Roles and permissions | permission bundles; HR and Accountant add-ons | Complete and verified | confirm role naming (see open decisions) | authz tests |
| Sign-in (JWT verification) | Supabase JWT verifier | Implemented but unverified | hosted check after credential rotation | local verifier tests |
| Invitation, reset, verification, revocation | none in backend | Missing | needs identity-provider admin access | none |
| Catalogue, staff, products | endpoints, services, pages | Complete and verified | none known | tests |
| Appointments and availability | rules engine, leave, attendance | Complete and verified | DST and multi-branch travel time | tests |
| Customer and staff portals | endpoints, pages | Implemented but unverified | end-to-end browser pass | tests |
| Billing and payments | GST-inclusive math, PDF, split payments | Partially implemented | credit notes; GST rate unset | tests |
| Refunds | present | Implemented but unverified | limits unset | tests |
| Memberships | present | Partially implemented | benefit and scope rules | tests |
| Inventory and procurement | ledger, POs, receipts, transfers | Complete and verified | executor for approved agent proposals | tests |
| Shelf vision | research baseline | Blocked (research) | camera plan, validation | pinned baseline |
| Expenses, advances, payroll | services, payments | Implemented but unverified | policy decisions | tests |
| Complaints and reviews | services, pages | Complete and verified | SLA, moderation policy | tests |
| Reports | registry-driven | Complete and verified | reconciliation audit | tests |
| Churn analytics | none | Missing | definition, baseline model | none |
| Agent runtime and 5 agents | LLM gateway, proposals, approvals | Complete and verified (local model) | hosted benchmark | tests, live Ollama runs |
| Notifications | in-app only | Missing | provider selection | none |
| Online payments and webhooks | none | Blocked by external dependency | provider choice | none |
| Deployment, backup, monitoring | guides written (`DEPLOYMENT_GUIDE.md`, `BACKUP_AND_RESTORE.md`); backup/restore drill passed on a disposable DB; no metrics or alerting | Partially implemented (documentation, one local drill) | monitoring and alerting, hosted validation | none |
| Rate limiting | per-address and per-verified-user limits for agent, sensitive, export and write classes, 429 + Retry-After (`RATE_LIMITING.md`) | Implemented and locally tested (34 tests); in-memory, per process | shared store (Redis) for multi-instance, per-organization quota, load test | none |
| Structured logging | JSON/text logs, correlation ids, access log, redaction, injection-safe (`LOGGING.md`) | Implemented and locally tested (40 tests) | log shipping, retention, metrics, alerting | none |
| Dependency security scan | Python and npm scanned 2026-11-26; containers not scanned (`DEPENDENCY_SECURITY_REPORT.md`) | Partially verified | container scan (CI job written, never run) | none |
| CI and reproducible installs | `.github/workflows/ci.yml` (secret scan, backend, frontend, dependency scan, containers); hash-pinned Python locks (`CI_GUIDE.md`, `DEPENDENCY_MANAGEMENT.md`) | Implemented, **not verified in GitHub Actions**; locks verified by clean local installs | first GitHub run, Docker verification | none |
| Branch business hours | `PUT/GET /branches/{id}/business-hours`, migration 0020 | Implemented and tested (recorded configuration only) | booking and availability do not read it (owner decision) | `test_business_hours.py` |
| Approved-proposal executor | one action: reorder review to draft purchase order, migration 0019 | Implemented and tested | other actions deliberately have none | `test_agent_executor.py`, `APPROVED_PROPOSAL_EXECUTOR.md` |
| Gemini adapter | streaming first, one plain-call fallback on 400/404 | Implemented and tested (mock only) | live verification pending provider capacity | `test_llm_providers.py` |
| Credit notes | design only | Blocked by business decision (GST) | everything | `CREDIT_NOTE_DESIGN.md` |
| Docker images | Dockerfiles written | Implemented but unverified (never built) | first build | `DOCKER_GUIDE.md` |
| Cross-module workflows A-J | A, E/I execution, J chain tests added; C, G, H per-module | Partially implemented | C, G, H chains | `WORKFLOW_TRACEABILITY.md` |

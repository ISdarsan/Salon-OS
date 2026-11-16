# Technology Stack Recommendation

Legend: **[CONFIRMED]** client-stated · **[PROPOSED]** recommendation · **[ASSUMPTION]** · **[OPEN]**.
The stack below was **proposed by the client/developer [CONFIRMED as the starting proposal]**. This document evaluates it; nothing is installed.

## 1. Verdict

**The proposed stack is suitable.** It is mainstream, well-supported, strongly typed on both ends, and fits a multi-tenant SaaS with an AI/CV roadmap. It has **four items needing a decision before Phase 2** and several architectural cautions. No component needs replacing, but **YOLO11's licence** and the **RLS-vs-FastAPI interaction** are real design issues, not details.

| Layer | Choice | Verdict |
|---|---|---|
| Frontend | React + TypeScript + Vite + Tailwind + shadcn/ui | ✅ Suitable |
| Backend | Python + FastAPI + SQLAlchemy | ✅ Suitable (see RLS caution) |
| Database/Auth/Storage | Supabase (PostgreSQL, Auth, RLS, Storage) | ✅ Suitable (decide how RLS is used) |
| AI | Gemini API, LangChain (where appropriate), LangGraph | ✅ Suitable with data-privacy rules |
| CV | YOLO11 + OpenCV | ⚠ Licence decision required |
| Dev | GitHub, Docker | ✅ |

## 2. Layer-by-layer evaluation

### 2.1 Frontend — React, TypeScript, Vite, Tailwind, shadcn/ui
- **Fit:** four role-based portals (customer, staff, branch, owner) with forms, calendars and tables. React+TS gives component reuse and type safety; Vite gives fast builds; shadcn/ui gives accessible, **owned** (copied-in, not a locked dependency) components so the UI can look like a salon product rather than a stock template.
- **Cautions / proposals:**
  - **[PROPOSED]** One codebase, **role-aware routing** (code-split per portal) rather than four separate apps, at least initially. Reassess if the customer portal needs SEO/marketing pages (then consider a separate static/SSR marketing site; Vite SPA alone is weak for SEO).
  - **[PROPOSED]** Mobile-first PWA for staff and customers (installable, camera access for shelf photos). Native apps are not justified yet.
  - **[PROPOSED]** Design tokens defined from the brand decision (Q-UX-1); shadcn defaults must be restyled so the product does not look like a generic admin template.
  - Data fetching: TanStack Query; forms: React Hook Form + Zod; calendar: a scheduling-capable library (evaluate in the Scheduling phase). Generate TS API types from the FastAPI OpenAPI schema to avoid drift.
  - Accessibility (WCAG 2.1 AA) and i18n (English/Malayalam, Q-GEN-3) must be built in from the start; retrofitting i18n is expensive.

### 2.2 Backend — Python, FastAPI, SQLAlchemy
- **Fit:** Python is the right language because the AI (LangGraph, Gemini SDK) and CV (YOLO/OpenCV) work is Python-native; one language across API, agents and CV avoids a polyglot split. FastAPI provides typed validation (Pydantic), OpenAPI, async I/O.
- **Cautions / proposals:**
  - **[PROPOSED]** Use **SQLAlchemy 2.x with Alembic** for migrations (Supabase CLI migrations vs. Alembic: choose **one owner of the schema**; recommend Alembic + SQL files for RLS policies, run in CI).
  - **[PROPOSED]** Modular monolith (domain modules: iam, branches, catalogue, scheduling, billing, inventory, payroll, cx, reporting, ai) with clear boundaries — not microservices. CV inference and long-running agent jobs run as **separate worker processes** (queue) so the API stays responsive.
  - **[PROPOSED]** Background jobs/queue (e.g. Postgres-backed queue, or Redis + a worker lib) for reminders, report generation, CV inference, agent runs. Select in the roadmap phase where first needed.
  - Money: `NUMERIC`/`Decimal` only; never floats. Stock quantities: `NUMERIC` with explicit unit.
  - Idempotency keys on payment/invoice/stock-consumption endpoints to survive retries and double-taps on flaky salon Wi-Fi.

### 2.3 Database — Supabase PostgreSQL, Auth, RLS, Storage
- **Fit:** managed Postgres with built-in Auth, row-level security and object storage cuts early plumbing work. Postgres is an excellent fit for ledger-style inventory and financial records.
- **The key architectural issue — RLS with a FastAPI backend:**
  - RLS policies only protect you if queries run under a **non-privileged DB role with the user's identity attached**. If FastAPI connects with the `postgres`/`service_role` key (the common shortcut), **RLS is bypassed** and isolation depends solely on application code.
  - **Options:**
    1. *App-enforced authorisation only.* Simple but a single missed filter leaks cross-branch data.
    2. *RLS as defence-in-depth (recommended).* FastAPI validates the Supabase JWT, then opens each transaction as a restricted role and sets the claims (e.g. `SET LOCAL ROLE app_user; SELECT set_config('request.jwt.claims', ..., true)` or an equivalent `app.user_id` setting), so policies evaluate per request. App code *also* checks permissions for clear errors and business rules. Service-role access reserved for migrations, background jobs, and audited admin tasks.
    3. *Frontend talks directly to Supabase for simple reads.* Possible later; adds a second access path to secure. **[PROPOSED]** avoid initially: all access through FastAPI for one audited path.
  - **[PROPOSED] Option 2.** See `PROPOSED_SYSTEM_ARCHITECTURE.md` §4.
- **Other cautions:**
  - **Supabase Auth ↔ roles:** keep authorisation data (memberships/roles/branch scope) in **our own tables**, not only in JWT metadata, so role changes take effect immediately; use short JWT lifetimes. Don't trust `user_metadata` (user-editable) for authorisation.
  - **Region/data residency:** pick the Mumbai/Singapore region deliberately; DPDP Act 2023 obligations (**[ASSUMPTION]** applicable; legal confirmation, Q-LEG-1).
  - **Connection management:** use the pooler appropriately (transaction-mode pooling and `SET LOCAL` per-transaction work together; session-level settings do not).
  - **Storage:** private buckets; per-tenant path prefixes (`org/branch/...`); signed URLs; storage policies matching DB rules. Retail shelf images and complaint evidence are sensitive.
  - **Vendor lock-in:** moderate; Supabase is standard Postgres underneath. Keep business logic in the backend, keep RLS in versioned SQL.
  - **Backups/PITR** need a paid tier; confirm plan and a restore drill before real data.
  - **Environments:** at least dev + production Supabase projects; seed data only in dev.

### 2.4 AI — Gemini API, LangChain, LangGraph
- **Fit:** LangGraph is well-suited for the Orchestrator + specialist-agent pattern (stateful graphs, human-in-the-loop interrupts, checkpointing). Gemini offers multimodal and cost-efficient models.
- **Proposals/cautions:**
  - **[PROPOSED]** Use LangGraph for orchestration and human-approval interrupts; use LangChain **sparingly** (model/tool abstractions only where they save time). Prefer plain Python and typed tool functions to avoid abstraction churn.
  - Deterministic logic first: reorder points, variance thresholds, scheduling constraints are **rules/SQL/OR-tools**, with the LLM used for explanation, classification, and drafting. LLMs must not be the source of truth for numbers.
  - **Tools = backend service functions** executed with the *acting user's or the agent's scoped identity*, so RLS and branch restrictions apply to agents too.
  - **Privacy:** minimise/redact PII before sending to Gemini; review provider terms (paid-tier API vs. data used for training); record consent (Q-AI-3).
  - **Observability and cost:** log every agent run (inputs, tools called, outputs, tokens); budget limits and rate-limiting; evaluation set for each agent; fallbacks when the API is down.
  - Prompt-injection: complaint/review text is untrusted input; agents must not execute instructions found in it.

### 2.5 Computer vision — YOLO11, OpenCV
- **Fit technically:** YOLO11 is accurate and fast for shelf-product detection; OpenCV handles preprocessing.
- **⚠ Licensing:** Ultralytics YOLO11 is **AGPL-3.0** (commercial licence available). If SalonOS is a closed-source commercial SaaS that exposes the model over a network, AGPL obligations may apply. **[OPEN] Q-CV-3**. Options: (a) buy an Ultralytics enterprise licence, (b) open-source the relevant service, (c) use a permissively licensed detector (e.g. RT-DETR/other Apache-2.0 models) — evaluate accuracy on salon products. Decide before CV work (late phase), not now; the choice doesn't affect early phases.
- **Technical cautions:** products are small, similar-looking (bottles/tubes), tightly stacked → **detection ≠ exact count**; expect confidence thresholds, per-SKU classification (detector + fine-grained classifier/embedding retrieval, e.g. a DINOv2/CLIP approach noted in the capstone PDF), and **human verification** (already required). Needs a labelled dataset from each branch's real shelves; plan for data collection and retraining; measure precision/recall per SKU. Run inference on a worker (CPU may suffice for periodic still images; GPU only for continuous video). Do not use facial recognition; blur/avoid people in frames.

### 2.6 Development — GitHub, Docker
- **[PROPOSED]** GitHub with protected `main`, PR reviews, CI (lint, type-check, unit tests, migration check, RLS policy tests, dependency/secret scanning). Docker for local dev parity (API, workers, a local Postgres for tests) and for the CV/agent workers; production container hosting to be chosen (Q-HOST-1). The workspace is **not yet a Git repo**; initialising Git is part of Phase 2.
- **[PROPOSED]** Monorepo layout (`apps/web`, `apps/api`, `packages/shared`, `docs/`, `infra/`), conventional commits, semantic migration naming, `.env.example` only (no secrets in Git).

## 3. Additions recommended (not in the proposal)

| Need | Proposal | Phase needed |
|---|---|---|
| Migrations | Alembic | Foundation |
| Background jobs | Postgres- or Redis-backed queue | Scheduling (reminders) |
| Notifications | SMS/WhatsApp/email provider (cost + regulatory approval of templates) | Scheduling |
| Payments | Gateway (e.g. Razorpay) **[OPEN Q-BILL-1]**; start with recorded offline payments | Billing |
| Testing | pytest + RLS isolation tests; Vitest; Playwright E2E | Foundation |
| Observability | Structured logging, error tracking (Sentry), uptime/health checks | Foundation |
| Secrets/config | Env-based config; secret manager in production | Foundation |
| Scheduling solver | Rule-based first; OR-Tools only if needed | Scheduling |
| Reporting | SQL views/materialised views; consider a read replica later | Reports |
| PDF invoices/reports | Server-side PDF (e.g. WeasyPrint) | Billing |
| Rate limiting & WAF | At API gateway/CDN | Pre-launch |

## 4. Risks of the stack

| Risk | Impact | Mitigation |
|---|---|---|
| RLS bypassed by service-role usage | Cross-tenant data leak | Restricted DB role per request + RLS tests in CI |
| YOLO11 AGPL | Legal/commercial | Decide licence route before CV phase |
| Over-engineering (LangGraph, CV) before core operations work | Delay; unusable product | Follow phased roadmap; AI after core data exists |
| Poor input data (negative stock, units) | AI/analytics unreliable | Data cleansing + ledger model + opening stock count |
| Free-tier Supabase limits | Outages/no backups | Paid plan for production; PITR |
| Salon connectivity | Staff can't record usage | PWA with graceful retry; consider offline queue for usage entry |
| Cost creep (LLM, SMS, WhatsApp) | Budget | Usage caps; track unit economics |
| Single developer bus factor | Maintenance | Docs, ADRs, tests, CI |

## 5. Decisions needed before Phase 2

1. **Who owns the schema** (Alembic vs. Supabase CLI) — recommend Alembic.
2. **How RLS is applied with FastAPI** — recommend per-request restricted role with claims.
3. **Brand direction** (Q-UX-1) so shadcn theme tokens can be set.
4. **Languages** (Q-GEN-3) to set up i18n.
5. **Hosting regions and environments** (Q-HOST-1).

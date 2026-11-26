# 01 - Overview

Audit date: 2026-11-26. Branch `ui/premium-redesign`. Method: the code was read directly; READMEs were not trusted. Labels: **VERIFIED** = read in code or observed in command output; **INFERRED** = deduced, not observed.

Nothing in this audit changed any existing file, ran a migration against a hosted database, or called an external service. The only files created are in `docs/audit/`.

## 1. What the product is (VERIFIED)
A multi-salon operations platform: scheduling, billing, inventory, payroll, leave and attendance, reviews and complaints, reports and a set of LLM-assisted "agents". Backend FastAPI + PostgreSQL (Supabase-style, with row-level security). Frontend React single-page app. A customer portal exists (customers log in); there is no anonymous public booking.

## 2. Stack and versions (VERIFIED from `backend/pyproject.toml`, `frontend/package.json`, shell output)
| Layer | Technology |
|---|---|
| Backend language | Python >= 3.12 (3.13.1 on the audit machine) |
| API | FastAPI >= 0.163, Uvicorn >= 0.54, Pydantic-settings >= 2.16 |
| ORM / migrations | SQLAlchemy >= 2.1, Alembic >= 1.20, psycopg 3.3 |
| Auth | Supabase Auth JWT verified with PyJWT (`app/core/security.py`) |
| PDF / import | reportlab (invoice PDFs), openpyxl (.xlsx stock import) |
| Database | PostgreSQL (tests run on 16.15; Supabase hosted) |
| Frontend | React 19.3, react-router-dom 7.18, Vite 8.3, TypeScript ~7.0, Tailwind 4.3, Vitest 5.1, Playwright 1.65, supabase-js 2.119 |
| Node | 22.14.0 on the audit machine |
| Model providers | Ollama / LM Studio (local), Gemini (hosted, off by default) |
| Container / CI | `backend/Dockerfile`, GitHub Actions `.github/workflows/ci.yml` (never run on GitHub) |

Not in the stack: Next.js, LangGraph, Groq (see `04-features.md`, `06-ai-and-vision.md`).

## 3. Folder tree (VERIFIED; node_modules, .venv, dist, caches omitted)
```
SalonOS/
  .github/workflows/ci.yml      CI (secrets, backend, frontend, dependency-scan, containers)
  assets/                       owner source material: menus, ledgers photos, salary sheet, product mapping (not code)
  backend/
    alembic/versions/           21 migrations (0001 .. 0021)
    app/
      api/v1/endpoints/         access, agents, appointments, billing, catalogue, customer_directory, feedback,
                                finance, health, inventory, me, organizations, payroll, portal, products,
                                reports, staff, workforce
      core/                     config, security, context, errors, logging, ratelimit
      db/                       session (per-request SET LOCAL ROLE salonos_app + auth user id)
      models/                   SQLAlchemy models
      repositories/             scheduling queries
      schemas/                  Pydantic request/response models
      services/                 business logic (appointment, billing, inventory, payroll, ...)
        agents/                 agent runtime, registry, executor, tools
        llm/                    gateway + providers (ollama, lmstudio, gemini)
        reporting/              report builders
    requirements/               hash-pinned lock files
    scripts/                    helper scripts
    sql/verify_rls.sql          post-migration RLS verification
    tests/                      pytest suite (+ authz/ registries, live/ opt-in)
  docs/                         architecture, engineering, product docs (+ this audit)
  frontend/src/                 pages, components, services, routes, i18n, config
  scripts/                      check_secrets.py and local helpers
  videos/, datasets/            git-ignored local material (see 06)
```

## 4. How to run (VERIFIED from the repo's guides and config; not all executed in this audit)
Backend: create venv, install from `backend/requirements/dev.lock` (`pip install --require-hashes --no-deps -r ...`), copy `backend/.env.example` to `backend/.env`, set `DATABASE_URL`, then `python -m alembic upgrade head` and `uvicorn app.main:app`. Health: `/api/v1/health` (liveness), `/api/v1/ready` (database).
Frontend: `cd frontend && npm ci && npm run dev` (needs `frontend/.env.local`). Tests: `python -m pytest` (embedded Postgres; no hosted DB touched) and `npm test`.

## 5. Environment variable names (names only)
`backend/.env.example`: ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, DATABASE_URL, DB_APP_ROLE, DB_POOL_SIZE, DB_MAX_OVERFLOW, SUPABASE_URL, SUPABASE_JWKS_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, SUPABASE_JWT_SECRET, AGENTS_KILL_SWITCH, AGENT_APPROVAL_TTL_HOURS, LLM_ENABLED, LLM_PRIMARY_PROVIDER, LLM_FALLBACK_PROVIDERS, LLM_TIMEOUT_S, LLM_QUEUE_TIMEOUT_S, LLM_MAX_RETRIES, LLM_MAX_OUTPUT_TOKENS, LLM_AGENT_ROUTES, LLM_LOCAL_CONCURRENCY, LLM_HOSTED_CONCURRENCY, LLM_MIN_FREE_RAM_GB, OLLAMA_BASE_URL, OLLAMA_MODEL, OLLAMA_NUM_CTX, OLLAMA_QUALITY_MODEL, OLLAMA_KEEP_ALIVE, LMSTUDIO_BASE_URL, LMSTUDIO_MODEL, LLM_EXTERNAL_ENABLED, LLM_ALLOW_CUSTOMER_DATA_EXTERNAL, GEMINI_API_KEY, GEMINI_BASE_URL, GEMINI_MODEL, GEMINI_QUALITY_MODEL, LLM_PRICE_INPUT_USD_PER_MTOK, LLM_PRICE_OUTPUT_USD_PER_MTOK, RATE_LIMIT_ENABLED, RATE_LIMIT_IP_PER_MINUTE, RATE_LIMIT_UNAUTH_PER_MINUTE, RATE_LIMIT_AGENT_PER_MINUTE, RATE_LIMIT_SENSITIVE_PER_MINUTE, RATE_LIMIT_EXPORT_PER_MINUTE, RATE_LIMIT_WRITE_PER_MINUTE, RATE_LIMIT_TRUSTED_PROXY_HOPS.
`frontend/.env.example`: VITE_API_BASE_URL, VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY.
Root `.env` (git-ignored) holds: SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, SUPABASE_DB_PASSWORD. Values were not read into this report.

## 6. Git history (VERIFIED, `git log`)
16 commits, 2026-11-16 to 2026-11-26, about 1,191 file-touches (+165k / -2.8k lines).
| Commit | Date | Subject |
|---|---|---|
| f22bcb8 | 11-16 | Phase 2 technical foundation |
| cdfdf9d | 11-17 | Phase 2 acceptance, Phase 3 catalogue, staff, products, mapping |
| cdfcdaa | 11-17 | Phase 4 scheduling and workforce |
| bb8e69c | 11-17 | Phase 5 customer portal |
| b939078 | 11-17 | Phase 6 billing, payments, membership |
| b0d00b8 | 11-18 | Phase 7 inventory |
| 9617101 | 11-19 | role and access management |
| 7457b84 | 11-19 | hosted-readiness docs |
| 19df399 | 11-19 | fix(ci) pipeline |
| d58f4bb | 11-19 | expenses and payroll |
| 9af66e7 | 11-20 | complaints and customer reviews |
| aea88ae | 11-22 | reports, role consolidation, HR/Accountant add-ons |
| 15c88b4 | 11-23 | docs Phase 1-10 status |
| 6ba4d8d | 11-23 | local preview workflow |
| 1c4a8cc | 11-23 | SalonOS Signature redesign (UI) |
| f03b368 | 11-26 | Phase 12 agent runtime + LLM gateway |

Working tree: about 56 modified or untracked entries are **not committed** (migrations 0019-0021, executor, rate limiting, logging, Dockerfile, locks, new tests, docs). A secret scan of history was clean (earlier audit, VERIFIED). The workflow has never run on GitHub; nothing has been pushed from this tree.

## 7. What runs today and what fails (VERIFIED, outputs from this audit)
| Check | Result |
|---|---|
| `ruff check .` (backend) | All checks passed |
| `ruff format --check .` | 316 files already formatted |
| `mypy` | Success: no issues in 314 source files |
| Backend full pytest (WSL/Linux, latest full run) | 1756 passed, 8 skipped, exit 0 |
| `oxlint` (frontend) | exit 0; 7 warnings `react(only-export-components)` (button.tsx:57, badge.tsx:54, AgentsPage.tsx:25, InputForm.tsx:19/36/148, parts.tsx:12) |
| `prettier --check` | clean |
| `tsc -b` | exit 0 |
| `vitest` | 20 files, 335 tests passed |
| `vite build` | built in 1.40 s; warning: main chunk 1,293 kB (> 500 kB) |
| `npm audit` | 0 vulnerabilities |
| `scripts/check_secrets.py` | no credentials detected |

What does **not** run or has not been proven:
* The GitHub Actions workflow has never executed. Docker images have never been built.
* The hosted Supabase project `kszkfcmhjslstkphizia` is at migration 0020 (0021 not applied there; its effect was applied by hand with an approved GRANT). The API has never been run against it end-to-end in this audit.
* No end-to-end browser test (Playwright) was run in this audit.
* Hosted LLM and local Ollama quality were not exercised; live benchmark tests are opt-in.

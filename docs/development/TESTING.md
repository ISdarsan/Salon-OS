# Testing

No test uses real customer or employee information, production credentials, or a shared database. All fixtures are synthetic (`Test Org A`, `owner_a@example.test`, …).

## 1. Quick reference

| What | Command (from repo root) |
|---|---|
| Everything (backend + frontend + secret scan) | `./scripts/check-all.ps1` (Windows) · `./scripts/check-all.sh` |
| Backend only | `cd backend; .\.venv\Scripts\python.exe -m pytest` |
| Frontend only | `cd frontend; npm test` |
| Secret scan | `python scripts/check_secrets.py` |

> **Windows:** run Vitest from a shell whose working directory starts with an **uppercase** drive letter (`D:\…`). A lowercase `d:\…` breaks Vitest's module resolution (see LOCAL_SETUP troubleshooting).

## 2. Backend (pytest) — 555 tests

### Database used by tests
Tests create their **own temporary database**, migrate it with Alembic, and drop it at the end.
- **CI:** a `postgres:16` service container via `TEST_DATABASE_URL`; `REQUIRE_DB_TESTS=1` makes "no database" a *failure*.
- **Local default:** an embedded PostgreSQL 16 (`pip install -e ".[dev,localdb]"`, package `pixeltable-pgserver`) — no Docker or server needed.
- **Local override:** set `TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/postgres` (must be a superuser/owner role that can create databases and roles).
- The suite **refuses** to run if `TEST_DATABASE_URL` looks like a Supabase/hosted database, and clears `DATABASE_URL`/`SUPABASE_*` from the environment and ignores `backend/.env`, so developer or production credentials are never used.

### What is covered

| File | Covers |
|---|---|
| `test_config.py` | defaults, no secrets, derived JWT URLs, CORS parsing, role-identifier validation (SQL-injection guard), secret masking |
| `test_schema_constraints.py` | model ↔ migration parity, relationships, `updated_at` trigger, CHECK/UNIQUE constraints, composite FKs (branch∈organization), role scope rules, RESTRICT deletion, Supabase schemas untouched |
| `test_rls_isolation.py` | restricted role is non-bypass; RLS enabled+forced+policies on all tables; **org isolation**, **branch isolation**, cross-tenant write rejection, tenant keys immutable, self-escalation blocked, unauthenticated sees/writes nothing, suspended membership/profile/org, no DELETE, append-only audit, **pooled-connection leak test**, rollback hygiene |
| `test_permissions.py` | SQL ↔ Python permission parity over 280 combinations, role expectations, **new role as data only** (receptionist), grant semantics |
| `test_security_jwt.py` | real JWKS fetch over HTTP, forged/unknown `kid`, JWKS URL override; valid token; expired; wrong audience/issuer; foreign key; missing claims; anon/service roles; malformed subject; garbage; `alg=none`; HS256 downgrade/algorithm confusion; legacy HS256 secret |
| `test_redaction_audit.py` | redaction of keys and token-like strings; audit persistence with context; writers may append events they cannot read |
| `test_api.py` | 401 matrix, invalid/expired tokens, ignored client-supplied identity, profile sync (once + audited), email sync, per-role branch lists, 403 for other tenants, pagination/validation, branch creation permissions + audit + 409, branch-context switching denial, audit endpoint scoping, no token leakage into audit, no internals in errors, interleaved users |
| `test_supabase_like_environment.py` | migration as a non-superuser BYPASSRLS owner on a Supabase-shaped database; `auth`/`storage`/`public` byte-identical after upgrade **and** downgrade; Data API roles locked out; isolation with that owner |
| `test_verify_sql.py` | executes `sql/verify_rls.sql` (blocks A–D), incl. a negative control that must FAIL when RLS is disabled |
| `test_environment_variables.py` | `.env.example` names match the code; placeholders only; frontend exposes only `VITE_*` |
| `test_quantity_text.py`, `test_mapping_resolution.py` | quantity parser (fixed/range/actual/kit; ambiguous wording is never guessed) and the mapping-resolution rules (precedence, exclusions, dates, groups) — pure logic |
| `test_catalogue_api.py`, `test_staff_api.py`, `test_mapping_api.py` | Phase 3 API: validation, permissions per role, drafts invisible to non-managers, branch overrides, **branch-scoped roles created as pure data**, approval lifecycle, immutability, overlaps, effective mapping, audit without contact details |
| `test_phase3_rls.py` | RLS on all 12 new tables as the restricted role: tenant isolation, draft visibility, branch/assignment scoping, writes refused for read-only roles, tenant keys immutable, no DELETE, cross-tenant composite-FK integrity, SQL-vs-Python `has_permission_anywhere` parity |
| `test_phase3_schema.py` | partial/expression unique indexes, CHECK constraints (incl. the NULL-safe mapping shape), one primary branch, product identity/barcode |
| `test_import_service.py` | CSV importers: drafts only, line-numbered errors, no overwrite, dry-run vs commit, CLI |
| `test_health.py` | `/health`, `/ready` (503 without DB, 200 with), CORS allow/deny, error shape, request-id handling |

### Quality gates
`ruff check` · `ruff format --check` · `mypy` (strict) · `pytest`.

## 3. Frontend (Vitest + Testing Library) — 159 tests

| File | Covers |
|---|---|
| `routes/app.test.tsx` | app rendering; unconfigured auth; redirect of signed-out users (with return path); sign-in validation, wrong credentials (translated message, no raw provider text), successful sign-in & return; registration + weak password; sign-out; 401 → sign-out; role workspaces & navigation; per-role link visibility; unauthorized and no-access pages; all workspace routes protected; recoverable /me failure with retry; 404; language switch from the menu; **branch switching** (list from API, selection sent as `X-Branch-Id`, return to all, remembered/stale choice, single-branch users, load failure, empty state); `<Can>` permission rendering; error boundary |
| `services/apiClient.test.ts` | JSON handling, error mapping, network errors, bearer + scope headers, unauthenticated calls, refresh-and-retry on expiry, sign-out when refresh fails, 403 not treated as session failure |
| `lib/permissions.test.ts` | permission semantics identical to the backend; role ordering; portal selection |
| `lib/forms.test.ts` | validators; error-to-message mapping (server text never shown) |
| `pages/phase3.test.tsx`, `lib/money.test.ts` | navigation by permission; catalogue list/filter/create/validation/read-only; team privacy and creation; products and groups; mapping page (amount styles, approve flow, refusals, effective view, add line); money/quantity formatting |
| `i18n/i18n.test.tsx` | central strings; runtime switch + `<html lang>` + persistence; English fallback; Malayalam Unicode; unsupported stored language; interpolation; Indian date/number/currency formatting; every Malayalam key exists in English |

### Quality gates
`tsc -b` (strict) · `oxlint` · `prettier --check` · `vitest run` · `vite build`.
(The project uses **oxlint** rather than ESLint; it is the lint step in CI.)

Phase 4 adds 118 backend and 45 frontend tests (availability engine, appointment/workforce APIs, restricted-role RLS, migration round trip; calendar, booking, approval, schedules, attendance, leave, customer booking, notifications, time zones). Inventory and commands: [PHASE4_TESTING.md](PHASE4_TESTING.md).

Phase 5 adds 58 backend and 31 frontend tests (account linking, customer privacy, portal catalogue and availability, booking revalidation, consent and privacy requests, restricted-role RLS, migration round trip; portal shell, booking wizard, appointments, profile, privacy, administration). **Browser end-to-end tests do not exist yet.** Inventory: [PHASE5_TESTING.md](PHASE5_TESTING.md).

Phase 6 adds 133 backend and 20 frontend tests (exact money/tax arithmetic, pricing decisions, payments, refunds, membership, PDF, idempotency, branch isolation, accountant scope, ledger immutability, concurrency, history-policy regression, migration round trip; POS, invoices, collections, settings). **Browser end-to-end tests still do not exist.** Inventory: [PHASE6_TESTING.md](PHASE6_TESTING.md).

## 4. CI (`.github/workflows/ci.yml`)

Three jobs on every push to `main` and every pull request: **Secret scan**, **Backend** (PostgreSQL service; ruff, format, mypy, pytest), **Frontend** (npm ci, oxlint, prettier, tsc, vitest, build, then a check that the built bundle contains no secret markers). CI needs no secrets.

## 5. What is *not* automatically tested yet

- A live Supabase project (sign-in against real Supabase Auth, hosted migration) — blocked on rotated credentials.
- Browser-level end-to-end flows (Playwright) — planned.
- Load/performance, accessibility audits with a screen reader, and visual regression.

# Testing

No test uses real customer or employee information, production credentials, or a shared database. All fixtures are synthetic (`Test Org A`, `owner_a@example.test`, …).

## 1. Quick reference

| What | Command (from repo root) |
|---|---|
| Everything (backend + frontend + secret scan) | `./scripts/check-all.ps1` (Windows) · `./scripts/check-all.sh` |
| Backend only | `cd backend; .\.venv\Scripts\python.exe -m pytest` |
| Frontend only | `cd frontend; npm test` |
| Secret scan | `python scripts/check_secrets.py` |

### Local versus CI (same gates)

| CI job (`.github/workflows/ci.yml`) | Same thing locally |
|---|---|
| Secret scan | `python scripts/check_secrets.py` |
| Backend: ruff, ruff format, mypy, `pytest -rs` with a PostgreSQL 16 service and `REQUIRE_DB_TESTS=1` | `check-all` runs the same four commands, also with `REQUIRE_DB_TESTS=1 -rs` (a missing database fails instead of skipping; skipped tests are listed) |
| Frontend: `npm ci`, oxlint, Prettier, `tsc`, Vitest, build, Playwright browser tests (stubbed API), build credential scan | `check-all` runs the same commands, including `python ../scripts/check_secrets.py --path dist` |

* `check-all.ps1` stops at the first failing step and throws (non-zero exit); it prints "All checks passed." only after every step. Read the exit code of the launching process, not a redirected log.
* The GitHub runner uses Node 22 with **npm 10.x**; a lockfile written by a newer npm can pass locally and fail `npm ci` there. Before changing dependencies, check with the CI npm: `npx --yes npm@10.9.2 ci --dry-run --ignore-scripts` in a copy of `frontend/package.json` and `package-lock.json`, and regenerate the lock with `npx npm@10.9.2 install --package-lock-only --ignore-scripts`.
* API timestamps are UTC instants (the session is set to UTC). Tests compare instants, not text offsets. To reproduce CI's database zone locally: `$env:PGTZ = "UTC"` before `pytest`.

> **Windows:** run Vitest from a shell whose working directory starts with an **uppercase** drive letter (`D:\…`). A lowercase `d:\…` breaks Vitest's module resolution (see LOCAL_SETUP troubleshooting).

## 2. Backend (pytest) — 555 tests when this section was written; **1,304 at 2026-11-22** (see `PROJECT_STATUS_PHASES_1_10.md`)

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

## Authorization registry (role rework stage S-1)
`backend/tests/test_authz_registry.py` keeps access from changing silently. `backend/tests/authz/route_registry.json` classifies every route (action, enforcement kind, permission, level); `role_bundles.json` and `role_matrix.json` are the approved permission bundles of the six current roles and the resulting route-by-role matrix.
* **Adding a route:** the build fails with `UNCLASSIFIED ROUTE …` and prints a ready-to-paste suggestion. Choose the action class and write a note if it is a public/self/any-member exception, then run the tests with `UPDATE_AUTHZ_MATRIX=1` once and review the diff of `role_matrix.json`.
* **Changing a guard or a role bundle on purpose:** the build fails showing which routes or bundles changed; rewrite the approved files with `UPDATE_AUTHZ_MATRIX=1 pytest tests/test_authz_registry.py` and review the diff in the pull request (that diff *is* the access change).
* Membership guard rails, the database access audit and own-record checks: `test_membership_guards.py`, `test_membership_audit.py`, `test_access_audit_identity.py` (what PostgreSQL, the triggers and the backend each guarantee about the actor), `test_own_record_checks.py`, `test_portal_settings_authz.py`, `test_access_hardening_migration.py`.

## Role & access management tests (migration 0008)
* `test_role_access_database.py` (restricted role against the real schema: delegate limits, retired-role refusal, customer branch visibility, Owner-only access history, lookup minimality), `test_access_api.py` (every `/access/*` and customer-directory route for each persona: owner, managers, delegate, staff, customer, suspended, revoked, retired roles, other organization, stranger), `test_role_access_migration.py` (0007 to 0008 upgrade, backfill, downgrade refusal, re-upgrade), `test_legacy_cli.py` (dry run, confirmation, revoke-not-delete). The route registry goldens were regenerated for the 18 new routes.
* Frontend: `src/pages/access.test.tsx` (Users & access, add person, confirmation dialogs, delegate view, legacy screen) in Vitest.
* Live browser suite (`frontend/e2e-live/access.spec.ts`): owner adds a Manager and grants delegation through the UI, a delegate adds Staff in their own branch only, forced API calls a delegate must be refused, suspend/reactivate with real blocked requests and history, Owner protection, branch-limited customers with exact lookup, staff contact masking and report-view logging, legacy migration. Run it on a clean stack: `python scripts/live_stack.py --state <state.json>` (it seeds the personas used here), then `npx playwright test -c playwright.live.config.ts --project=desktop --project=mobile`. The access tests change data and are written for a fresh stack.

* **Acceptance audit additions:** lookup privacy and throttling, D-13 contact masking on every read path, migration 0008 up/down/up with the S-1 guard body, policies and triggers compared with what 0007 installed (`test_access_api.py`, `test_role_access_migration.py`), and live tests for a two-branch Manager with the branch switcher, keyboard-only confirmation dialogs and the 429 limit (`access.spec.ts`). * **Delegation lifecycle (migration 0009):** `test_delegation_lifecycle.py` (13 tests: normal delegated work and its limits; suspending the parent disables the delegation in the same transaction, including direct API calls and the restricted role; reactivation restores only what the parent suspended; a delegation revoked or suspended on its own is not silently restored; revoking the parent revokes the delegation for good, even if an operator restores the parent; parent role/branch change ends it; no delegation without an active parent in the same branch, no transfer, never organization-wide, the cascade marker cannot be written by callers; another Manager, another branch and another organization cannot use it; audit rows for parent and delegation, and no forging, changing or deleting of audit rows; the delegation role carries exactly `user.manage_staff` and `user.read`), `test_delegation_lifecycle_migration.py` (orphan backfill, S-1 guard/audit function/policies/triggers unchanged through upgrade, downgrade and re-upgrade, composite key refuses a cross-organization link), the approved bundle golden `backend/tests/authz/role_bundles.json` now includes the delegation role, and the live test that suspends, reactivates and revokes only the Manager access through the screens.
* Totals at the final acceptance run: backend 1016 tests (0 skipped), frontend 216, mocked browser 10, live browser 72 (one combined desktop + mobile run).

## Phase 8 legacy paid-run tests
* `test_payroll_payments_migration.py` (0010 data -> 0011, no invented rows, balances, new payments, downgrade restriction, clean downgrade and re-upgrade), `test_payroll_payments.py::test_a_run_paid_before_payment_records_*` and `test_an_adjustment_after_a_legacy_paid_run_*` (API, employee payslip, dashboard, adjustments, new partial payments), Vitest (legacy note, no payment list).

## Phase 8 final policy reconciliation tests
* Backend: `test_payroll_payments.py` (13: partial/full employee payments and run status, never PAID with a balance, whole-run payment as one record per employee, pay permission/branch/organization isolation, duplicate reference, concurrency, adjustments after payment, employee visibility, dashboard/list/CSV figures, half days on the payslip and paid half-day leave, database refusals as the restricted role, append-only records, row isolation), `test_payroll_payments_migration.py` (0011 additive/reversible/refuses with payments), `test_payroll_calc.py` (half-day policy, rounding), `test_front_desk_role.py` (no limit configured means no independent approval; customers and appointments at the own branch only).
* Frontend: `src/pages/finance.test.tsx` (+6: per-employee payment form, partly paid / paid-in-full states, no actions without the right, half-day deduction, employee payslip). Live: `e2e-live/finance.spec.ts` now pays one employee in two payments through the screens.

## Phase 8 tests
* Backend: `test_payroll_calc.py` (14 pure calculation tests: proration, leave, absence, cut-off, advances, divisors, leap year, rounding), `test_finance_api.py` (11 end-to-end API flows incl. advance → payroll → paid, partial recovery, leave/absence deductions, isolation, salary history, expenses within/above limit, self-approval, categories, settings), `test_front_desk_role.py` (4: billing within branch limits, no financial administration, assignable role), `test_finance_database.py` (5, as the restricted role: limits, state machines, immutability, isolation), `test_payroll_migration.py`.
* Frontend: `src/pages/finance.test.tsx` (11). Live: `e2e-live/finance.spec.ts` (expense submit → owner approve → manager pay; payroll calculate → submit → approve → finalize) and the finance screens in `layout.spec.ts` (desktop and mobile).

## Phase 9 tests
* Backend: `test_complaints_api.py` (20: submit and track, appointment branch, customer isolation, role checks, the full lifecycle with internal notes that never reach the customer, invalid transitions, the 14-day reopen window and the owner-configured window, cross-branch assignment, manager and organization isolation, filters/search/summary, priority and due date, staff involvement, front desk logging, forged fields, categories), `test_reviews_api.py` (14: eligibility, duplicates, edit-once with the original preserved, withdraw, ownership, moderation workflow and history, moderation permissions and branches, staff see only published reviews about themselves, responses, low-rating alert and complaint-from-review, filters, the same public link for every rating, branch override, link validation, owner-only settings), `test_feedback_database.py` (13, as the restricted application role: forced RLS and least privilege on every table, append-only, state machine and field rules for customers and managers, forged complaint and review rows, internal-note visibility at SQL level, cross-tenant keys, owner-only settings), `test_feedback_migration.py` (2).
* Frontend: `src/pages/feedback.test.tsx` (21). Live (real stack): `e2e-live/feedback.spec.ts` (customer complaint through the portal, manager triage with internal note, reply, assignment and resolution, the customer sees the reply and resolution but never the internal note and reopens it, another branch's manager and an unrelated role are refused, owner sets the public link, every customer is offered the same link after a 2-star and a 5-star review, moderation with a reason and a management response that leave the customer's words untouched).

## Phase 10 tests (reports)

## Role consolidation tests (migration 0014)
* `test_role_addons_migration.py` (2): additive except three approved Manager rows, exact add-on bundles, nothing forbidden in an add-on, retirement of `front_desk`, guard keeps every earlier rule, clean round trip, refusal while add-on memberships exist.
* `test_role_addons.py` (15): exact permissions at the add-on's branch only; base and branch rules; Owner-only assignment (a Manager and a delegate are refused); the lifecycle (suspend, reactivate, independent suspension stays, revoke); delegate cascade; no moving or forging; audit; the Owner-only API; reception Staff bill within limits but reach no payroll, salary, expense, report, user-administration or other branch; discount and refund limits bind Managers and desk Staff, not the Owner; the staged Manager reports rollout on a scratch database (refused until every Manager has the add-on, applies, restores, audited).
* Legacy tooling tests in `test_legacy_cli.py` and `test_access_api.py` now cover Staff + add-on mapping, permission diffs, per-person acceptance, branch selection, Accountant never offered, suspended memberships never reactivated.
* Frontend: `access.test.tsx` (legacy diff page, add-ons page, owner only), `app.test.tsx` (retired workspace addresses redirect).
* The reception persona of the finance and feedback fixtures is Staff + `addon_billing_desk` (proving permission equivalence through the existing front-desk scenarios).
* `test_role_profiles.py` (8): the 5-profile permission matrix at the database level (about 50 permissions x Owner, Manager, HR, Accountant, Staff), no profile but the Owner reaches another branch or the whole organization, add-ons at one branch need the base at that branch, Owner-only assignment, lifecycle on suspend and revoke, the legacy Accountant untouched, what HR and the Accountant reach through the API, and that neither can create, pay, refund or approve.
* `test_role_addons_migration.py` now also covers 0015 (additive, exact contents, nothing forbidden, round trip, refusal with data).
* Backend (119 new): `test_reports_financial.py` (16: a hand-calculated two-branch ledger with 12% and 18% GST, partial payments, refunds, a cancelled invoice;
  reconciliation against the billing module's daily collection summary; branch-local date boundary; branch without a time zone; manager/accountant/staff/front-desk
  scope), `test_reports_margin.py` (7: the payroll formula proved against the run-level totals, draft runs, cash vs accrual vs Legacy settled, expense statuses and
  the stock-purchase warning, the margin with every completeness note), `test_reports_appointments.py` (11), `test_reports_inventory.py` (6: weighted average
  cost, partial valuation, reversals netting, below-minimum), `test_reports_staff.py` (18: attribution only through invoice lines, no ranking, attendance rate only with a
  schedule, five-review suppression, complaints, the personal report, SQL-level tests of `own_service_counts`), `test_reports_export.py` (36: `csv_safe`, the fixed
  expense export, CSV/JSON parity for every report, PDF text, audit, rate limit, permissions), `test_reports_insights.py` (13: every rule positive and negative,
  thresholds, minimum samples, branch scope, no notification), `test_reports_migration.py` (9: migration round trip, settings-table RLS, periods, scope, catalogue),
  `test_reports_performance.py` (3: synthetic 30,000-invoice dataset, timings, RLS overhead and plans; the rows are removed afterwards).
* Frontend: `src/pages/reports.test.tsx` (28). Live (real stack): `e2e-live/reports.spec.ts` (10: ledger setup, owner figures equal the API, margin label and
  completeness, manager scope, accountant limits, front desk and customer refused, staff own page, staff performance without ranking, CSV and PDF downloads, insights off
  until configured).
* **Time-zone note for running the suite:** a few older tests (Phase 7 inventory and the live `flow.spec.ts` test 4) mix the machine's local date with UTC dates. On a machine
  whose local date is ahead of UTC (for example India between 00:00 and 05:30) they fail for that reason alone, which CI (UTC) never sees. Run with `TZ=UTC` in that window
  (PowerShell: `$env:TZ='UTC'`). See `PHASE_10_FINAL_ACCEPTANCE_REPORT.md` section G.

## 5. What is *not* automatically tested yet

- A live Supabase project (sign-in against real Supabase Auth, hosted migration) — blocked on rotated credentials.
- Browser-level end-to-end flows (Playwright) — planned.
- Load/performance, accessibility audits with a screen reader, and visual regression.

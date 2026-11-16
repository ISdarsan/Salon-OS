# SalonOS

Multi-branch salon management platform: one owner, many branches, role-based workspaces (owner, branch manager, accountant, staff, customer). Business modules (appointments, billing, inventory, payroll, AI, computer vision, …) are delivered phase by phase.

> **Status: Phase 4 complete (local), awaiting approval.** Phase 4 adds appointments, calendar, availability, walk-ins, staff schedules, attendance, leave and in-app notifications ([PHASE4_DESIGN](docs/architecture/PHASE4_DESIGN.md)). Earlier: Phase 3 complete (local). Phase 2 foundation (authentication, multi-tenant database with Row Level Security, roles, audit, shell, localization, CI) plus Phase 3: **service catalogue, staff, product master and service–product mapping** with draft→approve review and CSV import. Hosted Supabase integration is pending credential rotation. Next: Phase 5 (customer portal).

## What exists

| Area | Summary |
|---|---|
| Database | Supabase PostgreSQL via SQLAlchemy 2 + Alembic. Tenancy (`organizations`, `branches`), identities (`user_profiles`), access (`memberships`, `roles`, `permissions`), `audit_logs`. All tables have RLS enabled **and forced**. |
| Authentication | Supabase Auth (login, logout, registration). The API independently verifies every JWT (JWKS). No passwords stored by SalonOS. |
| Authorization | Roles = permission bundles in the database; per-branch or organization-wide memberships; enforced in the API **and** in PostgreSQL RLS using a restricted `salonos_app` role. |
| API | FastAPI, versioned (`/api/v1`), centralized errors, pagination convention, `/health` and `/ready`. |
| Frontend | React + TypeScript (strict) + Vite + Tailwind + shadcn/ui. Role workspaces, responsive shell, database-driven branch switcher, i18n (English; Malayalam scaffold). |
| Phase 3 | Service catalogue (categories, priced options, Regular/Member prices, branch overrides), staff & skills, product master/groups, consumption mapping (fixed/range/actual/excluded, per branch, approved line by line), CSV importers. See [PHASE3_DESIGN](docs/architecture/PHASE3_DESIGN.md) and [DATA_IMPORT](docs/development/DATA_IMPORT.md). |
| Phase 4 | Appointments (pending → confirmed → in progress → completed / cancelled / no-show, with history), day/week/month calendar, availability engine that reports unknown values instead of inventing them, walk-ins, staff schedules and overrides, attendance (location **not** verified) with audited corrections, leave with approval, in-app notifications, receptionist role. See [PHASE4_DESIGN](docs/architecture/PHASE4_DESIGN.md), [BOOKING_WORKFLOWS](docs/development/BOOKING_WORKFLOWS.md), [ATTENDANCE_SETUP](docs/development/ATTENDANCE_SETUP.md). |
| Quality | Backend 497 tests, frontend 132 tests, strict typing, lint, formatting, secret scan, GitHub Actions CI. |

## Repository layout

| Path | Contents |
|---|---|
| `frontend/` | React SPA |
| `backend/` | FastAPI service, Alembic migrations, tests |
| `docs/` | requirements, architecture, development guides |
| `scripts/` | `check-all` (all quality gates), `check_secrets.py` |
| `.github/workflows/` | CI |
| `assets/` | client source materials — **git-ignored** (business-confidential) |

## Quick start

```powershell
# Backend  (terminal 1)
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,localdb]"
copy .env.example .env            # fill in; see docs/development/SUPABASE_SETUP.md
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Frontend (terminal 2)
cd frontend
npm install
copy .env.example .env.local      # public Supabase URL + publishable key only
npm run dev                       # http://localhost:5173
```
Run every check: `./scripts/check-all.ps1` (or `.sh`). Run from `D:\…` with an uppercase drive letter on Windows.

## Documentation

| | |
|---|---|
| Setup | [LOCAL_SETUP](docs/development/LOCAL_SETUP.md) · [SUPABASE_SETUP](docs/development/SUPABASE_SETUP.md) · [DATABASE_MIGRATIONS](docs/development/DATABASE_MIGRATIONS.md) · [TESTING](docs/development/TESTING.md) |
| Architecture | [PROPOSED_SYSTEM_ARCHITECTURE](docs/architecture/PROPOSED_SYSTEM_ARCHITECTURE.md) · [DATABASE_SCHEMA](docs/architecture/DATABASE_SCHEMA.md) · [SECURITY_ARCHITECTURE](docs/architecture/SECURITY_ARCHITECTURE.md) · [AUTHENTICATION_AND_AUTHORIZATION](docs/architecture/AUTHENTICATION_AND_AUTHORIZATION.md) · [PROJECT_STRUCTURE](docs/architecture/PROJECT_STRUCTURE.md) · [TECH_STACK](docs/architecture/TECH_STACK_RECOMMENDATION.md) · [ROADMAP](docs/architecture/IMPLEMENTATION_ROADMAP.md) |
| Requirements | [OVERVIEW](docs/requirements/PROJECT_OVERVIEW.md) · [OWNER_DECISIONS](docs/requirements/OWNER_DECISIONS.md) · [OPEN_QUESTIONS](docs/requirements/OPEN_QUESTIONS.md) · [BUSINESS_MODULES](docs/requirements/BUSINESS_MODULES.md) · [ROLES](docs/requirements/USER_ROLES_AND_PERMISSIONS.md) |

## Security notes

- Real credentials live only in git-ignored `backend/.env` and `frontend/.env.local`. Only `.env.example` files (placeholders) are committed; `scripts/check_secrets.py` enforces this locally and in CI.
- The Supabase **secret key** bypasses RLS and is never used for request handling or in the browser.
- Credentials that have been shared in chat or tickets must be rotated before use.
- The development Supabase project must contain synthetic data only.

## Branding

Neutral design tokens; Naturals logos and trademarks are not used.

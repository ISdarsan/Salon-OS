# Project Structure

Status after **Phase 5**. Layout and layering rules for the monorepo.

```
SalonOS/
├─ .github/workflows/ci.yml      CI: secret scan, backend, frontend
├─ frontend/                      React SPA
├─ backend/                       FastAPI service
├─ docs/                          requirements / architecture / development
├─ scripts/                       check-all.(ps1|sh), check_secrets.py
├─ assets/                        client source materials (git-ignored, confidential)
├─ .env.example · .gitignore · README.md
```

## Backend (`backend/`)

```
backend/
├─ pyproject.toml                 deps, ruff, mypy (strict), pytest
├─ alembic.ini · alembic/         migrations (env.py reads DATABASE_URL; versions/0001_foundation)
├─ .env.example                   placeholders only
├─ app/
│  ├─ main.py                     create_app(): CORS, request-id, error handlers, router
│  ├─ cli.py                      operator commands (create-organization / create-branch / grant-role)
│  ├─ core/                       config · security (JWT) · permissions (keys, Grant) · context (AuthContext)
│  │                              · errors · redaction · logging
│  ├─ db/                         base.py (schema, naming, mixins) · session.py (RLS-aware Database)
│  ├─ models/                     Organization, Branch, UserProfile, Role/Permission/RolePermission, Membership, AuditLog;
│  │                              Phase 3: catalogue.py, staff.py, product.py (services, variants, staff, products, mapping lines);
│                              Phase 4: scheduling.py (customers, appointments, schedules, attendance, leave, notifications);
│                              Phase 5: portal.py (portal settings, link requests, consent, privacy requests)
│  ├─ repositories/               data access only (profiles, memberships, organizations, branches, audit)
│  ├─ services/                   business logic (auth, branch, audit, health; Phase 3: catalogue_service, staff_service,
│  │                              product_service, mapping_service, mapping_resolution, quantity_text, import_service;
│                              Phase 4: availability (pure rules), appointment_service, schedule_service,
│                              attendance_service, leave_service, notification_service;
│                              Phase 5: customer_identity, portal_availability, portal_service, portal_admin_service)
│  ├─ schemas/                    Pydantic request/response models (+ Page / PageParams)
│  └─ api/
│     ├─ deps.py                  auth → session → context → permission dependencies
│     └─ v1/ router.py + endpoints/ (health, me, organizations)
└─ tests/                         555 tests (see docs/development/TESTING.md)
```
Layering: `endpoints → services → repositories → models/db`. Endpoints stay thin; no business logic in route handlers.

## Frontend (`frontend/`)

```
frontend/src/
├─ main.tsx · App.tsx             entry; App = ErrorBoundary + AuthProvider + router
├─ config/                        env.ts (typed env), app.ts (product constants), navigation.ts
├─ i18n/                          index.ts (init), locales/en.ts (source), locales/ml.ts (partial), i18next.d.ts
├─ features/                      context + provider + hook per concern
│  ├─ auth/                       AuthClient interface, Supabase implementation, AuthProvider
│  ├─ session/                    /me loading
│  ├─ organization/               current organization
│  ├─ branch/                     branches from the API, selection, API scope headers
│  └─ permissions/                usePermissions, <Can>
├─ routes/                        routeObjects.tsx (route tree), index.tsx (router), guards.tsx, paths.ts
├─ layouts/                       AppShell (sidebar + top bar), AuthLayout
├─ pages/                         auth/(Login, Register), PortalHome, Branches, Unauthorized, NoAccess, NotFound
├─ components/                    ui/ (shadcn), navigation/, feedback/, forms/
├─ services/                      apiClient.ts (auth, scope, refresh/retry, errors), sessionService.ts
├─ hooks/                         useDocumentTitle
├─ lib/                           permissions, forms, errors, format (Intl), storage, utils
├─ types/                         api.ts (backend response shapes)
└─ test/                          setup.ts, utils.tsx (fake auth client + fake API)
```
Rules: pages → hooks/contexts → services → apiClient. Only `VITE_*` non-secret values are read (`config/env.ts`). No salon, branch or owner names in source. All UI text in `i18n/locales`. Neutral design tokens; no Naturals branding.

## Conventions that every new module follows

1. Backend: model → migration (RLS + grants) → repository → service → schema → endpoint with a permission dependency → isolation tests.
2. Frontend: service function → context/hook if shared → page + route (with `handle.crumb`) → nav entry → strings in `en.ts` → tests.
3. Every tenant table: `organization_id` (+ `branch_id`), RLS enabled **and** forced, column-level grants, no DELETE for the app role.

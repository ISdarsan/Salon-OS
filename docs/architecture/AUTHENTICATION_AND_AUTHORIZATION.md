# Authentication and Authorization

## 1. Authentication (who are you?)

Supabase Auth authenticates; SalonOS verifies.

```
 Browser                         Supabase Auth                 SalonOS API
   │  signInWithPassword / signUp     │                              │
   │ ───────────────────────────────► │                              │
   │ ◄── session (access + refresh) ──│                              │
   │  GET /api/v1/me  Authorization: Bearer <access token> ────────► │
   │                                                    verify signature (JWKS), exp, aud, iss, role
   │ ◄──────────────── profile + organizations + memberships ─────── │
```

| Capability | Implementation |
|---|---|
| Login / logout | `supabase-js` (`signInWithPassword`, `signOut`) behind the `AuthClient` interface (`frontend/src/features/auth`) |
| Registration | `signUp` with email, password, full name. Creates a **login only**; access to a salon is granted separately (an account without memberships sees the "not linked to a salon" screen). If email confirmation is enabled the user is told to confirm first |
| Token verification | `backend/app/core/security.py`: ES256/RS256/EdDSA through `https://<project>.supabase.co/auth/v1/.well-known/jwks.json`; HS256 only with `SUPABASE_JWT_SECRET`; requires `exp`, `iat`, `sub`, `aud=authenticated`, issuer; `role` must be `authenticated` |
| Expiry | Expired token → `401 {"error":{"code":"token_expired"}}`. The frontend refreshes once and retries, else signs out |
| Unauthorized | Missing/invalid token → `401` with `WWW-Authenticate: Bearer` and code `not_authenticated` / `invalid_token` |
| Profile sync | First authenticated request inserts `user_profiles(auth_user_id = sub, email, full_name)` and audits `user.profile_created`; later requests keep the email in step |
| Passwords | Never handled by SalonOS beyond passing them to Supabase over HTTPS |
| Secret key | Never in the browser or in request handling |

## 2. Authorization (what may you do?)

### 2.1 Model
- A **membership** grants a **role** to a user in an **organization**, optionally limited to one **branch** (`branch_id` NULL = organization-wide).
- A **role** is a bundle of **permissions** (`role_permissions`). Roles and permissions live in the database.
- Users can hold several memberships (different branches, organizations, roles).

### 2.2 Permission semantics (identical in SQL, Python and TypeScript)

| Check | Qualifying grants |
|---|---|
| **Organization-level** (`branch` not given) | only organization-wide memberships that carry the permission |
| **Branch-level** (`branch` given) | organization-wide memberships **or** a membership for that exact branch |
| "**Anywhere** in org" (used for lists/navigation) | any membership in the org carrying the permission; RLS then limits rows to allowed branches |

Parity between SQL `has_permission` and the Python implementation is tested over 280 combinations; the TypeScript version is tested against the same rules.

### 2.3 Default roles (seed data)

| Role | Scope | Permissions |
|---|---|---|
| Owner | org-wide | all |
| Branch manager | branch | organization.read, branch.read, user.read, audit.read |
| Accountant | org-wide or branch (per membership) | organization.read, branch.read, audit.read |
| Staff | branch | organization.read, branch.read |
| Customer | org-wide | organization.read, branch.read |

Phase 3 adds `catalogue.read/manage`, `staff.read/manage`, `product.read/manage` and `mapping.read/manage` (bundles and rationale: [PHASE3_DESIGN.md](PHASE3_DESIGN.md) §4); owners get all, branch managers/accountants/staff are read-only, customers read the catalogue only. The list below is the Phase 2 *foundation* set. Module permissions (e.g. `billing.refund`, `inventory.adjust`, `payroll.approve`) are added with their modules.

Phase 4 adds 18 permissions (`appointment.read/create/update/confirm/cancel/assign/progress/request`, `schedule.read/manage`, `attendance.read/punch/correct`, `leave.read/request/approve/manage`, `notification.read`) and a **Receptionist** role (branch or organization scope: bookings, walk-ins, confirmation, availability, schedule.read). Branch managers get the booking, schedule, attendance and leave-approval bundles for their branches; staff get `appointment.progress`, `attendance.punch`, `leave.request` and read access to their **own** schedule, attendance, leave and appointments through ownership rules; customers get `appointment.request` for their **own** bookings. Full matrix: [PHASE4_DESIGN.md](PHASE4_DESIGN.md) §3.

Phase 5 adds `privacy.request` (customer), `privacy.read` / `privacy.manage` (owner) and `customer.link` (owner, branch manager, receptionist). **Customer identity** stays separate from staff: a customer holds only the `customer` role, joins a salon only where an owner enabled self-registration (`portal_enroll`), and is attached to a customer record only through a reviewed link request (`portal_decide_link`); an e-mail match is never proof. Ownership of every portal call is derived from the signed-in account, never from an id in the request. See [CUSTOMER_PORTAL_ARCHITECTURE.md](CUSTOMER_PORTAL_ARCHITECTURE.md).

### 2.4 Backend enforcement
- `Depends(require_org_permission(Perm.BRANCH_MANAGE))` — organization-level permission (403 if missing).
- `Depends(require_any_org_permission(Perm.BRANCH_READ))` — through any grant; list queries are then narrowed by RLS.
- Every protected route also executes inside the RLS-enforced transaction, so a forgotten dependency still cannot read other tenants' rows.
- Permission keys are named in one place (`app/core/permissions.py`), and a test checks they exist in the seeded database.

### 2.5 Branch context
The UI sends `X-Organization-Id` and `X-Branch-Id` for the selected scope. `GET /api/v1/context` and the `get_scope` dependency validate them: the organization must be one the caller belongs to; the branch must be visible under RLS and permitted by their grants; mismatches return 403 without revealing whether the branch exists. Switching to a branch you are not authorized for is therefore impossible, whatever the browser sends.

### 2.6 Adding a role (no code change)
```sql
INSERT INTO salonos.roles (key, name, allows_org_wide, allows_branch_scoped) VALUES ('receptionist','Receptionist', false, true);
INSERT INTO salonos.role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM salonos.roles r, salonos.permissions p
WHERE r.key='receptionist' AND p.key IN ('organization.read','branch.read');
```
Do this in an Alembic migration so every environment gets it. Then grant it with a membership. If the UI should show a dedicated workspace, add the key to `ROLE_KEYS`/`PORTAL_PATHS` on the frontend (a one-line change).

### 2.7 Frontend enforcement (convenience only)
- `RequireAuth`, `RequireMembership`, `RequireRole`, `RequirePermission` guards in `routes/guards.tsx`; `<Can>` and `usePermissions()` for conditional UI.
- Role workspaces: `/owner`, `/branch`, `/accountant`, `/staff`, `/customer`; `/` redirects to the highest-priority role's workspace; wrong role → `/unauthorized`; no memberships → `/no-access`.
- Hiding UI is **never** the security boundary — the API and database re-check everything.

## 3. API error format

```json
{"error": {"code": "forbidden", "message": "You do not have permission to perform this action.", "request_id": "…"}}
```
Codes: `not_authenticated`, `invalid_token`, `token_expired` (401) · `forbidden` (403) · `not_found` (404) · `conflict` (409) · `validation_error` (422, with `details`) · `service_unavailable` (503) · `internal_error` (500). The `X-Request-ID` header is echoed (or generated) on every response for support correlation.

## 4. Endpoints (Phase 2)

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/api/v1/health` | none | liveness |
| GET | `/api/v1/ready` | none | PostgreSQL reachable + schema migrated; `503` otherwise (no details) |
| GET | `/api/v1/me` | token | profile, organizations, memberships with permissions |
| GET | `/api/v1/context` | token | validates `X-Organization-Id` / `X-Branch-Id` |
| GET | `/api/v1/organizations/{id}/branches` | token + any `branch.read` | paginated (`limit` ≤ 200, `offset`), RLS-filtered |
| POST | `/api/v1/organizations/{id}/branches` | org-wide `branch.manage` | creates a branch; audited; `409` on duplicate code |
| GET | `/api/v1/organizations/{id}/audit-logs` | any `audit.read` | paginated, optional `branch_id` |

Interactive OpenAPI docs (`/docs`) are served outside production only.

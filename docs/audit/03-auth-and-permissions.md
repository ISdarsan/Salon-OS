# 03 - Authentication, roles and permissions

Labels: **VERIFIED** (code read, file:line) or **INFERRED**.

## 1. Login flow
1. The browser signs in with **Supabase Auth** (supabase-js; env `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`). The API never sees a password. VERIFIED (frontend config; `backend/app/core/security.py` only verifies tokens).
2. The browser sends `Authorization: Bearer <access token>` to the API.
3. `JWTVerifier.verify` (`backend/app/core/security.py:89`) checks signature, expiry and audience. Asymmetric keys (ES256/RS256/EdDSA) come from the project's JWKS URL; HS256 only when `SUPABASE_JWT_SECRET` is set; `none` is refused. VERIFIED.
4. **Issuer is checked only when configured**: `"verify_iss": self._issuer is not None` (`security.py:107`). If `SUPABASE_URL` is empty the issuer check is off. VERIFIED (see issue SEC-03).
5. `get_session` (`backend/app/api/deps.py:43`) opens a transaction per request. `Database._apply_context` (`backend/app/db/session.py:70-75`) runs `SET LOCAL ROLE salonos_app`, `SET LOCAL TIME ZONE 'UTC'` and `set_config('app.auth_user_id', <verified sub>, true)`. Role and identity are transaction-local, so they cannot leak to the next request on a pooled connection. VERIFIED.
6. `get_auth_context` (`deps.py:52`) resolves the caller's memberships from the database; the organization and branch ids in the URL are **never trusted** until checked against those memberships (`deps.py:59-146`). VERIFIED.
7. Registration / invitation / password reset are not API features (identity provider handles them). A staff invitation flow is not built. VERIFIED (`DEPLOYMENT_GUIDE.md` and absence of routes).
8. Customer self-registration: `POST /portal/enroll` works only when the owner enabled self-registration and the caller knows the salon code. VERIFIED (route registry note).

## 2. Roles
The API has **six role columns** in the authorization matrix (`backend/tests/authz_registry.py:64`): `owner`, `branch_manager`, `receptionist`, `accountant`, `staff`, `customer`. In addition, **permission bundles** (add-ons / delegations) can be layered on a member: `addon_accountant`, `addon_billing_desk`, `addon_booking_desk`, `addon_financial_reports`, `addon_hr`, `delegate_staff_admin`, `front_desk`. VERIFIED (`backend/tests/authz/role_bundles.json`).

Mapping to the requirement "Admin / Manager / HR+Accountant / Staff":
| Required role | What exists | Status |
|---|---|---|
| Admin | `owner` (organization-wide) | Partial: named "owner", not "admin"; no separate platform admin |
| Manager | `branch_manager` (branch-scoped) | Done |
| HR + Accountant | `accountant` role; HR only as add-on bundle `addon_hr`; HR is not a standalone role | Partial |
| Staff | `staff` | Done |
| (extra) | `receptionist`, `customer` | Present; `customer` conflicts with "NO client accounts" |

### Permission bundles (VERIFIED, generated from `role_bundles.json`)
| Bundle | Branch-scoped | Org-wide | # permissions | Permissions |
|---|---|---|---|---|
| accountant | True | True | 17 | advance.read, audit.read, branch.read, cash.reconcile, catalogue.read, expense.read, inventory.read, inventory.report, invoice.read, mapping.read, notification.read, organization.read, payroll.read, product.read, report.export, report.financial, staff.read |
| addon_accountant | True | False | 10 | advance.read, cash.reconcile, expense.read, inventory.read, inventory.report, invoice.read, payroll.read, report.export, report.financial, staff.read |
| addon_billing_desk | True | False | 12 | appointment.create, appointment.read, complaint.log, complaint.read, discount.apply, invoice.create, invoice.read, membership.issue, membership.read, payment.record, refund.approve, staff.read |
| addon_booking_desk | True | False | 6 | appointment.assign, appointment.cancel, appointment.confirm, appointment.update, customer.link, schedule.read |
| addon_financial_reports | True | False | 4 | cash.reconcile, inventory.report, report.export, report.financial |
| addon_hr | True | False | 11 | advance.read, attendance.correct, attendance.read, leave.approve, leave.read, payroll.generate, payroll.read, payroll.review, report.staff, staff.contact.read, staff.read |
| branch_manager | True | False | 74 | advance.approve, advance.pay, advance.read, advance.request, agent.approve, agent.read, agent.run, appointment.assign, appointment.cancel, appointment.confirm, appointment.create, appointment.progress, appointment.read, appointment.update, attendance.correct, attendance.read, audit.read, branch.read, cash.reconcile, catalogue.read, complaint.log, complaint.manage, complaint.note, complaint.read, complaint.read_involved, complaint.resolve, customer.link, discount.apply, expense.approve, expense.create, expense.pay, expense.read, inventory.adjust, inventory.consume, inventory.import.preview, inventory.product.manage, inventory.purchase.create, inventory.read, inventory.receive, inventory.report, inventory.transfer, invoice.cancel, invoice.create, invoice.read, leave.approve, leave.read, mapping.read, membership.issue, membership.manage, membership.read, notification.read, organization.read, payment.record, payroll.generate, payroll.read, payroll.read_own, payroll.review, product.read, refund.approve, report.export, report.financial, report.insights, report.operations, report.read_own, report.staff, review.moderate, review.read, review.read_about_me, review.respond, schedule.manage, schedule.read, staff.contact.read, staff.read, user.read |
| customer | False | True | 10 | appointment.request, branch.read, catalogue.read, complaint.read_own, complaint.submit, notification.read, organization.read, privacy.request, review.read_own, review.submit |
| delegate_staff_admin | True | False | 2 | user.manage_staff, user.read |
| front_desk | True | False | 16 | appointment.create, appointment.read, branch.read, catalogue.read, complaint.log, complaint.read, discount.apply, invoice.create, invoice.read, membership.issue, membership.read, notification.read, organization.read, payment.record, refund.approve, staff.read |
| owner | False | True | 107 | advance.approve, advance.pay, advance.read, advance.request, agent.approve, agent.configure, agent.read, agent.run, appointment.assign, appointment.cancel, appointment.confirm, appointment.create, appointment.progress, appointment.read, appointment.update, attendance.correct, attendance.read, audit.read, billing.configure, branch.manage, branch.read, cash.reconcile, catalogue.manage, catalogue.read, complaint.category.manage, complaint.log, complaint.manage, complaint.note, complaint.read, complaint.read_involved, complaint.read_own, complaint.resolve, complaint.submit, customer.link, discount.apply, discount.override, expense.approve, expense.approve_any, expense.category.manage, expense.create, expense.pay, expense.read, feedback.configure, finance.configure, inventory.adjust, inventory.configure, inventory.consume, inventory.import.approve, inventory.import.preview, inventory.product.manage, inventory.purchase.create, inventory.read, inventory.receive, inventory.report, inventory.supplier.manage, inventory.transfer, invoice.cancel, invoice.create, invoice.price_override, invoice.read, leave.approve, leave.manage, leave.read, mapping.manage, mapping.read, membership.issue, membership.manage, membership.read, notification.read, organization.manage, organization.read, payment.record, payroll.approve, payroll.finalize, payroll.generate, payroll.pay, payroll.read, payroll.read_own, payroll.review, privacy.manage, privacy.read, product.manage, product.read, refund.approve, refund.override, report.configure, report.export, report.financial, report.insights, report.operations, report.read_own, report.staff, review.moderate, review.read, review.read_about_me, review.read_own, review.respond, review.submit, salary.manage, schedule.manage, schedule.read, staff.contact.read, staff.manage, staff.read, user.manage, user.manage_staff, user.read |
| receptionist | True | True | 21 | appointment.assign, appointment.cancel, appointment.confirm, appointment.create, appointment.progress, appointment.read, appointment.update, branch.read, catalogue.read, customer.link, discount.apply, invoice.create, invoice.read, membership.issue, membership.read, notification.read, organization.read, payment.record, refund.approve, schedule.read, staff.read |
| staff | True | False | 15 | advance.request, appointment.progress, attendance.punch, branch.read, catalogue.read, complaint.note, complaint.read_involved, leave.request, mapping.read, notification.read, organization.read, payroll.read_own, product.read, report.read_own, review.read_about_me |

## 3. Where each permission is enforced (VERIFIED)
| Layer | Mechanism | Where |
|---|---|---|
| UI | route guards and navigation hiding by role/permission | `frontend/src/routes/routeObjects.tsx` (`RequireRole`), `frontend/src/config/navigation.ts`. Cosmetic only; the server decides. |
| API | per-route dependencies `require_org_permission`, `require_branch_permission`, `require_any_org_permission_of`, plus 30 `service`-level and a few `handler`/`member`/`self`/`authenticated` checks | `backend/app/api/deps.py:59-160`; registry `tests/authz/route_registry.json` |
| Service | ownership/self checks inside services (e.g. "You cannot decide your own advance", `advance_service.py:205,235,263`) | `backend/app/services/*` |
| Database | forced RLS on all 95 tables (243 policies); API role `salonos_app` NOLOGIN, NOBYPASSRLS; append-only triggers on audit logs, stock ledger, agent trails | migrations 0001-0021; `02-database.md` |

Registry totals (VERIFIED): 317 routes. Enforcement: 273 `route` (dependency), 30 `service`, 5 `handler`, 3 `authenticated`, 3 `member`, 2 `public`, 1 `self`. A test (`tests/test_authz_registry.py`) fails if a route is added without a registry entry and a role-matrix row.

Public (no token): `GET /health`, `GET /ready`. Authenticated only: `/me`, `/context`, `POST /portal/enroll`.

## 4. Role x action matrix - what the code ACTUALLY allows
Computed from `backend/tests/authz/role_matrix.json` (generated by the real permission bundles and route registry, not hand-written). Count of the 317 routes each role may call:
| Role | Routes allowed (all) | Of which write/approve/delete/configure |
|---|---|---|
| owner | 290 | 157 |
| branch_manager | 196 | 81 |
| receptionist | 55 | 23 |
| accountant | 69 | 5 |
| staff | 48 | 21 |
| customer | 58 | 28 |

Per-route detail (one row per route, O/BM/Rc/Ac/St/Cu = owner/branch manager/receptionist/accountant/staff/customer; Y allowed, - denied) is in the table in `04-features.md` section 3.

Reading the matrix (VERIFIED):
* Accountant has only 5 write-type routes (not itemised here; see the per-route table), i.e. read-mostly finance access.
* Staff can request leave/advances and use own-day pages; cannot approve.
* Customer has 28 write routes: all under `/portal/*` (own bookings, profile, consents, privacy requests).
* Self-approval is blocked in advances (`advance_service.py:205,235,263`). INFERRED for leave and expense approvals (not line-checked in this audit).

## 5. Service key usage
* `SUPABASE_SECRET_KEY` is **not used by the API**: the backend verifies tokens through JWKS and talks to the database with `DATABASE_URL`. VERIFIED (grep of `backend/app` shows no admin-API client).
* `SUPABASE_PUBLISHABLE_KEY` is the public key, used by the browser.
* The database connection is the Supabase `postgres` owner role, but every request drops to `salonos_app` (NOBYPASSRLS) via `SET LOCAL ROLE`. Migrations run as the owner. VERIFIED (`session.py:70`).
* Migration 0021 exists because Supabase's `postgres` lacked the SET option on `salonos_app` (PG16+). Fixed by hand on the hosted project; 0021 not yet applied there. VERIFIED.

## 6. Ways one salon or role could reach another's data
Controls that block it (VERIFIED): forced RLS on all tables keyed by organization/branch; verified-token identity in `app.auth_user_id`; org/branch from URL validated against memberships; a 28-check rolled-back cross-organization test on the hosted DB and `test_workflow_j_tenant_isolation.py` locally.

Residual risks (see `07-issues.md`):
* SEC-03: issuer not verified when `SUPABASE_URL` is unset (any project signing with the same key material is the only exposure; INFERRED low in practice).
* SEC-04: rate limits are per process, so N API instances allow N times the limit.
* SEC-05: the owner role can reach every branch of its organization by design; there is no platform-level admin switcher beyond organization/branch context (`GET /context`).
* SEC-06: delegations (`delegate_staff_admin`) give user-management power; abuse is limited by audit logging only. INFERRED.
* Test databases use a superuser, which hides role-membership problems (the 0021 defect). Mitigated by the new non-superuser test.
* Branch managers of one branch cannot read another branch's rows when a permission is branch-scoped; org-wide bundles (`accountant`, owner) deliberately see all branches. VERIFIED from bundle flags.

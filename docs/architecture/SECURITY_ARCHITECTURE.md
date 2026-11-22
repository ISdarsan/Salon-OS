# Security Architecture (Phases 2–4)

Scope: tenant isolation, authentication, authorization, secrets and audit for the technical foundation.
Everything claimed as *tested* is covered by the automated suite described in [TESTING.md](../development/TESTING.md). Limitations are stated honestly in §9.

## 1. Defence in depth

```
Browser ──JWT──► FastAPI ──────────────────────► PostgreSQL
 (UI hides)      1 verify token (JWKS)            4 SET LOCAL ROLE salonos_app (NOBYPASSRLS)
                 2 load memberships               5 set_config('app.auth_user_id', <verified sub>, true)
                 3 permission dependency (403)    6 Row Level Security policies (FORCE) decide every row
```
Three independent layers must all agree: UI (convenience only) → API authorization (clear 403s, business rules) → PostgreSQL RLS (cannot be skipped by a missed `if`).

## 2. Request flow

1. **Authenticate.** `Authorization: Bearer <Supabase access token>`. The API verifies signature (ES256/RS256/EdDSA via the project's JWKS endpoint, or HS256 only if a legacy secret is configured), `exp`, `iat`, `aud=authenticated`, issuer, and `role=authenticated`. `alg=none`, unknown algorithms, algorithm-confusion (HS256 with a public key), anonymous/service-role tokens and malformed subjects are rejected.
2. **Open one transaction** (`Database.transaction`): `SET LOCAL ROLE salonos_app`, then `set_config('app.auth_user_id', <sub>, true)`. Both are transaction-local, so COMMIT/ROLLBACK discards them: **a pooled connection can never carry one user's identity into the next request** (tested with a pool of one connection).
3. **Resolve context.** Profile is created on first sight of an identity (and audited); memberships and permissions are read from the database *under RLS*.
4. **Authorize.** A dependency checks the required permission for the target organization/branch (403 otherwise). Even if skipped, RLS still limits rows.
5. **Respond.** Errors use one shape; internals (SQL, stack traces, role names) are never returned.

Client-supplied hints are *requests, not facts*: `X-Organization-Id` / `X-Branch-Id` are validated against the caller's memberships and RLS visibility on every request; user ids, roles and organization ids in bodies/headers/query strings are ignored for authorization.

## 3. Database roles and why RLS is real here

| Role | Used for | Properties |
|---|---|---|
| Owner role (`postgres` on Supabase) | migrations, CLI, readiness probe | owns the objects; has `BYPASSRLS`; **never used for user requests** |
| `salonos_app` | every user-facing query | `NOLOGIN NOBYPASSRLS NOINHERIT`; reached only via `SET LOCAL ROLE` |
| `anon`, `authenticated`, `service_role` (Supabase) | Supabase Data API | all privileges on our schemas are revoked; tables are in a schema the Data API does not expose |

Key facts the design respects:
- Table owners and `BYPASSRLS` roles ignore RLS. Connecting as `postgres` and relying on policies would be **no protection**. Hence the per-transaction switch to a non-bypass role.
- `FORCE ROW LEVEL SECURITY` is enabled on every table so that, where the owner is not a bypass role, the owner is also subject to policies.
- Tests assert that the request role has `rolbypassrls = false` and `rolsuper = false`, and that the owner connection used to *arrange* data does bypass RLS — i.e. isolation is proven using the restricted role, not the owner.

## 4. RLS policy model

Policies identify the caller only through `salonos_private.auth_user_id()` (the verified `sub` set by the API) and decide access from **verified rows in `memberships`** via `SECURITY DEFINER` helpers with `search_path = ''`:

| Helper | Meaning |
|---|---|
| `current_profile_id()` | the active profile of the caller |
| `is_org_member(org)` | caller has an active membership in an active organization |
| `has_permission(org, branch, perm)` | `branch IS NULL` → organization-level: only **organization-wide** grants qualify; `branch` given → org-wide grants **or** a grant for that branch |
| `can_read_profile(profile)` | caller has `user.read` over any membership of that profile |

Effective rules:

| Table | SELECT | INSERT / UPDATE |
|---|---|---|
| organizations | members | `organization.manage` (org-wide); only `name`,`status` writable |
| branches | `branch.read` for that branch | `branch.manage` (org-wide) |
| user_profiles | own row; others via `user.read` | insert only for own `auth_user_id`; update own, whitelisted columns |
| memberships | own; others via `user.read` for that scope | `user.manage` (org-wide) only — prevents self-escalation |
| roles / permissions / role_permissions | any authenticated caller | none (migrations only) |
| audit_logs | `audit.read` for that scope; own org-less events | insert only as yourself, in an organization you belong to; never update/delete |

Suspended profiles, memberships or organizations lose access immediately (checked inside the helpers on every query).

### 4b. Phase 3 policy additions
Reference data (categories, services, variants, designations, products, groups) is readable through **any** grant carrying the read permission (so a branch-scoped staff member can read the organization catalogue) and writable only by **organization-wide** managers; non-managers only ever see **active** rows (drafts stay private). Branch overrides and branch-level mapping lines use `has_permission(org, branch, …)` so a branch-scoped grant reaches only its own branch. Staff rows follow branch assignments through `can_access_staff`. New SECURITY DEFINER helpers: `has_permission_anywhere`, `can_access_staff`, `branch_belongs_to_org` (all `search_path=''`). Tests: `test_phase3_rls.py`.

### 4c. Phase 4 policy additions
Bookings are visible to `appointment.read` holders of that branch, to the **assigned staff member** and to the **customer who owns** the booking (helpers `is_own_staff` / `is_own_customer`). Internal notes and history sit in separate tables readable only with `appointment.read`, so a customer-facing query cannot return them. Customers may insert only a `PENDING`, `source='customer'`, unassigned booking for their own customer record. Schedules, attendance, leave and notifications follow branch scope plus ownership; a person can never write or approve their own leave decision (policy **and** CHECK), forge attendance location/status, or create a notification as someone else. Two narrow definer functions (`staff_busy_intervals`, `approved_leave_spans`) give booking staff only time ranges and dates for availability. Triggers make final appointment states immutable, force branch assignment, restrict self attendance updates to the punch-out, and block reverting leave decisions. Tests: `test_phase4_rls.py` (restricted role), `test_phase4_migration.py`.

### 4d. Phase 5 policy additions
Customers read only their own appointments, consents, privacy requests and link request (ownership helpers `is_own_customer`, `current_profile_id`). Published consent texts are visible to organization members; drafts only to `privacy.manage`. Customers cannot write link requests, memberships, other customers' rows or consent versions; consent decisions require a published version and the caller's own record and cannot be altered afterwards; privacy requests allow the customer only to submit and to withdraw while `submitted`, with a trigger that also forbids a customer from touching the decision fields. A login can be attached to a customer record only by `portal_decide_link` (the column's UPDATE privilege is revoked), which re-checks `customer.link`, candidate membership, that the record is unlinked, and that the decider is not the requester. Customer availability reuses the Phase 4 definer helpers, widened to accept `appointment.request`, so a customer's session can read **time ranges, schedule rows and leave dates** (not customers, services, notes, leave types or reasons). Privacy-request trail entries must describe the request's current status and be written by an entitled actor (a customer can only record their own submission or withdrawal), each status once, so a customer cannot forge an "approved" entry (found and fixed in the Phase 5 review). Tests: `test_phase5_rls.py`, `test_portal_api.py`, `test_portal_privacy_api.py`, `test_phase5_review.py`.

**Review finding (pre-existing, Phase 4, non-blocking):** the `appointment_status_history` insert policy accepts any row written by an actor who can see the appointment, so a customer with *direct database access* could add a history row to their own booking. Customers have no direct database access (API only) and the table is not readable by them; tighten it with the same "must describe the current status and an entitled actor" rule in a later migration.

**Resolved in Phase 6 (migration 0005):** the policy now requires the writer to be the actor and entitled to that kind of change (front-desk permissions, the assigned stylist for progress, or the booking's own customer for `created`, `change_requested` and a status change to `CANCELLED`). Regression tests: `test_phase6_rls.py`.

## Phase 6 — billing and payments
Billing tables have RLS enabled and forced, branch-scoped policies (`has_permission(org, branch, …)`), no `DELETE`/`TRUNCATE`, and no `UPDATE` at all on the ledger, lines and reconciliations. Row-locking triggers cap payments and refunds, a guard makes issued invoices immutable (even for the table owner), a deferred check ties invoice totals to lines, and invoice numbers come only from a SECURITY DEFINER function that checks the caller. Financial POSTs need an idempotency key. Card numbers are rejected in references (Luhn) and never stored. Accountants hold branch-scoped read rights only. Details: `PHASE6_DESIGN.md`, tests `test_billing_security.py`, `test_phase6_rls.py`.

## 5. Tenant & branch isolation guarantees (and evidence)

| Guarantee | Mechanism | Test |
|---|---|---|
| Org A cannot read Org B | policies + membership join | `test_org_a_cannot_read_org_b_records`, `test_org_b_owner_cannot_read_org_a` |
| Cross-tenant writes fail | `WITH CHECK`, column grants | `test_cross_tenant_writes_are_rejected`, `test_tenant_keys_cannot_be_changed_to_escape_a_tenant` |
| Branch A ≠ Branch B | branch-scoped grants | `test_branch_manager_sees_only_assigned_branch`, `test_staff_…`, `test_accountant_scope_is_configurable_per_membership` |
| Org-wide owner sees all authorized branches | org-wide grant | `test_owner_with_org_wide_access_…` |
| Users cannot change their own branch/role | `memberships` writable only by org-wide `user.manage` | `test_user_cannot_grant_themselves_access_to_other_branches`, `test_privilege_escalation_to_owner_is_rejected` |
| Unauthenticated = nothing | empty identity ⇒ every policy false | `test_unauthenticated_context_sees_nothing[…]` (all 8 tables), `…cannot_write` |
| No cross-request leakage | transaction-local settings | `test_identity_does_not_leak_across_pooled_connections` |
| No deletes | no privilege + RESTRICT FKs | `test_app_role_cannot_delete_even_as_owner[…]` |
| Audit tamper-proof | privileges + triggers | `test_audit_log_is_append_only` |
| API layer | 401/403 matrix, header validation | `tests/test_api.py` |

## 6. Authentication and session handling

- Supabase Auth is the only credential store. SalonOS stores **no passwords and implements no password logic**.
- The backend independently verifies every token; it never trusts the frontend's view of the user.
- Frontend uses `supabase-js` with the **publishable** key, PKCE flow, auto-refresh. The browser SDK keeps the session in browser storage. This is the standard SPA trade-off: tokens are readable by injected script, so XSS prevention (no `dangerouslySetInnerHTML`, React escaping, strict CSP at the hosting layer) matters; a cookie-based server-side session (BFF) would be a later hardening option.
- On `401 token_expired` the client refreshes once and retries; if that fails the user is signed out.

## 7. Secrets

- Real values only in git-ignored `backend/.env` / `frontend/.env.local`. `.env.example` files contain placeholders.
- The Supabase **secret key** and the **database password** are server-side only; the frontend build is scanned in CI for secret markers.
- `scripts/check_secrets.py` runs locally and in CI over everything git would include.
- **Credentials that were pasted into a chat/ticket must be treated as compromised and rotated** before use (see [SUPABASE_SETUP.md](../development/SUPABASE_SETUP.md) §2). Phase 2 did not use them.
- Audit metadata and logs pass through `redact()` (keys such as password/token/secret/authorization and token-shaped strings).

## 8. Audit logging

Captured today: first-time profile creation, branch creation (API), organization/branch/membership changes made through the operator CLI. Each entry records actor, organization, branch, action, resource, timestamp and redacted metadata. The table is append-only for everyone. The same `record_audit_event` service is the hook for billing, inventory, payroll, appointment, customer-record and permission-change events in later phases.

## 9. Known limitations and open items (honest list)

| # | Limitation | Impact / plan |
|---|---|---|
| 1 | **Supabase connectivity not yet verified** — blocked until the exposed credentials are rotated | Migrations and RLS were verified on PostgreSQL 16 (embedded and CI container) **and on a Supabase-shaped database** (non-superuser owner; `auth`/`storage`/`public` proven unchanged), not on the hosted project. Procedure: `development/INTEGRATION_ACCEPTANCE.md` |
| 2 | Hosted Supabase specifics (`postgres` role privileges for `CREATE ROLE`/`GRANT`, pooler mode) are untested here | First hosted migration may need a small adjustment; `SUPABASE_SETUP.md` lists what to check |
| 3 | The helper functions are `SECURITY DEFINER` and rely on the migration owner bypassing RLS (true for `postgres`/superuser). On an owner without `BYPASSRLS`, FORCE RLS would make them recurse | Documented requirement; migration test environment mirrors it |
| 4 | If an attacker achieves arbitrary SQL execution inside a request transaction they could call `set_config('app.auth_user_id', …)` | Requires SQL injection; mitigated by SQLAlchemy parameterization and no raw SQL from user input. Defence: keep it that way; review any `text()` use |
| 5 | MFA is not enforced for privileged roles yet | Supabase supports TOTP; enforcement proposed for Phase 13 hardening (earlier if the owner prefers) |
| 6 | No API rate limiting / WAF / CSP yet | Production hosting layer; track before go-live |
| 7 | Audit covers writes implemented so far, not reads | Read-auditing of sensitive customer data to be decided with the privacy requirements |
| 8 | Membership management API and UI do not exist yet (CLI only) | proposed with Phase 3 staff management (needs approval) |
| 9 | Role/permission definitions are global (not per-organization editable) | Per-organization custom bundles can be added without breaking the model |
| 10 | Frontend bundle ~0.8 MB (no code splitting yet) | Performance work later |
| 11 | **Attendance presence is not verified** (no location, no device binding); a punch proves only that the login pressed a button | Location enforcement is a postponed, separately approved enhancement; see `development/ATTENDANCE_SETUP.md` |
| 12 | Double-booking protection is an application advisory lock, not a database constraint; staff `appointment.progress` is own-row only through RLS row selection (column grants are per table) | See `architecture/PHASE4_DESIGN.md` §7 |
| 13 | A customer session can read stylists' busy **time ranges**, schedule rows and approved-leave **dates** through the availability helpers (needed to show slots); no personal data is in them. Direct SQL access is not available to customers, only the API | Accepted for Phase 5; revisit if customer-visible availability is exposed more widely |
| 14 | The sign-in token does not assert e-mail verification, so account linking always needs staff review; hosted sign-up confirmation settings are unverified | Verify after credential rotation |
| 15 | **No browser end-to-end tests**; consent wording, retention and deletion policy are unresolved (P5-03) | `development/CUSTOMER_PRIVACY_WORKFLOW.md`, `PHASE5_TESTING.md` |

## Phase 7 — inventory
Eighteen tables with RLS enabled and forced, branch-scoped policies (`has_permission(org, branch, …)`), no DELETE/TRUNCATE, and no UPDATE on the ledger, receipt lines or consumption lines (a trigger refuses it even for the table owner). `stock_levels` and `unit_conversions` cannot be written by the application role; the aggregate is maintained only by the ledger trigger (row-locking upsert, so concurrent changes serialise). Insert policies tie each movement type to its right and require the writer to be the actor; a forged actor or another branch is refused by the database. Transfers are visible to both branches' authorized users and nobody else; the sending manager can name a destination through a narrow definer function without reading the destination branch. Retail posting uses narrow definer functions so a biller who cannot read the product catalogue can still sell and post, and a stylist/receptionist gains no inventory right. No AI or automated component writes to inventory: every change is a person's request, idempotent and audited (`stock.*`, `purchase_order.*`, `transfer.*`, `consumption.*`, `inventory.*`). Uploaded stock sheets are parsed in memory (≤ 5 MB), never written to disk, and only the validated rows and report are kept. Details and tests: `PHASE7_DESIGN.md`, `test_inventory_security.py`, `test_phase7_rls.py`.

## Role rework stage S-1: membership hardening (migration `0007_access_hardening`)
Hardening only: no role, permission bundle, workspace or business workflow changed (proposal: `development/ROLE_REWORK_PROPOSAL.md`; evidence: `ROLE_REWORK_S1_TEST_REPORT.md` and `ROLE_REWORK_S1_FINAL_REVIEW.md`).

* **Membership guard rails** (`trg_memberships_guard`, a database trigger, so they hold for every code path that reaches the restricted role). For an application caller it refuses: changing your own role, branch or status (and granting yourself access, except customer self-enrolment); removing, suspending or demoting the **last active owner** (serialised by an advisory lock so two owners cannot remove each other concurrently); granting the owner role unless you are an owner; creating organization-wide access without holding an organization-wide membership; and granting a permission you do not hold at the target scope (the four self-service rights `appointment.request`, `attendance.punch`, `leave.request`, `privacy.request` are excluded). Owners are the apex and are not limited by the ceiling. **The restricted role can never change memberships without an identity.**
* **Operators** (operator CLI, migrations, emergency SQL: no application identity and not the restricted role) keep bootstrap and recovery: any role to anybody, extra roles, ordinary changes. **One safety still applies to them:** the last active owner cannot be removed, suspended or demoted, so adding a replacement owner comes first; to orphan an organization on purpose an operator must set the transaction-local `salonos.allow_last_owner_removal = 'on'` (ignored for application callers). Operator changes are audited with no actor and the PostgreSQL login that made them. The only CLI command that writes memberships is `grant-role` (insert only); there is no CLI command to suspend, revoke or change a membership.
* **Database-level access audit** (`trg_memberships_audit`): every membership grant, role change, scope change, suspension, reactivation and revocation writes immutable `access.*` audit rows with the actor, the target, the organization, before/after values and `db_user` (the PostgreSQL login, verified by PostgreSQL). A failed or rolled-back change leaves no row. `trg_audit_logs_access_guard` (a SECURITY INVOKER trigger that checks the role executing the INSERT) stops the restricted role from inserting `access.*` rows by any route, including from a trigger or function the caller created themselves.
* **What the audit actor can and cannot prove:** the actor is computed in the database from the transaction-local identity the backend sets after verifying the JWT. **PostgreSQL does not stop the restricted role from changing that setting, so the database does not independently verify who a caller is** (known limitation 4 above): code running inside a request could act as another profile and the audit row would name that profile. The `db_user` field shows only the connection pool's login. Tests assert this limitation explicitly (`test_access_audit_identity.py`, section C) so a future hardening has to change them knowingly.
* **Own-record checks**: `is_own_staff` / `is_own_customer` and the own-row branch of `customers_select` require an **active membership that carries the self-service right** of that record (staff: `attendance.punch`, `leave.request` or `appointment.progress`; customer: `appointment.request`), in an active organization with an active profile. Permission-based like the API, so roles stay data and a manager or owner who is also a stylist needs no second membership (question RR-01, resolved).
* **`GET /portal-admin/settings`** now needs `organization.manage` or `customer.link` (it was open to any member). The database policy `organization_portal_settings_select` stays `is_org_member`: the customer booking flow reads the slot length through it under the customer's own identity, so tightening it would break the portal.
* **Route authorization registry** (`backend/tests/authz/route_registry.json`, `tests/authz_registry.py`, `tests/test_authz_registry.py`): every route is classified (action, enforcement, permission, level); a new unclassified route, a removed or changed guard, or a changed role bundle fails the build. Public, self-service and any-member routes are an explicit, short list of documented exceptions.
* Residual points are listed in `ROLE_REWORK_S1_FINAL_REVIEW.md` (section "Remaining limitations").

## Role & access management (migration `0008_role_access_management`)
Builds on S-1 (unchanged). Decisions D-01 to D-17 were fixed by the owner's master assignment; evidence is in `development/ROLE_REWORK_FINAL_DELIVERY_REPORT.md`.
* **Business roles** (Owner, Manager, Staff, Customer; HR and Accountant were added in 0015 as technical add-ons on a Staff membership, see "Role consolidation"). The stored key `branch_manager` is shown as "Manager". Receptionist and Accountant are retired by flag; existing memberships keep working until the owner migrates them with the owner-confirmed legacy tooling (dry run, per-person confirmation, old access revoked not deleted). Application callers cannot assign a retired role (database-enforced); only the operator CLI/SQL can.
* **Delegation:** a technical role `delegate_staff_admin` granted only by an Owner, branch-scoped, carrying Staff administration only. A delegate can add/suspend/reactivate/revoke Staff access and manage staff records in the branches they administer. The database refuses a delegate any touch of Manager, Owner or delegation memberships, any other branch, and their own access.
* **Customer visibility (D-07):** the directory is branch-limited through `customer_branch_links`. The only cross-branch path is an exact phone/e-mail lookup that returns first name, last initial, last phone digits and an "in my branches" flag; linking requires the exact details again.
* **Access history** (`access.*` rows) is Owner-only in the database. Report views (billing summary, inventory reports) are written to the audit log as `report.viewed`.
* **Staff contact details:** returned to Owners and to Managers/delegates for staff in their own branches; hidden otherwise (API-level masking; the database returns the columns to any `staff.read` holder, see limitations).
* **Branch settings and privacy** stay Owner-only. No customer invoice portal. Manager keeps financial permissions (D-04) EXCEPT the three overrides, which migration 0014 moved to the Owner (T-96): the discount and refund limits now bind Managers and Staff.
* **Delegation lifecycle (migration 0009):** the delegation role carries exactly `user.manage_staff` and `user.read`. A delegation is valid only while the same person's Manager membership in the same branch is active, and this is enforced by database triggers, not by the screens or one endpoint: parent suspended, so the delegation is suspended in the same transaction (no committed state lets a suspended parent authorize a delegated action; a statement already running when the change commits can still finish); parent reactivated, so only a delegation the parent suspended returns (a delegation suspended on its own or revoked stays as it is); parent revoked or its role/branch/person changed, so every dependent delegation is revoked. A delegation cannot be created or reactivated without an active parent, cannot be moved to another person, branch or organization, and is never organization-wide. The cascaded changes pass through the S-1 guard and audit triggers (`access.*` rows, immutable). Deliberate Owner actions are unchanged: an Owner may grant the delegation again onto an active Manager (the revoked row is reused and audited), and "Reactivate all access" for a person reactivates everything suspended, including a delegation that was suspended on its own. Rows an unfixed 0008 database already held are corrected by the 0009 backfill.

## Role consolidation: technical permission add-ons (migration `0014_role_addons`)
* **Three business roles** (Owner, Manager, Staff) plus the separate Customer portal account. `front_desk`, `receptionist` and `accountant` are retired from new assignment (`is_assignable = false`); existing memberships, role rows, permissions and history are kept. Accountant is never converted.
* **Add-ons** are role rows with `roles.addon_base_role` set (`addon_billing_desk`, `addon_booking_desk` on Staff; `addon_financial_reports` on Manager). They use the existing resolution (`has_permission`, RLS), so **no policy or permission function changed**. Database rules (`guard_addon_membership`, `cascade_addon_lifecycle`, the extended `guard_membership_change`): branch-scoped only; an ACTIVE base membership at the SAME branch is required to create or reactivate one; an add-on cannot be moved to another person, branch or role; only an Owner can assign one (it is not delegate-grantable); base suspended or reactivated or revoked is followed in the same transaction; a delegate who suspends a Staff member suspends the add-ons through the cascade but can never touch one directly (the let-through needs trigger depth above 1, an add-on row, a status-only change and a matching base state). Every change lands in the immutable `access.*` audit.
* **Limits:** `discount.override`, `refund.override` and `invoice.price_override` are Owner-only. The discount and refund limits apply to every Manager and every Staff member with billing access; with no configured limit a non-Owner cannot go past it.
* **Manager financial reports** are an Owner-granted add-on through a two-step rollout: nothing is removed by the migration; the operator command `manager-reports-apply --confirm` removes the four reporting permissions from the Manager bundle only after every active Manager branch membership holds the add-on, and `manager-reports-restore --confirm` reverses it.
* Tests: `test_role_addons_migration.py`, `test_role_addons.py`, the extended `test_legacy_cli.py` and `test_access_api.py`, the authz golden files (bundles for the three add-ons are pinned).
* **HR and Accountant (migration 0015, T-101..T-105):** two more add-ons on a Staff base with the same database lifecycle; the full per-profile matrix is `docs/requirements/ROLE_PERMISSION_MATRIX.md` and is executed by `test_role_profiles.py` (database-level `has_permission`, which row-level security also uses, so the API and RLS cannot disagree). Neither profile holds any write permission over customer billing, refunds, approvals, complaints or inventory, any user administration, or any access outside its branch.
* **Limitations:** the database actor identity is still set by the backend (PostgreSQL does not verify it); suspending access blocks the next request but cannot end an already issued token (needs the identity provider); no invitation mechanism (lookup finds accounts that already signed in); operator raw SQL can still assign retired roles; staff-record suspension is separate from login suspension.
* **Lookup abuse protection (acceptance audit):** the exact customer lookup, the "link by exact details" call and the account lookup are limited to 20 per person per 10 minutes (HTTP 429 with `Retry-After`); refusals for people who may not look up consume nothing. The counters are in the memory of one API process (N workers allow N times as many; a restart resets them), so a shared counter is the follow-up for a multi-worker deployment. Every lookup is also audited with a hash of the searched value (never the value). See `development/ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md`.

## Phase 8: payroll, advances, expenses (migrations `0010_payroll_expenses`, `0011_payroll_payments`)
* **Payroll payments (0011):** `payroll_payments` is organization- and branch-scoped with composite foreign keys and forced RLS: payroll readers see their branches, an employee sees only their own rows, other branches/organizations see nothing; INSERT needs `payroll.pay` at the branch and `recorded_by` = the caller; the app role cannot UPDATE or DELETE and a trigger refuses it for the owner role too. Database triggers refuse a payment above the remaining balance, a payment before finalization or on a line of another run/branch/employee, `PAID` while any balance is outstanding and a negative adjustment below what was paid. Finalized totals stay immutable.
* **Legacy paid runs (0011):** the `paid_before_payment_records` flag is written only by the migration (no UPDATE grant for the application role; a check ties it to PAID / PARTIALLY_PAID runs, and lines can only exist while a run is DRAFT, so a flagged run cannot be fabricated to skip payments). `payroll_line_legacy_paid(org, line)` is a SECURITY DEFINER helper that reveals the flag only for the caller's own line or to payroll readers of the branch.
* **Discount/refund limits (T-52):** the Receptionist (front desk) cannot independently approve a discount or refund while no limit of that kind is configured; managers (override rights) are unaffected.
* Salary data is never exposed through the staff directory: salary structures need `payroll.read` or `salary.manage` at the branch; employees see only their own FINALIZED/PAID payroll lines (`fin_own_staff` + `payroll.read_own`) and their own advances.
* State machines are database triggers with per-step permission checks (payroll, advances, expenses); finalized payroll lines cannot change (corrections are adjustments); advances can never be over-recovered or re-paid; expenses above the effective manager limit need `expense.approve_any`; self-approval is refused unless the organization allows it.
* The new branch-scoped role **Receptionist (front desk)** bills, takes payments, gives discounts and approves refunds within the (now branch-overridable) limits, and has no payroll, salary, advance, expense, settings, staff-administration or inventory rights. Legacy Receptionist/Accountant memberships were not converted.
* Financial actions are audited in `audit_logs` (salary created/closed/ended, payroll generated/regenerated/reviewed/approved/rejected/finalized/paid/adjusted, advance requested/approved/rejected/paid/cancelled/recovered, expense created/updated/submitted/approved/rejected/paid/cancelled, category changes, settings and branch-settings changes with before/after).

## Phase 9: complaints and reviews (migration `0012_complaints_reviews`)
* **Layers:** route guard, service check at the record's branch, forced RLS, column grants, database triggers (state machine, immutable fields, once-only edit), trigger-written history, audit log. Verified directly against the database as the restricted application role (`test_feedback_database.py`), not only through the API.
* **Customers:** own complaints and reviews only (`is_own_customer` + `complaint.read_own` / `review.read_own`); another customer's record answers 404; a customer can change nothing except reopening a resolved complaint (inside the window), replying to a complaint that waits for them, and editing (once, within 24 hours) or withdrawing their own review. They cannot set a moderation state, a priority, an assignee or a branch/organization (unknown fields are rejected; the trigger forces PENDING).
* **Internal notes** (`complaint_messages.visibility = 'internal'`) are filtered by RLS: readable by `complaint.manage` at the branch, by their author when the author holds `complaint.note`, never by the customer. Staff read the customer-visible thread of complaints they are involved in (`complaint.read_involved` + assignment or serving the appointment) and only the internal notes they wrote.
* **Branches and tenants:** every row carries `organization_id` with composite foreign keys; a Manager sees only their branches (a `branch_id` query parameter cannot widen it); cross-branch assignment is refused; other organizations get 403 on the routes and nothing through RLS. Customer names are returned only through `SECURITY DEFINER` helpers that check the caller's entitlement to that complaint or review.
* **Append-only:** messages, responses and both history tables refuse UPDATE and DELETE (grants and a trigger that also binds the table owner); history rows cannot be forged (no INSERT grant; written by triggers).
* **Public review link (T-10):** one configurable HTTPS link per organization with an optional branch override; the same for every customer; never derived from a rating; empty until the owner decides. Nothing is published outside SalonOS.
* **Privacy:** notifications and audit metadata never carry complaint or review text; complaint descriptions are not part of any analytics (Phase 10 will use counts only); nothing is deleted automatically and privacy requests keep their human-reviewed workflow.

## Phase 10: reports, staff performance and insights (migration `0013_reports`)
* **Two independent scope layers.** The service resolves the branches where the caller holds **every** permission the report needs; a requested branch list can only **narrow** that set and a branch outside it answers 403 (no hint about it). Forced row-level security on every source table then filters the rows again and does not trust the service. Management reports use **no** `SECURITY DEFINER`; they run as the restricted application role like every other request.
* **The one `SECURITY DEFINER` object** is `own_service_counts`: no staff-id parameter, own staff row and own branches only, four output columns, fixed `search_path`, executable by the application role only (tested at SQL level against the staff member's colleagues, a manager, the owner, a customer, an accountant and another organization).
* **Staff** never receive `invoice.read`, `appointment.read`, `attendance.read` or any money permission. Their personal page uses own-row RLS (appointments, attendance, leave, published reviews) plus the narrow helper, filters explicitly to their own staff id (so a manager's wider RLS cannot leak into it) and shows **no revenue, customer, other staff or pay**.
* **Privacy by construction.** Reports are aggregates: no customer name, phone or identifier, no review or complaint text, no payroll line or salary in any staff report or export. A staff rating average is suppressed below five reviews. Complaints involving staff and staff performance are `report.staff` (management) only. There is no ranking, leaderboard or score.
* **Exports** go through the same registry entry as the screen (same dataset, columns, permissions and scope), need the report's permissions **and** `report.export`, are rate-limited, and write `report.exported` (report, period, branches, format, row count; never data). Financial and staff report views write `report.viewed`. CSV text cells are protected against spreadsheet formula injection by one shared helper (`csv_safe`), which also fixes the existing expense export.
* **Insights** are deterministic rules over the same metric functions, **disabled until the Owner sets both thresholds**, with evidence on every result; no notification, no background action, no external service, no recommendation about anyone's employment.
* **Performance and RLS.** The row policy calls a helper function per row, which dominates report cost (measured: 25 ms without RLS against 1.4 s with it for one month's invoice aggregation over 30,000 invoices). Report queries add a plain UTC range on the indexed timestamp column, which the planner applies before the policy (the same query: 68 ms). Rewriting the existing policies for speed would change reviewed security and was **not** done (see the acceptance report).

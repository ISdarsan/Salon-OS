# Role, User and Permission Architecture Rework: Audit and Proposal

> **Status: PROPOSAL FOR OWNER REVIEW. Only stage S-1 (security hardening, Section 18) has been implemented, locally and uncommitted, awaiting your review. Stages S-0 and S-2 to S-6 are NOT implemented, and none of the owner decisions D-01 to D-17 has been taken.**
> Prepared 2026-11-18 from a read-only audit of the committed Phase 7 code (`b0d00b8`), a freshly migrated scratch database and the real route table. No application code, schema, migration, hosted service or data was changed. Detailed route data: [ROLE_REWORK_ENDPOINT_INVENTORY.md](ROLE_REWORK_ENDPOINT_INVENTORY.md).
> Legend used below: **F-nn** = finding, **D-nn** = owner decision needed, **S-n** = implementation stage.

---

## 1. Summary

**What you told us.** The salon has four kinds of people: **Owner, Manager, Staff, Customer**. Reception, cashier and accounting work are *responsibilities* the Manager carries out, not separate jobs.

**What we found.**

1. **The permission engine is sound and already role-agnostic.** Backend code never branches on "receptionist" or "accountant"; it only checks permissions, and the database independently enforces the same rules on every request. Revoked, suspended and deactivated people lose access on their next request. This is a good foundation: the rework is mostly *data and missing features*, not a rewrite.
2. **Receptionist and Accountant add nothing a Manager does not already have.** Every permission held by either is also held by the Manager (Receptionist: 21 of 21; Accountant: 13 of 13). Retiring them removes no capability from the people who do the work; it only removes two confusing, organisation-wide-capable roles.
3. **The biggest gap is not those two roles. It is that user management does not exist.** There is no API or screen to invite a manager, add a staff login, assign a branch, change a role, suspend a person, or see who changed what. Today access is granted only by an operator command-line tool. The permissions `user.manage` and `user.read` exist but are used only inside database policies; nothing calls them.
4. **Three safeguards are missing and must exist before anyone but the Owner can touch access:** a person can edit their *own* membership; the *last owner* can be removed; and nothing stops someone granting more than they themselves hold. Today only the Owner holds `user.manage`, so these are latent rather than exploitable, but delegating user management to Managers (which you asked for) makes them critical.
5. **Smaller findings:** membership changes are not audited by the database; one admin read is open to any member; customer records are visible organisation-wide to any branch manager; and the "own record" shortcuts (`is_own_staff`, `is_own_customer`) do not check that the membership is still active.
6. **Some previously recorded owner decisions conflict with your new description** (C-08, C-09, T-28, T-56 and part of T-65, Section 2.3). They must be superseded explicitly, not silently.

**What we propose** (details in Sections 7–13): keep the existing permission-bundle design; make **Owner, Manager (`branch_manager` key, labelled "Manager"), Staff, Customer** the only assignable business roles; retire (not delete) Receptionist and Accountant; add a real user-management feature with database-enforced guard rails; add one small, owner-controlled **delegation** mechanism for "scope explicitly granted by the owner"; and build an automated authorization test matrix so no future endpoint can ship without a decision.

**What we need from you:** the decisions in Section 16 (17 items; each has a safe default that changes nothing if you do not decide). **Nothing starts until you approve.**

---

## 2. The business model, captured as requirements

### 2.1 Roles as you described them

| Role | Scope | Core purpose |
|---|---|---|
| **Owner** | Whole organisation, all branches | Oversees everything: all branches, financials, inventory, settings, access, approvals, audit |
| **Manager** | **Only assigned branch(es)**, never automatically organisation-wide | Runs the salon day to day: customers, appointments, walk-ins, billing and payments, invoices, staff coordination, permitted inventory, branch reports |
| **Staff** | Assigned branch(es) and assignments | Does the assigned work: own schedule, appointments, attendance, leave, permitted service activities |
| **Customer** | Own account only | External user: own profile, own bookings and history, privacy requests |

**Principle:** *roles* answer "who is this person to the salon"; *responsibilities* ("receptionist work", "cashier work") are things a Manager does and are represented by **permissions**, never by job-title roles.

### 2.2 Requirements derived from your brief

| ID | Requirement |
|---|---|
| R-1 | Exactly four assignable business roles. |
| R-2 | A Manager never gets organisation-wide access by default; multi-branch managers get exactly the branches assigned. |
| R-3 | Authorization is enforced in the backend **and** the database; hiding in the UI is never the boundary. |
| R-4 | Customers reach only their own records; Staff and Managers cannot escalate. |
| R-5 | Nobody can change their own role or permissions; nobody can grant more than they hold. |
| R-6 | Owner-level and sensitive actions are auditable; access history is reviewable. |
| R-7 | Deactivated or revoked users lose access immediately. |
| R-8 | The Owner can invite managers, add staff, assign branches, change roles, activate/deactivate, and review access history. |
| R-9 | A Manager manages users/staff **only** within a scope the Owner explicitly granted. |
| R-10 | Existing customers, staff, appointments, invoices, payments, inventory history and audit records are preserved. |
| R-11 | Additive migration: no historical migration is rewritten; no record is deleted. |
| R-12 | Business policies the Owner has not decided stay undecided (no invented rules). |

### 2.3 Conflicts with previously recorded owner decisions

Your new description supersedes these entries in `OWNER_DECISIONS.md` / `OPEN_QUESTIONS.md`. **We will not edit them until you confirm (D-01).**

| Recorded | What it said | Effect of the new model |
|---|---|---|
| E-03, Q-ROLE-1/2/3 | Accountant scope and a front-desk role were open | **Answered**: no Accountant or Receptionist job exists; Manager does the work |
| C-08 (P6-01) | Receptionist handles billing and payments | Manager does |
| C-09 (P6-02) | Accountant sees assigned branches only | Moot; financial viewing becomes Owner (all) and Manager (own branch) |
| T-28 | Receptionist is a role defined as data | Role retired |
| T-56 | Receptionists are **not** given invoice cancellation, price override, limit override, GST configuration, collection report, cash count | These are rights the **Manager already holds**; because the Manager now does front-desk work, **D-04** asks whether that is still what you want |
| T-65 | Accountant has inventory `read` + `report` | Moot; both are held by Owner and Manager |
| C-13 | Receptionist may give discounts and approve refunds, no limits | Manager already holds these; limits remain unset (P6-06) |

---

## 3. Current role architecture (as built)

### 3.1 Roles in the database

Roles are rows in `salonos.roles`; the application can only **read** them (the application database role has `SELECT` only on `roles`, `permissions` and `role_permissions`). Changing what a role means therefore requires a migration or operator action, not an in-app edit.

| Role key | Org-wide allowed | Branch-scoped allowed | Permissions held | Intended meaning today |
|---|---|---|---|---|
| `owner` | yes | **no** | 60 | Central owner, whole organisation |
| `branch_manager` | **no** | yes | 46 | Runs one or more assigned branches |
| `receptionist` | **yes** | yes | 21 | Front desk (added in Phase 4 as configurable data) |
| `accountant` | **yes** | yes | 13 | Finance access; scope set per membership |
| `staff` | no | yes | 9 | Salon staff in assigned branches |
| `customer` | yes | no | 6 | Salon customer (own data only) |

### 3.2 How a person gets access (the membership model)

* A **user profile** is created automatically the first time a verified identity signs in (identity comes from the sign-in provider; the application stores no passwords).
* A **membership** links *profile + role + optional branch* (`memberships`: `organization_id`, `branch_id` nullable, `user_id`, `role_id`, `status` ∈ active/suspended/revoked). `branch_id` empty means organisation-wide; otherwise the role applies to that one branch only.
* One person can hold several memberships (for example Manager at Branch A **and** Branch B = two rows; an employee who is also a customer = two roles). Uniqueness is enforced per scope.
* A database trigger (`check_membership_scope`) refuses a membership whose scope the role does not allow (a Manager cannot be organisation-wide).
* **Staff records** (`staff_members`) are separate from logins: a staff member may have no login; `user_profile_id` links the two when one exists.
* **Customers** are `customers` rows, optionally linked to a login (`user_profile_id`), with an organisation-wide `customer` membership created by self-enrolment (only if the Owner enabled it, and only with the salon code). Linking that login to an *existing* customer record is a separate step that staff review and approve.

**Who can create memberships today:** (1) the operator command-line tool `python -m app.cli grant-role` (bypasses row-level security and writes an audit row `membership.granted`); (2) customer self-enrolment through a database function. **No HTTP endpoint and no screen creates, changes or revokes access.**

### 3.3 Frontend

* **Business navigation is permission-driven** (`config/navigation.ts` items carry a `permission`), which is the right design.
* **Role-keyed parts:** `lib/permissions.ts` (`ROLE_KEYS`, `PORTAL_PATHS`, landing priority), `routes/routeObjects.tsx` (one workspace route per role, `RequireRole`), the navigation items for the role workspaces (`/branch`, `/reception`, `/accountant`, `/owner`, `/staff`), and a few labels.
* There is **no user-administration screen**, **no audit-log screen** and **no access-history view**.

---

## 4. Current permission architecture

### 4.1 Where authorization is enforced (four independent layers)

1. **Route guard** (`require_org_permission`, `require_branch_permission`, `require_any_org_permission[_of]`, `require_org_member`).
2. **Service layer** (`require(...)`, `_need(...)`, `ctx.has_permission(...)`) for branch-aware and conditional rules.
3. **PostgreSQL row-level security**: all 66 tables have RLS enabled **and forced**; every request runs as the restricted `salonos_app` role with a transaction-local identity; policies call `has_permission(org, branch, permission)`, which requires an **active** profile, an **active** membership and an **active** organisation on every call.
4. **Database triggers** for rules that must hold regardless of the caller (ledger immutability, payment guards, appointment status guards, membership scope).

### 4.2 The 64 permissions (by area)

appointments (8) · attendance (3) · audit (1) · billing/payments/membership (15) · branch/organisation (4) · catalogue (2) · customer link (1) · inventory (12) · leave (4) · mapping (2) · notification (1) · privacy (3) · product (2) · schedule (2) · staff (2) · user (2).

### 4.3 What each role holds

Owner 60 (the four it lacks are customer/staff-only self-service rights: `appointment.request`, `attendance.punch`, `leave.request`, `privacy.request`) · Manager 46 · Receptionist 21 · Accountant 13 · Staff 9 · Customer 6.

**Set comparison (from the live role data):**

| Comparison | Result |
|---|---|
| Receptionist − Manager | **∅ (empty)**: the Manager already holds everything a Receptionist does |
| Accountant − Manager | **∅ (empty)**: the Manager already holds everything an Accountant does |
| Manager − Receptionist | 25 more (attendance read/correct, audit read, cash reconcile, discount/refund override, invoice cancel/price override, leave approve/read, schedule manage, `user.read`, all inventory operations, financial reports, membership manage, product/mapping read) |
| Owner − Manager | 14 owner-only: `billing.configure`, `branch.manage`, `catalogue.manage`, `inventory.configure`, `inventory.import.approve`, `inventory.supplier.manage`, `leave.manage`, `mapping.manage`, `organization.manage`, `privacy.manage`, `privacy.read`, `product.manage`, `staff.manage`, `user.manage` |
| Staff | `appointment.progress`, `attendance.punch`, `leave.request`, `branch/catalogue/mapping/product/notification/organization.read` |
| Customer | `appointment.request`, `privacy.request`, `branch/catalogue/notification/organization.read` |

### 4.4 Endpoint inventory in numbers

176 routes in 11 modules ([full table](ROLE_REWORK_ENDPOINT_INVENTORY.md)):

* **168** have a named permission; **136** of those are guarded directly in the route dependency and **32** are enforced only inside the service layer (the route itself requires only membership).
* **8** have no named permission: `/health`, `/ready` (public), `/me`, `/context`, `GET /me/staff` (own identity), `GET /leave-types` (any member, by design), `POST /portal/enroll` (self-enrolment), and **`GET /portal-admin/settings`** (see F-05).
* Routes passed by role today: Owner 150 · Manager 110 · Receptionist 51 · Accountant 42 · Staff 36 · Customer 45 (customers pass the read-only routes guarded by `branch.read`, `catalogue.read`, `notification.read`, `organization.read` and their own portal routes).

---

## 5. Findings

Severity: **High** = blocks a stated requirement or is a privilege-escalation path once delegation exists · **Medium** · **Low**. "Evidence" is what we read or ran.

| ID | Severity | Finding | Evidence | Requirement |
|---|---|---|---|---|
| **F-01** | High | **No user-management feature.** No API or UI to invite, assign, change, suspend or review access; access changes need the operator CLI or SQL. | `user.manage`/`user.read` are referenced by no backend code (only by RLS policies on `memberships`); no frontend user admin; only `app/cli.py` and portal enrolment write memberships | R-8, R-9 |
| **F-02** | High (latent) | **No guard against self-editing or removing the last owner.** `memberships_update` lets any `user.manage` holder change the `role_id`, `branch_id` or `status` of *any* membership, including their own, and nothing prevents an organisation ending with no active owner. | RLS policy text; UPDATE privilege on `branch_id`, `role_id`, `status`; no trigger beyond scope check | R-5 |
| **F-03** | High (latent) | **No "grant ceiling".** Nothing stops someone granting a role or scope above their own authority. Safe today only because solely the Owner holds `user.manage`. | Same policies; no ceiling trigger | R-5, R-9 |
| **F-04** | Medium | **Access changes are not audited by the database.** Audit rows are written by application code; only the CLI writes `membership.granted`. Any future code path, or SQL, would change access silently. There is also no "access history" view. | `audit_logs` is append-only and immutable (good) but no trigger on `memberships` | R-6 |
| **F-05** | Low | **One admin read is open to any member.** `GET /portal-admin/settings` has no permission check; any member (including a customer) can read the owner's self-registration switch and slot length. The frontend uses it only on the staff admin page. 32 further routes enforce permissions only inside services, so the route signature does not show the rule. | Route table; `portalService.ts` use | R-3 |
| **F-06** | Medium | **Customer records are organisation-wide for every manager.** `customers_select` allows anyone holding `appointment.read` in *any* scope; a manager of Branch A sees all customers (including contact details and notes) even those who only visit Branch B. Appointments and invoices are correctly branch-scoped. | Policy text | R-2 (intent), D-07 |
| **F-07** | Low-Medium | **"Own record" shortcuts ignore membership status.** `is_own_staff` and `is_own_customer` check only that the row is active and linked to the caller; they do not check that the person still holds an active membership/profile. The API still refuses (it checks permissions), but the database layer alone would not. **To be confirmed by a test in Stage 1** (reading the functions, not yet exercised). | Function source | R-7 |
| **F-08** | Medium | **Roles that can be organisation-wide.** `receptionist` and `accountant` may hold organisation-wide memberships, i.e. every branch, contradicting your model. They also invite confusion about who does what. | `roles.allows_org_wide` | R-1, R-2 |
| **F-09** | Medium | **"Roles are editable data" is only true for operators.** The application cannot change role bundles; owners cannot adjust a role in-app. | `SELECT`-only grants on `roles`/`permissions`/`role_permissions` | R-8 |
| **F-10** | Medium | **Deactivation semantics are incomplete.** The application role cannot update `user_profiles.status`; "deactivate a user" can only act on memberships (per organisation). A revoked person's sign-in session also remains valid until the token expires (every business request is refused, but they can still call `/me`). Forcing a sign-out needs the identity provider's admin API (hosted Supabase), which is out of scope here. | Column grants; JWT verification | R-7 |
| **F-11** | Medium | **Hard-coded role names in the frontend** (`ROLE_KEYS`, `PORTAL_PATHS`, `RequireRole`, role navigation, 39 + 18 lines across ~12 files) and constants in `core/permissions.py`. Retiring roles needs a coordinated frontend change and redirects for old URLs. | grep | R-1 |
| **F-12** | Medium | **Delegation needs a mechanism that does not exist.** Today a manager holds exactly the role bundle; "scope explicitly granted by the owner" and "where permitted" have nowhere to live. | design | R-9 |
| **F-13** | Medium | **Several routes share one coarse permission across different risk levels.** For example `inventory.adjust` guards stock adjustments, movement reversals **and** manual retail posting; `POST /customers` accepts any one of four appointment permissions (including the customer's own `appointment.request`, which is how a customer registers themselves). Holding a permission therefore does not always mean one narrow action. | route table | Section 4 of brief |
| **F-14** | Low | **No automated guarantee that every route has an authorization decision.** There are strong per-phase security tests (matrices for billing and inventory; RLS tests per phase) but no test that fails when a *new* route ships without a classified permission. | tests inventory | R-3 |
| **F-15** | Info | **Test fixtures encode the old roles**: the `accountant` string appears in 26 backend test files (125 lines), `receptionist` in 10 (22 lines), plus 3 browser specs and the live-stack tool. Updating them is mechanical but sizeable. | grep | R-10 |

**S-1 status of the findings** (details in Section 18): **F-02, F-03** fixed at the database level; **F-04** fixed; **F-05** fixed (the 32 service-layer-only routes are now explicitly classified and verified by a test, F-14); **F-07** confirmed and fixed; **F-14** fixed. Not touched by S-1 (belong to later stages or to your decisions): F-01, F-06, F-08 to F-13, F-15.

**Not findings (verified good):** the audit log cannot be altered or forged (append-only, actor must equal the caller); every table has forced RLS; the application role cannot delete rows or write roles/permissions; `has_permission` re-checks active profile, membership and organisation on every call, so suspension takes effect on the very next request; tenants cannot cross (organisation is part of every check).

---

## 6. Complete action inventory

Every route is classified in the [endpoint appendix](ROLE_REWORK_ENDPOINT_INVENTORY.md) by method, action class, permission, level and which current roles pass. Action classes used throughout: **View · Create · Edit · Cancel/Delete · Approve/Execute · Reverse · Export/Report · Configure**.

---

## 7. Proposed role architecture

### 7.1 Business roles (assignable)

| Key (unchanged) | Label shown | Allowed scopes | Notes |
|---|---|---|---|
| `owner` | Owner | organisation-wide only | unchanged |
| `branch_manager` | **Manager** | **branch-scoped only** | unchanged scope rule; only the visible label changes (the key stays to avoid churn in data, tests and URLs: **D-03**) |
| `staff` | Staff | branch-scoped | unchanged |
| `customer` | Customer | organisation-wide, own-data only | unchanged; never an internal administrator |

### 7.2 Legacy roles: retired, not deleted

`receptionist` and `accountant` stay in the database with a new `is_assignable = false` flag (additive column). Existing memberships keep working until migrated; **new** assignments are refused by a trigger. No permission rows are deleted until nothing references them (Section 12).

### 7.3 Technical roles and identities

* **No extra business role is needed.**
* **Delegation roles** (a small, curated set of *technical* bundles, branch-scoped, assigned as an *additional* membership to a Manager by the Owner): the mechanism for "scope explicitly granted by the owner" (Section 7.5). Example: `delegate_staff_admin` = the rights to create/change/suspend **staff-role** logins and staff records in that branch.
* **Operator** (command-line, bypasses the application) stays for bootstrap and emergencies, never exposed over HTTP.
* **AI agent identity** (proposed in early docs, not built): unchanged and out of scope.

### 7.4 Multi-branch behaviour

| Person | Representation | Behaviour |
|---|---|---|
| Owner | one organisation-wide membership | all branches; explicit "All branches" view |
| Manager, one branch | one branch membership | branch is fixed; no switcher |
| **Manager, several branches** | **one membership per assigned branch** (already supported) | **switcher shows only assigned branches** plus **"All my branches"** for read-only combined views (lists, reports); every *action* (billing, stock movement, appointment) requires one specific branch (server-validated, never trusted from the UI). Transfers need rights at the branch being acted on (dispatch at source, receive at destination). |
| Staff | branch membership(s) + staff assignment | only assigned branches and own work |
| Customer | one organisation-wide `customer` membership linked to the customer record | own records only; never branch administration |
| Employee who is also a customer | two memberships | the roles never mix (existing principle) |

### 7.5 Delegation: how "granted by the owner" works (D-06)

| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Fixed bundles only** | Manager = one bundle, no extras | simplest | cannot express "this manager may add staff" |
| **B1. Delegation roles (recommended)** | Owner assigns a curated technical role as an **extra membership** at the branch | reuses the existing machinery; **no change to `has_permission`** (used by every policy, so the highest-risk function); auditable as membership rows; the grant-ceiling trigger covers it; UI shows it as a checkbox | adds a few role rows; keep the list short |
| B2. Per-user permission overrides | new table consulted by `has_permission` | very flexible | modifies the hottest, riskiest function; harder to reason about and test |

**Recommendation: B1**, starting with **one** pack (staff administration within the branch). Further packs only on your request.

---

## 8. Proposed permission matrix

**Symbols:** ● allowed organisation-wide · ○ allowed **only in assigned branch(es)** · ◐ own records or limited · – not allowed · ★ new capability (does not exist today) · ⚑ owner decision (**default = keep current behaviour**) · **Δ** differs from today.
Owner and Manager columns assume *Manager = today's `branch_manager` bundle* unless marked. Page access never implies every action on the page; each row is a separate right.

### 8.1 Organisation, branches and users

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| View organisation and branch details | View | ● | ○ | ○ (names) | ◐ branch list to book | as today |
| Edit organisation; create/edit branch; branch settings (timezone, geofence) | Create/Edit/Configure | ● | – | – | – | owner-only today; ⚑ D-14 (manager edits own-branch settings?) |
| Combined multi-branch view and reports | View/Report | ● | ○ "All my branches" **Δ** | – | – | read-only, only assigned branches |
| **View users and their access** | View ★ | ● | ○ people in own branch ⚑ D-05 | ◐ self | ◐ self | needs `user.read` (branch-aware) |
| **Invite / create a Manager login** | Create ★ | ● | – | – | – | never delegable |
| **Add a Staff login; assign branch** | Create ★ | ● | ○ **only if the Owner delegated** ⚑ D-05/D-06 | – | – | grant ceiling applies |
| **Change role or branch scope** | Edit ★ | ● (never self) | ○ staff only, delegated, never above own authority | – | – | database-enforced |
| **Suspend / reactivate / revoke access** | Edit/Cancel ★ | ● (never self; never the last owner) | ○ staff in own branch, delegated ⚑ | – | – | takes effect on next request |
| **Review access history** | View ★ | ● | ○ own branch ⚑ D-12 | – | – | membership changes audited by the database |
| Change **own** role or permissions | – | – | – | – | – | refused for everyone, including Owner |
| Toggle customer self-registration | Configure | ● | – | – | – | `organization.manage` |

### 8.2 Catalogue, products, mappings

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| View services and prices | View | ● | ● (org catalogue) | ● | ◐ published only | |
| Create/edit services, prices; branch price overrides | Create/Edit | ● | – ⚑ D-06 | – | – | T-24: a delegation pack could allow branch overrides |
| View product master, groups | View | ● | ● | ● | – | |
| Create/edit products and groups | Create/Edit | ● | – | – | – | `product.manage` |
| View service–product mappings | View | ● | ● | ● | – | |
| Create/edit/approve/archive mappings | Create/Edit/Approve | ● | – | – | – | `mapping.manage` |

### 8.3 Staff and workforce

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| View staff list | View | ● | ○ own branch | ◐ self | – | |
| See staff phone/email | View | ● | ⚑ D-13 | ◐ self | – | T-25 says contact details only for organisation-wide staff managers |
| Create/edit staff records, branches, skills, designations | Create/Edit | ● | ○ delegated ⚑ D-05 | – | – | `staff.manage` is organisation-wide today **Δ** needs branch-aware check |
| View schedules | View | ● | ○ | ◐ own | – | |
| Create/edit weekly schedules and overrides | Create/Edit/Cancel | ● | ○ | – | – | |
| Punch in/out (own) | Create | – | – | ◐ own | – | owner/manager attendance only if they also hold a staff membership |
| View attendance | View | ● | ○ | ◐ own | – | |
| Correct attendance | Edit | ● | ○ | – | – | |
| Request / cancel own leave | Create/Cancel | – | – | ◐ own | – | |
| Approve or decline leave | Approve | ● | ○ | – | – | |
| Manage leave types | Create/Edit | ● | – | – | – | |

### 8.4 Customers and appointments

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| Register / edit customers | Create/Edit | ● | ○ (creates an organisation-level record) | – | ◐ own profile | |
| View customer directory | View | ● | ⚑ **D-07**: today **all** customers of the organisation | ◐ customers they serve | ◐ own | F-06 |
| Create, edit, assign appointments; walk-ins | Create/Edit | ● | ○ | – | – | |
| Confirm / decline booking requests | Approve | ● | ○ | – | – | C-01 (receptionist *or manager* confirms) |
| Cancel an appointment | Cancel | ● | ○ | – | ◐ own, under cancellation rules | |
| Request / reschedule an appointment | Create | – | – | – | ◐ own | |
| Update service progress (start/complete) | Edit | ● | ○ | ◐ assigned to them | – | |
| View own appointments | View | – | – | ◐ assigned | ◐ own | |
| Internal appointment notes | Create/View | ● | ○ | ◐ assigned | – | never visible to customers |
| Decide customer-account link requests | Approve | ● | ○ | – | ◐ may request | `customer.link` |
| Submit and view **own** privacy requests / consents | Create/View | – | – | – | ◐ own | |
| Decide privacy requests; manage consent versions; portal settings | Approve/Configure | ● | – ⚑ D-16 | – | – | `privacy.manage`, `organization.manage` |

### 8.5 Billing and payments (Phase 6)

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| Create bill/invoice; add service and product lines | Create | ● | ○ | – | – | the former receptionist duty |
| Take payment (cash/UPI/card), partial and split | Create | ● | ○ | – | – | |
| Apply discount (within limit) | Create | ● | ○ | – | – | limits unset (P6-06) |
| Override discount/price/limits | Approve | ● | ○ ⚑ **D-04** | – | – | manager holds these today; receptionist did not (T-56) |
| Print / download invoice PDF | Export | ● | ○ | – | – | customers have no invoice view today ⚑ D-17 |
| Approve a refund | Approve | ● | ○ | – | – | C-13: rights granted, limits unset |
| Refund beyond limits; cancel an invoice | Approve/Cancel | ● | ○ ⚑ D-04 | – | – | |
| Issue a membership; revoke/manage | Create/Cancel | ● | ○ | – | – | |
| Daily collection summary; cash count (reconcile) | View/Approve | ● | ○ | – | – | |
| Billing settings (GST, numbering, limits) | Configure | ● | – | – | – | `billing.configure` |
| Financial reports | Report | ● all branches | ○ own branch | – | – | |

### 8.6 Inventory (Phase 7)

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| View stock, ledger, products | View | ● | ○ | – | – | |
| Edit inventory profile (category, retail price, expiry flag, minimum) | Edit | ● | ○ | – | – | `inventory.product.manage` |
| Create/edit suppliers | Create/Edit | ● | – ⚑ D-06/D-11 | – | – | `inventory.supplier.manage` |
| Create, place, cancel purchase orders | Create/Approve/Cancel | ● | ○ ⚑ D-11 | – | – | approval limits unset |
| Confirm goods received | Approve/Execute | ● | ○ | – | – | the only way purchases raise stock |
| Adjust stock, wastage, damage, expiry write-off | Create | ● | ○ ⚑ D-11 | – | – | threshold approval unset |
| Reverse a stock movement | Reverse | ● | ○ | – | – | compensating entry, never an edit |
| Confirm service usage; reverse a usage record | Approve/Reverse | ● | ○ | ⚑ **D-09** (staff *proposes*, manager confirms?) | – | brief once said staff enter usage; Phase 7 chose manager confirmation |
| Create / dispatch / receive / cancel transfers | Create/Execute/Cancel | ● | ○ at the branch concerned | – | – | |
| Preview a stock-sheet import | Create | ● | ○ | – | – | never changes stock |
| **Approve** an import | Approve | ● | – | – | – | `inventory.import.approve` |
| Post retail stock for an invoice manually | Execute | ● | ○ | – | – | |
| Movement report | Report/Export | ● | ○ | – | – | |
| Inventory policies (usage trigger, posting rule, tolerance, alerts, partial kits) | Configure | ● | – | – | – | all unset until you decide |

### 8.7 Audit and export

| Action | Class | Owner | Manager | Staff | Customer | Notes |
|---|---|---|---|---|---|---|
| View audit log | View | ● all | ○ own branch ⚑ D-12 | – | – | no audit screen exists yet ★ |
| Exports (invoice PDF, movement report, future reports) | Export | ● | ○ | – | – | export is its own class; every export should be audit-logged ⚑ D-15 |
| Export customer or staff lists | Export | ⚑ D-15 | ⚑ D-15 | – | ◐ own data | none exists today |

---

## 9. Database and row-level-security changes

All changes are **additive** and live in one new migration (`0007_…`), never editing 0001–0006.

| # | Change | Why | Finding |
|---|---|---|---|
| 9.1 | `roles` gains `is_assignable boolean default true`; migration sets it **false** for `receptionist` and `accountant` | retire without deleting | F-08 |
| 9.2 | `memberships` guard trigger (before insert/update): (a) a caller may not insert or change **their own** membership; (b) the **last active owner** cannot be suspended, revoked or demoted; (c) **grant ceiling**: every permission of the target role must be held by the caller at the target scope; a branch-scoped caller cannot create organisation-wide access; only an Owner may assign `owner` or `branch_manager`; (d) non-assignable roles cannot be newly assigned | privilege-escalation guard rails, enforced even if application code is bypassed | F-02, F-03 |
| 9.3 | Audit trigger on `memberships` (insert/update): writes immutable audit rows (granted, role changed, scope changed, suspended, reactivated, revoked) with the true actor | access history that cannot be skipped | F-04 |
| 9.4 | New permissions (additive): `user.manage_staff` (create/change/suspend **staff-role** logins in the caller's branches), `user.audit.read` (access history); `user.read` made branch-aware | delegated, scoped user management | F-01, F-12 |
| 9.5 | Delegation role(s), e.g. `delegate_staff_admin` (branch-scoped, `is_assignable` only by Owner) | owner-controlled scope | F-12 |
| 9.6 | `staff.manage` honoured at **branch scope** for staff in the caller's branches (function `can_access_staff` already exists for reads) | managers cannot touch other branches' staff | F-13 |
| 9.7 | Defence in depth: `is_own_staff` / `is_own_customer` also require an active profile and an **active membership** of the matching role | revoked people lose database-level own-row access too (verify first, F-07) | F-07 |
| 9.8 | Decision-dependent (D-07): restrict `customers_select` to customers linked to the caller's branches (needs a branch link such as first-visit or appointment history, because customers carry no branch today) | branch isolation of PII | F-06 |
| 9.9 | RLS test generators (Section 14) | continuous assurance | F-14 |

**Not changed:** `has_permission`, `has_permission_anywhere`, all existing policies except 9.7/9.8, every historical migration, every existing permission row.

## 10. Backend changes

| # | Change | Finding |
|---|---|---|
| 10.1 | **User-management API** (organisation-scoped): list users and access; invite/create login linkage; assign role and branches; change role; suspend/reactivate/revoke; access history. Every call records an audit entry and is subject to 9.2. | F-01 |
| 10.2 | Replace organisation-only `staff.manage` checks with a branch-aware check against the staff member's branches. | 9.6 |
| 10.3 | Give `GET /portal-admin/settings` an explicit permission. | F-05 |
| 10.4 | **Route registry test**: introspect the route table and fail when any route lacks a classified permission or when its roles differ from the approved matrix (Section 14). | F-14 |
| 10.5 | Make every guard visible at the route (move service-only checks into declarative dependencies where practical) so reviewers can see the rule from the signature. | F-05 |
| 10.6 | Remove `RECEPTIONIST`/`ACCOUNTANT` constants only after Stage 5 (nothing may reference them). | F-11 |
| 10.7 | Operator CLI: `retire-role` (dry-run first) and `migrate-memberships` with an explicit mapping (Section 12). | R-10 |
| 10.8 | Split coarse permissions only where a real risk difference exists (F-13), additively and only after you approve each split. | F-13 |

## 11. Frontend and navigation changes

| # | Change |
|---|---|
| 11.1 | New **Users & access** area (Owner; Manager only where delegated): list, invite, assign branches, change role, suspend/reactivate, access history. Buttons shown only when the server says the action is allowed; the server remains the boundary. |
| 11.2 | **Remove the `/reception` and `/accountant` workspaces**; permanent redirects to the Manager workspace so bookmarks keep working. Landing becomes: Owner → `/owner`, Manager → `/branch`, Staff → `/staff`, Customer → `/portal`. |
| 11.3 | Rename the visible label to "Manager"; relabel "Receptionist's bill" wording in the POS and booking screens to neutral language. |
| 11.4 | Branch switcher for multi-branch managers: assigned branches only + **All my branches** for read-only combined views. |
| 11.5 | An **Audit and access history** screen (read-only). |
| 11.6 | Navigation stays permission-driven; role-keyed items are removed. |
| 11.7 | Update the e2e specs and live-stack personas (Section 14). |

---

## 12. Migration and backward-compatibility plan

**Principles:** additive; reversible; dry-run first; nothing deleted; everything reported.

1. **Inspect first (read-only).** An operator runs a read-only query on the hosted development project (we have not, and will not, touch hosted systems): memberships by role and status, and audit rows referencing the two roles. (Query in Appendix A.) *We cannot see hosted data, so the number of existing Receptionist/Accountant memberships there is unknown.*
2. **Migration 0007** adds the flag, guards, audit trigger, new permissions and delegation role. It changes **no** existing membership and **no** existing permission.
3. **Mapping (needs D-02), then dry-run tooling:**

   | Existing | Proposed default | Why |
   |---|---|---|
   | Receptionist, branch-scoped | become **Manager** at the same branch | already a subset of Manager's permissions |
   | Receptionist, **organisation-wide** | **do not auto-convert**; the tool lists the branches and asks the Owner to choose which branches become Manager memberships | a Manager must never be organisation-wide by accident |
   | Accountant (any scope) | **do not auto-convert**; options: suspend, or convert to Manager at chosen branches, or leave suspended until the Owner decides | you said there is no accountant job; their data rights vary |

4. **Keep, never delete:** the old role rows (now non-assignable), their permission rows, all past memberships (status set to `revoked`, not removed, once replaced), all audit rows (they reference profile ids, not role names, so they stay valid).
5. **Compatibility window:** old role keys keep working in checks until the tool reports zero active memberships; only then may the constants and the frontend role workspaces be removed (Stage 5).
6. **What is preserved by construction:** customers, staff profiles, appointments, invoices, payments, inventory history and audit records live in tables the migration does not touch.
7. **Rollback:** the migration downgrade removes only what 0007 added; membership remaps are recorded so they can be reverted.

---

## 13. Security risks and mitigations

| Risk | Mitigation |
|---|---|
| Privilege escalation by a delegated Manager | database grant-ceiling trigger (9.2c); only the Owner can assign Owner/Manager roles; delegation roles Owner-assignable only; tests |
| Self-promotion or self-lockout | no self-edit trigger; last-owner protection |
| Insecure direct object references (swapping IDs across branches, tenants, customers) | RLS on every table keyed by organisation and branch; service re-checks; route registry test; IDOR test matrix (Section 14) |
| Cross-tenant leak | organisation in every policy; existing two-organisation fixtures extended |
| Manager sees another branch's data | branch-scoped permissions; "All my branches" limited to assigned branches; the customer directory question resolved by D-07 |
| Revoked user keeps access | `has_permission` checks active profile/membership/organisation every call; 9.7 closes the own-row shortcut; token lifetime noted (F-10) |
| New endpoint ships without authorization | route-registry test fails the build |
| Frontend-only hiding mistaken for security | every UI restriction has a matching server test that calls the endpoint directly |
| Audit gaps | database trigger audits all access changes; log stays immutable |
| Over-broad Manager rights now that the Manager is also front desk | explicit D-04, limits when you set them (P6-06), owner visibility through audit/reporting |
| Migration locks out real users | dry-run mapping, nothing deleted, compatibility window, rollback |
| Customer PII exposure | D-07; contact details only per D-13 |

## 14. Test strategy

Everything uses **synthetic data only**. Personas: Owner A, Manager A1, Manager A2, **Manager A1+A2 (multi-branch)**, Staff A1, Staff A2, Customer A, Customer B, **suspended Manager**, **revoked Staff**, **legacy Receptionist**, **legacy Accountant** (until retired), Owner B (other tenant), signed-in user with no membership.

| Layer | What | How |
|---|---|---|
| **Database RLS** | table × persona × operation matrix; cross-tenant and cross-branch reads and writes; deactivated/revoked/suspended personas; the new membership guards (self-edit, last owner, ceiling, org-wide from a branch caller); `is_own_*` with revoked membership; audit trigger completeness | generated from the catalog so new tables are covered automatically |
| **Backend API** | **every route × every persona** (176 routes) against the approved matrix; unauthorised calls must return 403/404, never data; privilege-escalation attempts; role changes taking effect on the next request; owner visibility; manager operational workflows; staff restrictions; customer portal isolation | expectations generated from the matrix document; **fails if a route is unclassified** |
| **Lifecycle** | invite → assign → change role → suspend → reactivate → revoke, checking access at each step and the audit trail | scripted |
| **Real browser** (live stack, real PostgreSQL, real backend) | per persona: navigation shows exactly the allowed items; deep-linking to a forbidden URL is refused; forbidden buttons absent **and** the server refuses when the call is forced; manager workflows (customer → appointment → bill → payment → invoice → print → stock use); multi-branch switcher; desktop and phone layouts; user-management screens | extends the existing `scripts/live_stack.py` and `e2e-live` suite |
| **Migration** | fresh install and upgrade from 0006 with legacy memberships present; dry-run mapping; downgrade and re-upgrade; data preserved | disposable local databases only |
| **Regression** | all existing suites must stay green (834 backend, 193 frontend, 10 stubbed browser, 53 live) | `check-all.ps1` |

## 15. Implementation stages (estimates are rough, for planning only)

| Stage | Content | Gate | Rough size |
|---|---|---|---|
| **S-0** | Record your decisions in the project docs (supersede C-08, C-09, T-28, T-56, T-65 where relevant) | your written approval | ½ day |
| **S-1** | **Hardening that does not change any role**: membership guard trigger, audit trigger, `is_own_*` fix (after test confirms F-07), explicit permission on the open read, route-registry test, **expected-matrix test of today's behaviour** | all tests green; no behaviour change for users | 3–4 days |
| **S-2** | Migration 0007: retirement flag, new permissions, delegation role, branch-aware `staff.manage` | migration + RLS tests | 2–3 days |
| **S-3** | User-management API with audit | API matrix | 4–5 days |
| **S-4** | Frontend: Users & access, audit/access-history screen, workspace consolidation and redirects, branch switcher, labels | browser tests per persona | 4–5 days |
| **S-5** | Membership migration tooling (dry-run, mapping), retire legacy roles, remove role constants, update fixtures and specs | zero active legacy memberships; all suites green | 3 days |
| **S-6** | Full verification: DB, API, lifecycle, live browser (desktop and phone), migration from 0006, local manual-test environment refresh | your acceptance | 3 days |

**Stage S-1 has been implemented locally and is awaiting your review** (see Section 18); no later stage has been started.

Overall: roughly **4–5 working weeks** of focused work if all decisions arrive up front. S-1 can proceed first and independently because it changes no one's access.

## 16. Owner decisions required

Each has a **default that changes nothing** if you do not decide.

| ID | Decision | Options / recommendation | If undecided |
|---|---|---|---|
| **D-01** | Confirm the four-role model and that Receptionist and Accountant are retired; allow us to supersede C-08, C-09, T-28, T-56 and the Accountant part of T-65 | **Confirm** | nothing is retired |
| **D-02** | What happens to existing Receptionist/Accountant memberships (Section 12.3) | Receptionist (branch) → Manager; organisation-wide Receptionists and all Accountants: Owner chooses per person | they keep working untouched |
| **D-03** | Keep the stored role key `branch_manager` and show the label "Manager" | **Yes** (least churn) | key unchanged, label unchanged |
| **D-04** | Manager financial controls, now that the Manager does front-desk work: invoice cancellation, price override, discount override, refund override, cash count | **Keep Manager rights** (as today) and add Owner-visible audit; set limits later (P6-06) | Manager keeps today's rights |
| **D-05** | May Managers manage users/staff? Which: only **Staff**-role logins and staff records, only in their own branch? Never Managers/Owners? | **Yes, only Staff, only own branch, only when the Owner delegates per Manager** | Managers cannot manage users |
| **D-06** | Delegation mechanism and which delegation packs exist | **B1 (delegation roles)**, one pack for staff administration; add others only on request | no delegation |
| **D-07** | Customer directory visibility for a Manager | (a) organisation-wide shared customers (today); (b) only customers who visited the Manager's branches (needs a change). Recommended: **decide by privacy preference** | stays organisation-wide |
| **D-08** | Multi-branch Manager behaviour (Section 7.4: per-branch memberships, "All my branches" for reading, one branch per action) | **Confirm** | as today (per-branch rows, no combined view) |
| **D-09** | Service usage: may **Staff** propose usage (Manager confirms), or is it Manager-only as built in Phase 7? | Recommend **Staff propose, Manager confirms**, if you want staff-entered usage | Manager-only |
| **D-10** | Deactivation: suspending all of a person's memberships in this organisation is "deactivate"; forcing sign-out needs the identity provider's admin tools (later, hosted) | **Confirm**; sign-out enforcement as a later hosted task | memberships only |
| **D-11** | Which actions need Owner **approval** (stock adjustments over a threshold, purchase orders, suppliers, large refunds, imports) and the thresholds | You set them; only import approval is Owner-only today | nothing needs approval except import |
| **D-12** | May a Manager see the audit log for their branch (it includes financial and access events)? | Recommend **yes for own branch**, Owner sees all | as today (yes, own branch, no screen) |
| **D-13** | May a Manager see staff phone and email (T-25 limits this to organisation-wide staff managers)? | Recommend **yes for own-branch staff** if Managers coordinate staff | as today |
| **D-14** | May a Manager edit own-branch settings (timezone, geofence)? | **No** (Owner only) | Owner only |
| **D-15** | Exports: who may export what (customer list, staff list, reports); should every export be logged | Owner all; Manager own branch; **log all** | no such exports exist |
| **D-16** | Privacy requests and consent versions: Owner only (as today) or also Managers? | **Owner only** (legal sensitivity) | Owner only |
| **D-17** | May customers see their own invoices and payment history in the portal? | Your call (brief says "view their own permitted history") | not available today |

## 17. What was and was not done

* **Done:** read-only inspection of code, a freshly migrated scratch database (deleted afterwards), the real route table, tests and docs; two new documents created.
* **Not done:** no application, schema or migration change; no change to any existing file; no commit, amend or push; nothing deployed; no hosted Supabase access; no real data; Phase 8 not started. The local manual-testing environment and the Git checkpoint `b0d00b8` were left untouched.
* **Could not verify:** what exists in the hosted development project (we do not connect to it); F-07 behaviour (confirmed by reading, to be proven by test in S-1); the exact number of customers visible across branches (reading the policy, not a data count).

---

## 18. Stage S-1 implementation record (local, uncommitted, awaiting your review)

You authorised **S-1 only**. Full evidence: [ROLE_REWORK_S1_TEST_REPORT.md](ROLE_REWORK_S1_TEST_REPORT.md).

**What was built** (migration `0007_access_hardening`, additive; nothing migrated; the six role keys, their permission bundles and every membership are unchanged):

| Item | Result |
|---|---|
| Membership guard rails | A database trigger, so it holds for any code path that reaches the restricted role. For application callers it refuses self-edits, removing/suspending/demoting the last active owner (serialised with an advisory lock; tested with two concurrent owners), granting the owner role unless you are an owner, creating organization-wide access without an organization-wide membership, and granting permissions you do not hold. The operator command line and emergency SQL (no application identity) are unaffected. |
| Membership audit | Immutable `access.*` rows written by the database with the real actor and before/after values; failed or rolled-back changes leave no row; application callers cannot insert `access.*` rows. |
| Own-record checks | `is_own_staff`, `is_own_customer` and the customers own-row policy now need an active membership that carries the record's self-service permission, the same permissions the API requires (finding F-07 reproduced first with 8 failing tests, then fixed; RR-01 resolved in the final review: no second `staff` membership is needed for a manager who is also a stylist). |
| `GET /portal-admin/settings` | Needs `organization.manage` or `customer.link`; customers, staff, accountants and strangers now receive 403. |
| Route authorization registry | All 176 routes classified and verified against the code; a new unclassified route, a changed guard or a changed role bundle fails the build. |
| Approved role matrix | Role bundles and the 176-route by 6-role matrix recorded for the CURRENT system. Compared with `HEAD` before the change: **identical for every role and route except `GET /portal-admin/settings`** (the intended fix). |

**Where S-1 deliberately differs from the proposal text:**

1. **Retired-role rule (proposal 9.2d) not implemented.** It needs the `is_assignable` flag, which belongs to S-2 (the retirement migration you excluded).
2. **"Only an Owner may assign `branch_manager`" not implemented as a separate rule.** The grant ceiling already stops anyone who does not hold the manager permissions; the explicit rule depends on decision D-05.
3. **"Branch-scoped user creating organization-wide access" was already refused by row-level security** (user administration needs an organization-wide grant). The guard adds a second, explicit layer; it was not an exploitable gap.
4. **Extra finding fixed:** `customers_select` carried the same own-row shortcut inline (a customer with a revoked membership could still read their own customer row); fixed together with the two functions.
5. **Owners are not limited by the grant ceiling** (they hold the apex role); the four self-service rights are excluded from the ceiling so a future delegated administrator can create staff and customer memberships.
6. **The operator path (no application identity, not the restricted role) keeps bootstrap and recovery** but is NOT exempt from last-owner protection (final review: add the replacement owner first, or set the explicit break-glass setting); it is audited with no actor and the PostgreSQL login. See `ROLE_REWORK_S1_FINAL_REVIEW.md`.

No owner decision was made or implied. The new question RR-01 (a person who is both Manager and stylist needs two memberships) is recorded in `OPEN_QUESTIONS.md`.

## Appendix A: read-only query for the operator (hosted development project, optional)

Run only by a person with authorised, read-only access; it changes nothing:

```sql
SELECT r.key AS role, m.status, (m.branch_id IS NULL) AS organisation_wide, count(*) AS memberships
FROM salonos.memberships m JOIN salonos.roles r ON r.id = m.role_id
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;
```

## Appendix B: source references

`backend/app/api/deps.py` (guards) · `backend/app/core/permissions.py`, `context.py` · `backend/app/services/auth_service.py` (identity → context) · `backend/app/cli.py` (operator grants) · migrations `0001`–`0006` (roles, permissions, policies, definer functions) · `frontend/src/lib/permissions.ts`, `config/navigation.ts`, `routes/routeObjects.tsx` · `docs/requirements/USER_ROLES_AND_PERMISSIONS.md`, `OWNER_DECISIONS.md`, `OPEN_QUESTIONS.md`.

## 19. Role & access management implementation record (local, uncommitted, awaiting your review)

The owner's master assignment fixed decisions D-01 to D-17 and authorised stages A to G in one pass. Nothing is committed, pushed or deployed; no hosted system was contacted. Full record: [ROLE_REWORK_FINAL_DELIVERY_REPORT.md](ROLE_REWORK_FINAL_DELIVERY_REPORT.md).

**Where the implementation matches the proposal:** four-role model with the stored key `branch_manager` shown as "Manager" (9.1); retirement by flag, nothing deleted, no automatic remap, owner-confirmed tooling (12); retired-role rule (9.2d, deferred in S-1) now enforced; delegation as a technical role granted by an Owner (6); branch-limited customers with exact-match lookup (7); Owner-only access history; branch switcher with "All my branches".

**Where it differs or goes beyond the proposal text:**
1. Routes grew from 176 to 194 (16 `/access/*`, 2 customer-directory routes). Registry and golden matrix regenerated; every other route classification is unchanged.
2. Manager keeps financial permissions (D-04); limits apply only to holders without override permissions, and this is documented rather than hidden.
3. Invitations are not implemented: the Add person flow finds accounts that already signed in. Sending invitations needs the identity provider's admin API (external dependency).
4. The suspension takes effect on the next API request; ending an already issued session needs the identity provider.

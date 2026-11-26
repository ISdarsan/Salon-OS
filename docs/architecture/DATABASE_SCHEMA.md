# Database Schema (Phases 2–3)

Status: Phase 2 tables by migration `0001_foundation`; Phase 3 tables by `0002_catalogue_staff_mapping` (section 6b); Phase 4 tables by `0003_scheduling_workforce` (section 6c); Phase 5 tables by `0004_customer_portal` (section 6d); Phase 6 tables by `0005_billing_payments` (section 6e); Phase 7 tables by `0006_inventory` (section 6f). Originally: implemented by migration `0001_foundation` and verified by automated tests (see [TESTING.md](../development/TESTING.md)).
This is the technical foundation only: tenancy, identity, access control and audit. No business tables (customers, appointments, billing, inventory, …) exist yet.

## 1. Conventions

| Topic | Convention |
|---|---|
| Schemas | Application tables in **`salonos`**; RLS helper functions in **`salonos_private`**; Alembic's version table in **`salonos_alembic`**. Nothing is created in `public` or in Supabase-managed schemas (`auth`, `storage`, …). |
| Primary keys | `uuid`, `DEFAULT gen_random_uuid()` |
| Timestamps | `timestamptz`; `created_at`/`updated_at` default `now()`; `updated_at` is maintained by a trigger (`salonos_private.set_updated_at`) |
| Status columns | `varchar` + `CHECK` constraint (not native enums, so values can evolve through migrations) |
| Naming | Deterministic constraint names (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`) defined in `app/db/base.py` |
| Deletion | **`ON DELETE RESTRICT`** everywhere except `role_permissions` (CASCADE). The application role has **no DELETE privilege**; records are retired through `status`. |
| Tenant keys | Immutable for the app role: column-level `UPDATE` grants exclude `organization_id`, `auth_user_id`, `user_id`, etc. |

## 2. Entity relationships

```
organizations 1───* branches
      │                 │
      │ 1               │ 1 (optional)
      *                 *
 memberships *───1 user_profiles          roles 1───* role_permissions *───1 permissions
      │  (composite FK: branch must        │
      │   belong to the same organization) └── memberships.role_id
      *
 audit_logs  (organization_id nullable, branch_id nullable, actor_user_id nullable)
```

## 3. Tables

### `salonos.organizations` — a tenant (one salon business)
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| name | varchar(200) | |
| slug | varchar(80) **unique** | `CHECK` lowercase-kebab `^[a-z0-9]+(-[a-z0-9]+)*$` |
| status | varchar(20) | `active` \| `suspended` \| `archived` (default `active`) |
| created_at, updated_at | timestamptz | |

### `salonos.branches`
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| organization_id | uuid FK → organizations, RESTRICT | |
| name | varchar(200) | **database-driven; never hard-coded** |
| branch_code | varchar(40) | **unique per organization** |
| address, city, state, country | varchar, nullable | |
| status | varchar(20) | `active` \| `inactive` \| `archived` |
| created_at, updated_at | timestamptz | |

Also `UNIQUE (organization_id, id)` so other tables can use a **composite foreign key** and can never reference a branch of a different organization. Index on `organization_id`.

### `salonos.user_profiles` — application profile of a Supabase identity
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| auth_user_id | uuid **unique** | the JWT `sub`. Deliberately **not** a FK to `auth.users` (keeps us independent of Supabase-managed tables) |
| full_name, email, phone | nullable | email is synchronized from the identity on sign-in |
| status | varchar(20) | `active` \| `suspended` \| `archived` |
| created_at, updated_at | timestamptz | |

No password column exists. Supabase Auth owns credentials.

### `salonos.permissions` / `salonos.roles` / `salonos.role_permissions` — reference data
- `permissions(id, key unique, description)`
- `roles(id, key unique, name, description, allows_org_wide, allows_branch_scoped, created_at, updated_at)` — `CHECK (allows_org_wide OR allows_branch_scoped)`
- `role_permissions(role_id, permission_id)` — composite PK, both FKs CASCADE

Seeded by the migration:

| Permission | Meaning |
|---|---|
| `organization.read` / `organization.manage` | view / edit the organization |
| `branch.read` / `branch.manage` | view / create & edit branches |
| `user.read` / `user.manage` | view users & memberships / grant & revoke |
| `audit.read` | view the audit log |

| Role | Scope allowed | Permissions |
|---|---|---|
| `owner` | organization-wide only | all seven |
| `branch_manager` | branch-scoped only | organization.read, branch.read, user.read, audit.read |
| `accountant` | either (configurable per membership) | organization.read, branch.read, audit.read |
| `staff` | branch-scoped only | organization.read, branch.read |
| `customer` | organization-wide only | organization.read, branch.read |

A future **Receptionist** (or any role) is just new rows in `roles` and `role_permissions`; no code change (proved by a test).

### `salonos.memberships` — who may do what, where
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| organization_id | uuid FK → organizations | |
| branch_id | uuid, **nullable** | `NULL` = organization-wide; otherwise limited to that branch |
| user_id | uuid FK → user_profiles | |
| role_id | uuid FK → roles | |
| status | varchar(20) | `active` \| `suspended` \| `revoked` |
| created_at, updated_at | timestamptz | |

Constraints and rules:
- Composite FK `(organization_id, branch_id) → branches(organization_id, id)` — the branch must belong to the organization (skipped when `branch_id` is NULL).
- Partial unique indexes: one org-wide membership per `(user, organization, role)`; one branch-scoped membership per `(user, organization, branch, role)`.
- Trigger `check_membership_scope`: a role only accepts the scope it declares (an owner can never be limited to a branch).
- A user may hold different roles in different organizations/branches.

### `salonos.audit_logs` — append-only
| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| occurred_at | timestamptz | |
| actor_user_id | uuid FK → user_profiles, nullable | NULL = system/admin action |
| organization_id | uuid FK, nullable | NULL = not tied to a tenant (e.g. first sign-in) |
| branch_id | uuid, nullable | composite FK with organization; `CHECK (branch_id IS NULL OR organization_id IS NOT NULL)` |
| action | varchar(100) | e.g. `branch.created`, `user.profile_created` |
| resource_type, resource_id | varchar | |
| metadata | jsonb | **redacted** before insert (passwords, tokens, keys never stored) |

Indexes: `(organization_id, occurred_at)`, `(actor_user_id)`, `(resource_type, resource_id)`.
Immutability: triggers reject `UPDATE`, `DELETE` and `TRUNCATE` even for the table owner; the application role additionally has no such privileges.

## 4. Privileges granted to the application role `salonos_app`

| Table | SELECT | INSERT | UPDATE (columns) | DELETE |
|---|---|---|---|---|
| organizations | ✅ (RLS) | — | `name`, `status` | — |
| branches | ✅ | ✅ | `name, address, city, state, country, status` | — |
| user_profiles | ✅ | ✅ | `full_name, email, phone` | — |
| memberships | ✅ | ✅ | `role_id, branch_id, status` | — |
| roles, permissions, role_permissions | ✅ | — | — | — |
| audit_logs | ✅ | ✅ | — | — |

Row access beyond these grants is decided by RLS policies; see [SECURITY_ARCHITECTURE.md](SECURITY_ARCHITECTURE.md).

## 5. Seed data

Only reference data: the 7 permissions, 5 roles and their 18 role-permission links. **No** organizations, branches, people, customers or staff are inserted by migrations. The first organization, branch and owner are created by an operator with `python -m app.cli` (see [SUPABASE_SETUP.md](../development/SUPABASE_SETUP.md)).

## 6b. Phase 3 tables (migration `0002_catalogue_staff_mapping`)

| Table | Purpose | Notable rules |
|---|---|---|
| `service_categories` | Menu sections | unique name per organization (non-archived) |
| `services` | Sellable services | `audience` women/men/all; unique name per audience; `duration_minutes` nullable (not guessed); status draft/active/inactive/archived |
| `service_variants` | Priced options (Short/Medium/Long, area, standard) | `numeric(12,2)` regular/member price (NULL = unknown); `member_available=false` = "NA"; unique label; one unlabeled standard variant |
| `branch_variant_overrides` | Per-branch availability/price | unique (branch, variant); NULL price = inherit |
| `staff_designations` | Owner-defined job titles | none seeded |
| `staff_members` | Employee records | optional unique link to a login per organization |
| `staff_branch_assignments` | Where staff work | one active primary branch per person |
| `staff_service_skills` | Services a person can perform | `is_active` instead of delete |
| `products` | Product master (consumable / retail) | units g/ml/piece/kit; unique identity (kind+brand+name+shade); unique barcode |
| `product_groups`, `product_group_members` | "Any of these products" (one unit) | `is_active` instead of delete |
| `service_product_mappings` | Consumption lines | target = product **xor** group; mode fixed/range/actual/excluded with null-safe CHECKs; `source_text` verbatim; draft → active needs `approved_at`/`approved_by` |

Every table: `organization_id`, composite tenant foreign keys, RLS enabled **and** forced, column-level UPDATE grants, no DELETE, `updated_at` trigger. New permission keys: `catalogue.*`, `staff.*`, `product.*`, `mapping.*` (read/manage). Design and decisions: [PHASE3_DESIGN.md](PHASE3_DESIGN.md).

## 6c. Phase 4 tables (migration `0003_scheduling_workforce`)

| Table | Purpose | Notable rules |
|---|---|---|
| `customers` | People who book or walk in | no login needed; optional `user_profile_id` (unique per organization) |
| `appointments` | Bookings | status PENDING/CONFIRMED/IN_PROGRESS/COMPLETED/CANCELLED/NO_SHOW (final states guarded by trigger); `ends_at` nullable (unknown duration); `requested_staff_id` = preference, `staff_id` = assignment; a stylist must be actively assigned to the branch (trigger) |
| `appointment_services` | Services on a booking | duration/buffer snapshot (NULL = unconfirmed); `is_active` instead of delete |
| `appointment_status_history` | Append-only trail | no UPDATE/DELETE privilege |
| `appointment_internal_notes` | Staff-only notes | separate table (customers can never read it); append-only |
| `staff_schedules` / `staff_schedule_breaks` | Weekly working hours per person per branch | ISO weekday 1–7; local times in the branch time zone; unique active (person, branch, weekday, effective_from) |
| `staff_schedule_overrides` | One-off day off / custom hours | one active per person, branch, date |
| `attendance_records` | Punch sessions | one open session per person (partial unique index); location columns reserved and always `not_collected`; self punch-out is the only self-update (trigger) |
| `attendance_corrections` | Audit of corrections | reason >= 3 chars, `before_state`/`after_state` JSONB; append-only |
| `leave_types` | Owner-defined types | nothing seeded; no entitlements |
| `leave_requests` | Requests and decisions | `decided_by <> requested_by`; REJECTED/CANCELLED final |
| `notifications` | In-app messages | `channel IN ('in_app')`; unique per recipient/appointment for reminders |

`branches` gains four nullable columns: `timezone`, `latitude`, `longitude`, `geofence_radius_m` (the last three are reserved for the postponed location enhancement and are not read anywhere). 18 permissions (`appointment.*`, `schedule.*`, `attendance.*`, `leave.*`, `notification.read`) and the `receptionist` role are inserted as reference data. Helper functions: `is_own_staff`, `is_own_customer`, `staff_serves_customer`, `appointment_perm`, `staff_assigned_to_branch`, `bookable_staff`, `staff_public_names`, `profiles_with_permission`, `profiles_for_staff_permission`, `can_check_availability`, `staff_busy_intervals`, `approved_leave_spans`. Details: [PHASE4_DESIGN.md](PHASE4_DESIGN.md).

## 6d. Phase 5 tables (migration `0004_customer_portal`)

| Table | Purpose | Notable rules |
|---|---|---|
| `organization_portal_settings` | Owner switches | `self_registration_enabled` default false; `slot_minutes` NULL (5–240); no row = defaults |
| `customer_link_requests` | A signed-in account asking to be linked | one pending per account (partial unique index); requester name/e-mail snapshot for reviewers; `decided_by <> profile_id`; approved ⇔ `customer_id` set; written only by definer functions |
| `customer_link_candidates` | Records the e-mail matched | readable by `customer.link` holders only |
| `consent_versions` | Owner-authored consent texts | unique (purpose, version); draft → published → retired (guard trigger); no UPDATE privilege on the text; nothing seeded |
| `customer_consents` | Decisions | append-only; own customer or `privacy.manage`; published versions only |
| `privacy_requests` | Access / deletion requests | transitions guarded by trigger; one open per kind per customer; customer may only withdraw while submitted |
| `privacy_request_events` | Request trail | append-only |

New permissions: `privacy.request` (customer), `privacy.read`, `privacy.manage` (owner), `customer.link` (owner, manager, receptionist). Helper functions: `portal_enroll`, `portal_open_link_request`, `portal_decide_link`, `portal_update_profile`, `portal_schedule_rows`, `portal_schedule_breaks`, `portal_schedule_overrides`; `can_check_availability` also accepts `appointment.request`. Privilege change: `UPDATE (user_profile_id)` on `customers` is revoked from the application role (a login is attached only by a reviewed link). Details: [PHASE5_DESIGN.md](PHASE5_DESIGN.md).

**Role add-ons (migration 0014):** `roles.addon_base_role` (nullable; the role key the same person must hold, active, at the same branch). Three add-on roles: `addon_billing_desk` and `addon_booking_desk` (base `staff`), `addon_financial_reports` (base `branch_manager`). Functions `salonos_private.addon_parent_active`, `guard_addon_membership`, `cascade_addon_lifecycle`; the `guard_membership_change` function is replaced by the 0008 body plus the cascade let-through. No new table (88 tables).

**HR and Accountant (migration 0015):** two further add-on roles on base `staff`, `addon_hr` and `addon_accountant`; no schema change beyond rows (88 tables).

## 6e. Phase 6 tables (migration `0005_billing_payments`)

| Table | Purpose | Notable rules |
|---|---|---|
| `billing_settings` | Org billing switches | `membership_fee` default 100.00 (confirmed); `membership_branch_scope` (`all_branches`/`issuing_branch`) and `membership_fee_tax` (`taxable`/`not_applied`) NULL = undecided, issuing cards blocked; `allow_outstanding_balance` default false; limits NULL; owner-only writes |
| `branch_tax_settings` | Per-branch GST details | `tax_rate_percent` NULL = not configured (invoices blocked); GSTIN 15-character check; owner-only writes |
| `invoice_counters` | Invoice number counter per branch | no table privilege; only `next_invoice_number()` |
| `invoices` | Issued invoices (with optional `client_feedback` / `client_source`) | `tax_treatment` (`inclusive`/`not_applied`; `not_applied` only for membership with rate 0 and tax 0); immutable (guard trigger); only issued → cancelled when net received is 0; money CHECKs; frozen tax rate; seller/customer snapshots; unique number per org; one issued invoice per appointment; idempotency key unique per org |
| `invoice_lines` | Invoice lines (`service`, `membership` or `product` rows; product rows have price basis `sale` and an optional `product_id`) | append-only; added only in the issuing transaction; header totals must equal line sums (deferred trigger); discount needs reason + actor + time |
| `payments` | Payment and refund **ledger** | no UPDATE/DELETE; refund needs a reason; payments ≤ total, refunds ≤ received (row-locking trigger); idempotency per row |
| `membership_cards` | Lifetime membership | no expiry column; one active card per customer (partial unique index); revoke only |
| `cash_reconciliations` | Counted vs expected cash per branch day | append-only; variance CHECK |

15 new permissions (see PHASE6_DESIGN §6); helper functions `next_invoice_number`, `profile_display_names`, `sellable_product` and five guard/check trigger functions. The `appointment_status_history` INSERT policy is replaced by a stricter one (the Phase 4 finding). Nothing is seeded: no GST rate, registration number, limit or counter. Details: [PHASE6_DESIGN.md](PHASE6_DESIGN.md).

## 6f. Phase 7 tables (migration `0006_inventory`)

| Table | Purpose | Notable rules |
|---|---|---|
| `unit_conversions` | Physical unit definitions | the only seeded rows (6): g, kg, ml, l, piece, kit; read-only |
| `inventory_settings` | Owner policy per organization | every value NULL until decided (usage trigger, retail posting rule, overuse tolerance, expiry alert days, partial kits) |
| `suppliers` | Supplier master | unique name per org (case/space-insensitive); status |
| `product_inventory_profiles` | 1:1 extension of the Phase 3 `products` | category, expiry tracking, default supplier, optional retail price (NULL = none) |
| `branch_stock_settings` | Branch availability + optional minimum stock | minimum NULL = never "low" |
| `stock_batches` | Batch/lot with optional expiry per branch+product | composite FK keeps movements on the same branch/product |
| `stock_movements` | **Append-only ledger** | signed base-unit quantity + entered qty/unit; type/sign/reason CHECKs; idempotency key + line (unique); reversal links (one per movement); no UPDATE/DELETE (privileges + trigger) |
| `stock_levels` | Aggregate per branch+product | written only by the ledger trigger; equals the ledger sum |
| `purchase_orders`, `purchase_order_lines` | Orders (draft/ordered/cancelled) | lines immutable; supplier + destination branch; entered and base quantity; optional unit cost |
| `goods_receipts`, `goods_receipt_lines` | Confirmed receipts | the only way a purchase raises stock; lines immutable and linked to their ledger row |
| `stock_transfers`, `stock_transfer_lines` | Branch transfers | source ≠ destination; requested/dispatched/received quantities; source batch identity copied |
| `service_consumptions`, `service_consumption_lines` | Human-confirmed service usage | one *confirmed* record per appointment service / invoice line (partial unique); guard trigger checks the target; lines immutable |
| `invoice_stock_postings` | Retail line → ledger row | `UNIQUE(invoice_line_id)`; reversal link |
| `inventory_import_batches` | Previewed stock-sheet imports | mapping, report, clean rows; approved ⇒ count date set |

12 new permissions (PHASE7_DESIGN §5). Five definer functions: `retail_products_for_sale`, `product_stock_info`, `inventory_profile_names`, `transfer_branches` (plus Phase 6's `sellable_product`). Nothing business-specific is seeded: no quantity, supplier, threshold, rule, cost or price. Details: [PHASE7_DESIGN.md](PHASE7_DESIGN.md).

## 6g. Role rework S-1 additions (migration `0007_access_hardening`)
No tables or columns. Functions in `salonos_private`: `guard_membership_change()`, `audit_membership_change()`, `guard_access_audit_insert()` (SECURITY INVOKER on purpose). Triggers: `trg_memberships_guard` (BEFORE INSERT/UPDATE on `memberships`), `trg_memberships_audit` (AFTER INSERT/UPDATE on `memberships`), `trg_audit_logs_access_guard` (BEFORE INSERT on `audit_logs`). New audit actions written by the database: `access.granted`, `access.role_changed`, `access.scope_changed`, `access.suspended`, `access.reactivated`, `access.revoked` (resource `membership`; metadata holds `target_user_id`, `role_before/after`, `branch_before/after`, `status_before/after`, `via` = `application` or `operator`, `db_user` = the PostgreSQL login). `is_own_staff`, `is_own_customer` and the policy `customers_select` now require an active membership carrying the record's self-service permission.

## 6h. Role & access management additions (migration `0008_role_access_management`)
* **Table `salonos.customer_branch_links`** (`customer_id`, `branch_id`, `organization_id`, `created_by`, `created_at`; unique per customer+branch; RLS enabled and forced; SELECT/INSERT for the app role, no UPDATE/DELETE). It records which branches a customer belongs to (D-07). Backfilled from existing appointments and invoices; written when a customer is created, booked, billed or associated through the exact-match flow.
* **Table `salonos.roles`** gains `is_assignable` (false = retired Receptionist/Accountant) and `grantable_by_delegate` (true only for `staff`). Retired roles are flagged, not deleted; their memberships and permission bundles are untouched.
* **Role `delegate_staff_admin`** (kind: technical delegation; not assignable through the normal role list; label "Staff administration") carrying **exactly two permissions: `user.manage_staff` and `user.read`** (it does NOT carry `staff.contact.read`; a delegated Manager sees staff contact details only through the Manager role's own `staff.contact.read`). **New permissions:** `user.manage_staff` (Owner and the delegation role) and `staff.contact.read` (Owner and Manager). Owner keeps everything (62 permissions); Manager gains `staff.contact.read` (47).
* **Functions** in `salonos_private`: `customer_in_my_branches(org, customer)`, `customer_lookup(org, phone, email)` (minimal exact-match result), `find_profile_by_email(org, email)` (user administrators only; no invitations are sent), plus branch-aware helpers for `user.manage_staff`. `guard_membership_change()` is extended (retired roles refused for application callers; non-owner actors may only touch memberships of delegate-grantable roles, in branches they administer). **Policies** changed: `customers_select`, appointments/invoices customer reads (branch-limited visibility), `audit_logs` (access history rows visible to Owners only), memberships (branch-aware for delegates), staff (unassigned staff visible to delegates for creation). Total tables: 67.
* Downgrade refuses to run when `delegate_staff_admin` memberships or `customer_branch_links` rows exist (nothing is silently destroyed).

## 6i. Delegation lifecycle (migration `0009_delegation_lifecycle`)
* **Column `salonos.memberships.suspended_by_parent boolean NOT NULL DEFAULT false`**: true only while a `delegate_staff_admin` membership is suspended *because its parent Manager membership is suspended*. Written by a trigger only (callers cannot set it: the restricted role has no column grant, and the guard trigger resets it on insert).
* **Functions** in `salonos_private`: `delegation_parent_active(org, user, branch)`, `guard_delegation_membership()` (BEFORE INSERT/UPDATE trigger `trg_memberships_lifecycle_guard`), `cascade_delegation_lifecycle()` (AFTER UPDATE trigger `trg_memberships_lifecycle_cascade`). Trigger names sort after the S-1 triggers on purpose, so the S-1 guard still decides first.
* **Rules.** The *parent* is the same person's ACTIVE `branch_manager` membership in the same organization and branch. A delegation is always limited to one branch; it cannot be created or reactivated without an active parent; it cannot be moved to another person, branch or role. Parent suspended: active delegations become suspended (marker set). Parent reactivated: only delegations suspended by the parent return to active. Parent revoked, or its role, branch or person changed: dependent delegations are revoked. The cascade runs in the same transaction as the parent change.
* **Composite foreign key** `fk_customer_branch_links_org_customer_composite` on `customer_branch_links (organization_id, customer_id) -> customers (organization_id, id)`, so a link can never mix organizations (the single-column key from 0008 stays).
* **Backfill on upgrade:** a delegation with no active parent is suspended (parent suspended) or revoked (no parent, or parent revoked). Downgrade drops the triggers, functions, key and column; delegations the parent had suspended stay suspended.

## 6j. Phase 8 tables (migrations `0010_payroll_expenses` and `0011_payroll_payments`)
`payroll_payments` (0011, the eleventh Phase 8 table): one append-only row per payment to one employee of one payroll run (`organization_id`, `branch_id`, `run_id`, `line_id`, `staff_id`, `amount > 0`, `payment_date`, `payment_method`, `payment_reference`, `recorded_by`, `created_at`); composite keys to the run, line, employee and branch; a unique payment reference per employee line; RLS enabled and forced. `payroll_runs.status` is `varchar(20)` with the states DRAFT, REVIEWED, APPROVED, FINALIZED, PARTIALLY_PAID, PAID. The following text describes the ten tables of 0010.
Ten tables, all organization-scoped with composite foreign keys, RLS enabled and forced, no DELETE for the app role: `finance_settings`, `finance_branch_settings`, `salary_structures`, `payroll_runs`, `payroll_lines`, `payroll_adjustments`, `salary_advances`, `advance_recoveries`, `expense_categories`, `expenses` (77 tables after 0010; 78 with `payroll_payments` from 0011). Column `leave_types.is_paid` (default true). Nineteen permissions and the role `front_desk` ("Receptionist (front desk)"). Triggers: organization seed (settings row + eight default categories), salary non-overlap, payroll and advance and expense state machines with per-step permissions, payroll-line immutability outside DRAFT. Unique: one payroll per branch and month; one included line per employee and month; one recovery per advance and line. Details: [PHASE8_DESIGN.md](PHASE8_DESIGN.md).

## 6k. Phase 9 tables (migration `0012_complaints_reviews`)
Nine tables, all organization-scoped with composite tenant foreign keys, RLS enabled and **forced**, no DELETE or TRUNCATE for the application role (**87 tables** after 0012): `feedback_settings` (public review link, reopen window), `feedback_branch_settings` (branch link override), `complaint_categories` (eight seeded defaults, deactivated never deleted), `reviews` (one per appointment, rating 1-5, moderation status, immutable `original_rating`/`original_feedback`, `edit_count <= 1`, `withdrawn_at`), `complaints` (status machine, priority, `submitted_via`, `due_at`, assignment/resolution/close/reopen stamps), `complaint_messages` (append-only, `visibility` customer or internal), `complaint_status_history` and `review_moderation_history` (written only by triggers; SELECT-only for the application role), `review_responses` (append-only). Sixteen permissions added to the Owner, Manager, Front desk, Staff and Customer roles (nothing removed). Design: `PHASE9_DESIGN.md`.

## 6l. Phase 10 (migration `0013_reports`)
One table and one function; **88 tables** after 0013. `report_insight_settings` (`organization_id`, `rule_key`, `enabled`, `change_percent`, `min_sample`, `updated_by`, timestamps; primary key `(organization_id, rule_key)`; the eight rule keys are a CHECK; **a rule can be enabled only when both thresholds are set**, so an unconfigured insight is disabled; RLS enabled and **forced**; `report.insights` reads, `report.configure` (organization-wide) writes; the application role has SELECT and INSERT and UPDATE of four columns only, no DELETE or TRUNCATE). Six permissions added (`report.operations`, `report.staff`, `report.read_own`, `report.export`, `report.insights`, `report.configure`). One `SECURITY DEFINER` function, `salonos_private.own_service_counts(org, from, to)`: fixed `search_path`, no parameter for a staff id (it resolves the caller's own staff row), returns only `(branch_id, service_id, month, line_count)`, no amounts and no identifiers. **No report table, summary table, materialized view or index** was added: reports aggregate live source tables through the request session (see `PHASE10_DESIGN.md` and the performance measurements in `PHASE_10_FINAL_ACCEPTANCE_REPORT.md`).

## 6. Not in this schema (deliberately)

Customers, staff HR records, services, appointments, billing, inventory, payroll and every other business module arrive in later phases, each with the same conventions: `organization_id` (+ `branch_id` where branch-scoped), RLS enabled **and** forced, column-level grants, no DELETE for the app role, tests proving isolation.

**Agent runtime (migration 0016, Phase 12):** three tables, then migration 0017 adds `agent_organization_settings` (per-organization enablement, forced RLS, no row = disabled) and the `agent.configure` permission (Owner only): **92 tables** after 0017. `agent_runs` (one organization and one branch per run, idempotency key unique per requester, lifecycle trigger), `agent_tool_calls` (append-only trail) and `agent_proposals` (proposed actions; approval records a decision only; approver differs from requester). All three have forced RLS and no DELETE. Three permissions (`agent.read`, `agent.run`, `agent.approve`) granted to Owner and Branch manager only. See `PHASE12_DESIGN.md`.

**LLM usage metering (migration 0018, Phase 12 language-model milestone):** one more table, `llm_usage` (**93 tables** in total). It is an append-only record of every language-model attempt an agent run makes: provider, model, tier, whether the provider is external, outcome and error code, token counts, time to first token, total and model-load milliseconds, the provider it fell back from, an optional estimated cost, and a short note. It deliberately has **no prompt or answer column**: only counts and timings are stored. Forced RLS (organization and branch scoped like `agent_runs`), a composite foreign key to `agent_runs`, no UPDATE or DELETE for the application role, and the downgrade refuses to run while rows exist. See `PHASE12_LLM_DESIGN.md`.

**Approved-proposal executions (migration 0019) and branch business hours (migration 0020):** two more tables (**95 tables** in total). `agent_proposal_executions` is an append-only record of every attempt to execute an approved agent proposal: payload hash, executor, outcome, created object; a partial unique index allows at most one succeeded attempt per proposal; insert policy requires `agent.approve` at the proposal's branch and an approved proposal of that branch. `branch_business_hours` holds one row per branch and weekday (open interval or explicitly closed), tenant composite foreign key to the branch, read with `branch.read`, written with organization-wide `branch.manage`, no delete. See `docs/engineering/APPROVED_PROPOSAL_EXECUTOR.md`.

# Database Migrations

Alembic owns **all** application schema changes. Never edit the database by hand and never modify Supabase-managed schemas (`auth`, `storage`, `realtime`, …).

## 1. Commands

Run from `backend/` with the venv active (or prefix `.\.venv\Scripts\python.exe -m`):

| Task | Command |
|---|---|
| Apply everything | `alembic upgrade head` |
| Current revision | `alembic current` |
| History | `alembic history --verbose` |
| Roll back one step | `alembic downgrade -1` |
| Roll back all | `alembic downgrade base` |
| New migration | `alembic revision -m "describe the change"` (hand-written, see §3) |
| Show the SQL without running | `alembic upgrade head --sql` |

Requires `DATABASE_URL` for the **schema-owner** role (Supabase `postgres`). Run migrations over a direct or *session*-pooler connection, not the transaction pooler.

## 2. Where things live

- `backend/alembic/versions/` — revisions; file template `YYYY_MM_DD_HHMM-<rev>_<slug>.py`
- `backend/alembic/env.py` — reads `DATABASE_URL` from settings; only manages objects in schema `salonos`; keeps its version table in `salonos_alembic` (outside `public`, which Supabase exposes through its Data API)
- `backend/app/models/` — SQLAlchemy models that mirror the schema

## 3. Writing a migration

SalonOS migrations are **explicit SQL** (`op.execute`), because policies, grants, triggers and functions matter as much as tables and must be reviewable line by line. Alembic's autogenerate is used only as a *check*.

Checklist for every new tenant-scoped table:
1. Columns: `id uuid DEFAULT gen_random_uuid()`, `organization_id` (+ `branch_id` if branch-scoped), `created_at`, `updated_at` (+ trigger `salonos_private.set_updated_at`).
2. Composite FK `(organization_id, branch_id) → branches(organization_id, id)` when it has a branch.
3. FKs `ON DELETE RESTRICT`; no hard deletes — use a `status` column.
4. `ALTER TABLE … ENABLE ROW LEVEL SECURITY` **and** `FORCE ROW LEVEL SECURITY`.
5. Policies `TO salonos_app` for each operation, using `salonos_private.has_permission(...)`; use `WITH CHECK` on writes.
6. Grants: `GRANT SELECT/INSERT` and **column-level** `UPDATE (…)`; never `DELETE`; never grant tenant-key columns.
7. `REVOKE ALL … FROM PUBLIC`; the migration's Supabase block already revokes `anon`/`authenticated`/`service_role` for the schema — re-run that pattern for new tables.
8. Add the model in `app/models/`, then add tests in `tests/test_rls_isolation.py` (and constraint tests) **before** shipping.
9. Add new permission keys to `Perm` in `app/core/permissions.py` and (in the migration) seed them.

## 4. Rules

- **Never edit a migration that has been applied anywhere shared.** Add a new revision.
- Every revision has a working `downgrade()` (or a documented reason it cannot).
- Seed only *reference data* (roles, permissions). Never insert fake business, customer or employee records in a migration.
- Data migrations that touch tenant rows must be idempotent and run as the owner role.

## 5. Verification (what CI does)

`tests/conftest.py` creates a **throw-away database**, runs `alembic upgrade head` against it, and the suite then checks:
- ORM models match the migrated schema (autogenerate finds no diff) — `test_models_match_the_migration`
- constraints, uniqueness, composite FKs, scope trigger, deletion policy
- RLS enabled/forced on every table; isolation tests as the restricted role

Locally you can additionally exercise the real CLI: `alembic upgrade head` → `alembic downgrade base` → `alembic upgrade head` on a scratch database. The Phase 2 migration was verified this way on PostgreSQL 16.

The downgrade drops schemas `salonos` and `salonos_private` (all data in them) and leaves the `salonos_app` role in place. **Never run a downgrade against a database holding real data without a backup.**

### Migration 0005 (Phase 6, billing) — notes
* Revision `0005_billing_payments`, revises `0004_customer_portal`. Eight new tables, two helper functions, five guard/check trigger functions, 15 permissions and their role grants.
* The only change to an existing object is `appointment_status_history_insert` (stricter policy, finding from the Phase 5 review). The downgrade restores the previous policy; it also deletes the 15 permissions (and their role grants) and drops the 8 tables, **including any invoices and payments they hold**. Never downgrade a database that holds real financial records.
* Nothing is seeded. A tested upgrade → downgrade → re-upgrade runs on a scratch database (`test_phase6_migration.py`). Older migration tests now stop at the revision they cover (`0003`, `0004`) instead of `head`.
* Not run against any hosted database.

### Migration 0006 (Phase 7, inventory) — notes
* Revision `0006_inventory`, revises `0005_billing_payments`. 18 new tables, five definer functions (`retail_products_for_sale`, `product_stock_info`, `inventory_profile_names`, `transfer_branches`) plus ledger/consumption/posting guard triggers, 12 permissions and their role grants. No existing object is altered.
* Seeds only the six physical unit definitions. The downgrade drops everything it created **including any stock movements, receipts and orders**; never downgrade a database that holds real stock records.
* Tested on a scratch database (`test_phase7_migration.py`: upgrade → downgrade → re-upgrade); the older migration tests stop at their own revision. Not run against any hosted database.

### Migration 0007 (role rework stage S-1, access hardening) — notes
* Revision `0007_access_hardening`, revises `0006_inventory`. **No table, column, role, permission or membership is added, changed or migrated** and nothing is backfilled. It adds three functions (`guard_membership_change`, `audit_membership_change`, `guard_access_audit_insert`) and three triggers (`trg_memberships_guard`, `trg_memberships_audit`, `trg_audit_logs_access_guard`), replaces `is_own_staff` / `is_own_customer` (same signatures) and replaces the policy `customers_select`.
* **Operator workflow is preserved:** the guards for application callers apply only to callers that carry an application identity (`app.auth_user_id`); migrations, `python -m app.cli grant-role` and emergency SQL run without one. One safety still applies to them: the last active owner cannot be removed, suspended or demoted (add the replacement owner first); `SET LOCAL salonos.allow_last_owner_removal = 'on'` overrides it on purpose. Changes are audited with no actor and the PostgreSQL login.
* **File date convention:** since 0003 each revision file is dated one day after the previous one (0003 = 11-18 ... 0007 = 11-22). The date is a label, not the calendar date, and has no effect: Alembic orders revisions only by `down_revision` (single head `0007_access_hardening`), and the filename order equals the chain order. Do not rename an applied migration.
* **Downgrade** drops the triggers and functions it added and restores the previous bodies of `is_own_staff`, `is_own_customer` and `customers_select`. `access.*` audit rows written while it was applied are kept (the audit log is immutable). Safe on a database with data: nothing it touches holds user data.
* Tested on scratch databases (`test_access_hardening_migration.py`: seed all six roles at 0006 → upgrade → data and bundles identical → downgrade → re-upgrade) and under the restricted application role (`test_membership_guards.py`, `test_membership_audit.py`, `test_access_audit_identity.py`, `test_own_record_checks.py`). `sql/verify_rls.sql` block A has a 13th check for it. Not run against any hosted database.

### Migration 0008 (role & access management) — notes
* Revision `0008_role_access_management`, revises `0007_access_hardening` (single head). File dated 2026-11-23 following the one-day-per-revision label convention (not a calendar date). Migration 0007 and all earlier revisions are untouched.
* Adds `customer_branch_links` (backfilled from appointments and invoices), `roles.is_assignable` / `roles.grantable_by_delegate`, the role `delegate_staff_admin` (permissions `user.manage_staff` and `user.read` only), the new permissions `user.manage_staff` (Owner, delegation role) and `staff.contact.read` (Owner, Manager), new helper functions and policy replacements, and an extended membership guard. No existing role, permission, membership or audit row is deleted or rewritten; Receptionist and Accountant are only flagged `is_assignable = false`.
* **Downgrade** restores the 0007 guard and policies and drops the additions, but **refuses** when `delegate_staff_admin` memberships or `customer_branch_links` rows exist (so data is never lost silently). Tested up/down/up on scratch databases in `test_role_access_migration.py`.
* **Legacy memberships** are not migrated by the migration. Use the Legacy accounts screen (Owner) or `python -m app.cli legacy-report --org <slug>` (dry run) and `python -m app.cli legacy-apply --org <slug> --plan plan.json` (the plan must carry the owner confirmation and a per-person `confirm`). Not run against any hosted database.

### Migration 0009 (delegation lifecycle) — notes
* Revision `0009_delegation_lifecycle`, revises `0008_role_access_management` (single head, file dated 2026-11-24 by the one-day-per-revision label convention). **Migrations 0001 to 0008 are untouched.** Adds one column (`memberships.suspended_by_parent`), three functions, two triggers (`trg_memberships_lifecycle_guard`, `trg_memberships_lifecycle_cascade`) and the composite key `fk_customer_branch_links_org_customer_composite`. No policy, no S-1 trigger and no S-1 function is changed.
* **Backfill:** delegations that already have no active parent are suspended or revoked on upgrade; the S-1 audit trigger records these as operator changes. On a database without delegations nothing changes. The upgrade fails loudly if a `customer_branch_links` row already mixes organizations.
* **Downgrade** removes the 0009 objects; suspended delegations stay suspended (safe direction); no membership row is deleted.
* Tested on scratch databases (`test_delegation_lifecycle_migration.py`): seed orphan and independent delegations at 0008, upgrade, check states, compare the S-1 guard body, audit function, every policy and every trigger with what 0008 left, downgrade, compare again, re-upgrade. Not run against any hosted database.

### Migration 0011 (Phase 8 reconciliation: individual payroll payments) — notes
* Revision `0011_payroll_payments`, revises `0010_payroll_expenses` (single head; file dated 2026-11-26). 0001 to 0010 untouched.
* **Additive:** table `payroll_payments` (RLS enabled and forced, composite tenant keys, SELECT and INSERT only for the app role, unique payment reference per employee line); `payroll_runs.status` widened to `varchar(20)` and the state check gains `PARTIALLY_PAID`; functions `payroll_line_balance`, `payroll_run_outstanding`, `guard_payroll_payment`, `guard_payroll_payment_immutable`, `guard_payroll_adjustment`; `guard_payroll_run` and `payroll_run_published` are replaced (a superset of their 0010 behaviour); the `payroll_adjustments` SELECT policy is widened so employees see the adjustments of their own published payslip. No role gained or lost a permission.
* **Legacy PAID runs:** Runs paid before payment records existed (migration 0010) are flagged `payroll_runs.paid_before_payment_records` by migration 0011 and counted as paid in full for each line's net payable as it was then. The flag is a settlement baseline, **not** a payment: no payment rows, dates, methods, references or audit entries are invented, and the run-level payment record of 0010 (date, method, reference, paid_by, paid_at) stays untouched and is shown with a note. Only adjustments recorded afterwards are owed; an adjustment that already existed under 0010 reopens that run as PARTIALLY_PAID during the migration. Downgrade refuses while payments exist or a run is PARTIALLY_PAID (this includes a legacy run reopened that way). Tested in `test_payroll_payments_migration.py` (0010 data written, upgraded, byte-for-byte comparison of the historical rows, no payment or audit rows created, balances, new partial payments, downgrade and re-upgrade).
* **Downgrade** restores the 0010 definitions exactly (tested) but **refuses** while any payroll payment exists or a run is PARTIALLY_PAID.
* Tested on scratch databases (`test_payroll_payments_migration.py`); `test_payroll_migration.py` now upgrades to 0010 explicitly because it tests that revision. Not run against any hosted database.

### Migration 0010 (Phase 8: payroll, advances, expenses, front desk) — notes
* Revision `0010_payroll_expenses`, revises `0009_delegation_lifecycle` (single head; file dated 2026-11-25 by the one-day-per-revision label convention). 0001 to 0009 untouched.
* Additive: ten tables, one column (`leave_types.is_paid`), nineteen permissions added to existing roles (Owner, Manager, Staff, legacy Accountant read-only), one new role `front_desk`, helper functions and triggers. No existing row, policy, S-1 or delegation object changes. Existing organizations get their settings row and the eight default categories; new organizations get them from a trigger.
* **Downgrade** removes the 0010 objects but **refuses** while any payroll run, advance, expense, salary or front-desk membership exists.
* Tested on scratch databases (`test_payroll_migration.py`: 0009 → 0010 → 0009 → 0010, earlier guard/policies/triggers/bundles unchanged, refusal with data). Not run against any hosted database.

## 6. Supabase notes

- Supabase's `postgres` role is not a superuser but has `BYPASSRLS` and `CREATEROLE`; the migration creates `salonos_app` and grants it to the connecting role so `SET LOCAL ROLE` works.
- Do not run migrations through the transaction pooler (port 6543).
- Take a backup / confirm PITR before the first migration against a hosted project.

### Migration 0012 (Phase 9: complaints and reviews) — notes
* Revision `0012_complaints_reviews`, revises `0011_payroll_payments` (single head; file dated 2026-11-27). 0001 to 0011 untouched.
* Additive: nine tables, sixteen permissions (added to Owner, Manager, Front desk, Staff and Customer; none removed), `SECURITY DEFINER` helpers and guard triggers, the eight default complaint categories and a settings row for every existing organization (new organizations get them from a trigger). No existing row is changed.
* **Downgrade** drops the tables, functions and permissions, but refuses (`downgrade refused`) while any complaint, review, branch link or customized feedback setting exists, because dropping them would destroy customer feedback. A clean downgrade restores the 0011 state exactly (tables, policies, triggers, role bundles, helper functions; tested), and re-upgrading re-seeds the categories.
* Tests: `test_feedback_migration.py` (round trip, no loss of earlier security, bundle additions exactly as planned, grants, refusal with data); the 0011 and Phase 7 migration tests now pin their own revision / expected permission count.

### Migration 0013 (Phase 10: reports) — notes
* Revision `0013_reports`, revises `0012_complaints_reviews` (single head; file dated 2026-11-28). 0001 to 0012 untouched.
* Additive: one table (`report_insight_settings`), six permissions (added to Owner, Manager, Accountant and Staff as listed in `PHASE10_DESIGN.md` §4; none removed), one `SECURITY DEFINER` function. No existing row, policy, trigger or function is changed, and no index is added (the measurements showed the existing ones sufficient).
* **Downgrade** drops the function, the table and the permissions, but refuses (`downgrade refused`) while any insight threshold exists, because dropping it would silently discard the Owner's configuration. A clean downgrade restores the 0012 state exactly (tables, policies, triggers, bundles, guard function; tested) and the upgrade can be repeated.
* Tests: `test_reports_migration.py` (round trip, additive proof, grants, refusal with data, settings-table RLS and constraints). The 0012 migration test now pins its own revision, the Phase 7 count test expects +6 permissions, and the table and permission counts are 88 and 103 (Owner).

### Migration 0014 (role consolidation: technical permission add-ons) — notes
* Revision `0014_role_addons`, revises `0013_reports` (single head; file dated 2026-11-29). 0001 to 0013 untouched; the 0008 guard body is read from its file (not copied) and extended.
* Adds the nullable column `roles.addon_base_role`, three add-on roles with their permission rows, three lifecycle functions and two triggers, retires `front_desk` from new assignment, and removes exactly three permission rows from the Manager bundle (`discount.override`, `refund.override`, `invoice.price_override`; owner-approved). No table, RLS policy or other permission is touched. The four Manager reporting permissions are NOT removed here (operator step, `manager-reports-apply`).
* **Downgrade** restores the three Manager rows, the 0008 guard and `front_desk` assignability and drops the add-on objects, but refuses (`downgrade refused`) while any add-on membership exists (even a revoked one), because the record of who held what must not be discarded.
* Tests: `test_role_addons_migration.py` (additive proof, exact add-on contents, no forbidden permission, round trip, refusal with data).

### Migration 0015 (HR and Accountant add-ons) — notes
* Revision `0015_hr_accountant_addons`, revises `0014_role_addons` (single head; file dated 2026-11-30). Purely additive: two add-on roles (`addon_hr`, 11 permissions; `addon_accountant`, 10) and their permission rows. No table, policy, trigger, function or existing bundle changes; the 0014 lifecycle already covers every add-on. The legacy Accountant bundle is untouched and not converted.
* **Downgrade** deletes the two roles and their rows, but refuses (`downgrade refused`) while any membership of them exists, even a revoked one.
* Tests: `test_role_addons_migration.py` (exact contents, nothing forbidden, additive, round trip, refusal with data), `test_role_profiles.py`.

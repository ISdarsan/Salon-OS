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

## 6. Supabase notes

- Supabase's `postgres` role is not a superuser but has `BYPASSRLS` and `CREATEROLE`; the migration creates `salonos_app` and grants it to the connecting role so `SET LOCAL ROLE` works.
- Do not run migrations through the transaction pooler (port 6543).
- Take a backup / confirm PITR before the first migration against a hosted project.

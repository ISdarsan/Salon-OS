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

## 6. Supabase notes

- Supabase's `postgres` role is not a superuser but has `BYPASSRLS` and `CREATEROLE`; the migration creates `salonos_app` and grants it to the connecting role so `SET LOCAL ROLE` works.
- Do not run migrations through the transaction pooler (port 6543).
- Take a backup / confirm PITR before the first migration against a hosted project.

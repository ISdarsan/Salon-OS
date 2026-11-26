# Backup and restore

Nothing here is claimed as validated unless the "Validation record" at the end says so.

## What to back up
* The PostgreSQL database (schemas `salonos`, `salonos_private`). It holds all business data, the audit trail and the agent trails.
* Nothing else is stateful: the API is stateless, the frontend is a static build, invoice PDFs are generated on demand.
* Secrets and environment configuration belong to the secret store, never in database dumps.

## Strategy (recommended; the owner must confirm retention)
* Provider point-in-time recovery where available (Supabase paid plans), plus a nightly logical dump kept off the primary platform.
  Retention periods are an open owner decision (`OPEN_BUSINESS_DECISIONS.md`); none is assumed.
* A backup that has never been restored is not a backup: restore into a disposable database on a schedule and run the
  verification checks below.

## Logical backup
```bash
pg_dump --format=custom --no-owner --schema=salonos --schema=salonos_private "$DATABASE_URL" -f salonos.dump
```
`--no-owner` because the schema owner differs between environments; grants are restored from the dump.

## Restore into a NEW, empty database
1. Create the cluster-level roles the schema expects (`salonos_app`; on Supabase the platform roles already exist).
2. Create the database, then `pg_restore --no-owner --dbname=<new database> salonos.dump`.
3. Point a **non-production** API at it and run the verification checks.
4. For a real recovery, switch `DATABASE_URL` to the restored database only after verification, and keep the damaged one for investigation.

## Verification checks
* Row counts of key tables match the source at backup time (`organizations`, `branches`, `invoices`, `payments`, `stock_movements`, `audit_logs`).
* No table in `salonos` has row-level security off after the restore.
* Append-only protections survived (an `UPDATE` on `audit_logs` or `stock_movements` is refused).
* Sign in as a synthetic user in each of two organizations: each sees only its own data.

## Not covered
Point-in-time recovery and cross-region replication are provider features and are not exercised here. Customer data in
backups is subject to the unresolved retention and deletion decisions (P5-03).

## Validation record
**2026-11-26, disposable database only.** `backend/scripts/backup_restore_drill.py` starts a throwaway embedded PostgreSQL,
migrates a fresh database to head (revision 0020), adds synthetic rows, runs `pg_dump --format=custom --no-owner` for the two
application schemas, restores with `pg_restore --no-owner` into a second empty database on the same server, and checks:
dump written; same 95 tables; row counts equal in every table; seeded rows present; RLS enabled and forced on every table;
policy count equal (243); the append-only trigger still refuses an `UPDATE` on `audit_logs`; application-role grants
restored (178). Result: **8 of 8 passed** (run twice).

What this does and does not show:
* Shows: the dump/restore commands above preserve data, RLS, policies, triggers and grants on PostgreSQL.
* Does not show: restore on a different cluster (the `salonos_app` role was already present on the drill server, so step 1
  above is untested), restore from Supabase, point-in-time recovery, restore timing at production size, or that
  `alembic_version` is preserved (it lives outside the dumped schemas; stamp the revision deliberately after a restore).
* Not run against any hosted or configured database.

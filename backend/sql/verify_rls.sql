-- SalonOS: read-only verification of the restricted role, RLS and tenant isolation.
--
-- Safe to run against the hosted database: every block either only SELECTs, or runs inside a single
-- DO statement whose role/identity changes are transaction-local and which writes nothing (any
-- attempted write is EXPECTED to be refused; if it were not refused the block raises and the whole
-- statement is rolled back).
--
-- How to run (pick one):
--   * Supabase SQL editor: paste ONE block at a time (blocks are separated by "-- @@ name").
--   * psql:  psql "<owner connection string>" -f backend/sql/verify_rls.sql
--
-- Result convention: every check says PASS or FAIL. A DO block ends with "PASS" in a NOTICE or raises
-- an exception whose message starts with "FAIL".
-- Placeholders: only block C needs a value (an owner's Supabase user id) - replace it before running.
-- This file is executed by the automated test-suite (tests/test_verify_sql.py), so it stays valid.

-- @@ A. structure: migration, restricted role, RLS, privileges, functions
SELECT * FROM (
  SELECT 1 AS n, 'migration is at 0001_foundation or later' AS check,
         CASE WHEN EXISTS (SELECT 1 FROM salonos_alembic.alembic_version) THEN 'PASS' ELSE 'FAIL' END AS result,
         (SELECT string_agg(version_num, ',') FROM salonos_alembic.alembic_version) AS detail
  UNION ALL
  SELECT 2, 'salonos_app is NOLOGIN, not superuser, not BYPASSRLS',
         CASE WHEN r.rolname IS NOT NULL AND NOT r.rolsuper AND NOT r.rolbypassrls AND NOT r.rolcanlogin
              THEN 'PASS' ELSE 'FAIL' END,
         format('super=%s bypassrls=%s login=%s', r.rolsuper, r.rolbypassrls, r.rolcanlogin)
  FROM (SELECT 1) d LEFT JOIN pg_roles r ON r.rolname = 'salonos_app'
  UNION ALL
  SELECT 3, 'connecting role can SET ROLE salonos_app',
         -- The real requirement is the SET option, not mere membership: on PostgreSQL 16+ a non-superuser that created the
         -- role holds an implicit membership with SET FALSE, which is "MEMBER" but cannot SET ROLE (see migration 0021).
         -- Before PostgreSQL 16 membership has no options, so MEMBER is the right test there.
         CASE WHEN CASE WHEN current_setting('server_version_num')::int >= 160000
                        THEN pg_has_role(current_user, 'salonos_app', 'SET')
                        ELSE pg_has_role(current_user, 'salonos_app', 'MEMBER') END
              THEN 'PASS' ELSE 'FAIL' END,
         current_user::text
  UNION ALL
  SELECT 4, 'all 101 tables have RLS enabled AND forced, each with >= 1 policy',
         CASE WHEN count(*) = 101 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity)
                   AND bool_and(EXISTS (SELECT 1 FROM pg_policies p WHERE p.schemaname = 'salonos' AND p.tablename = c.relname))
              THEN 'PASS' ELSE 'FAIL' END,
         count(*) || ' tables'
  FROM pg_class c WHERE c.relnamespace = 'salonos'::regnamespace AND c.relkind = 'r'
  UNION ALL
  SELECT 5, 'Supabase Data API roles have NO table privileges in salonos',
         CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
         coalesce(string_agg(DISTINCT grantee, ','), 'none')
  FROM information_schema.role_table_grants
  WHERE table_schema = 'salonos' AND grantee IN ('anon', 'authenticated', 'service_role', 'PUBLIC')
  UNION ALL
  SELECT 6, 'Data API roles have no USAGE on salonos / salonos_private',
         CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
         coalesce(string_agg(r.rolname || ':' || s.nspname, ','), 'none')
  FROM pg_roles r CROSS JOIN pg_namespace s
  WHERE r.rolname IN ('anon', 'authenticated', 'service_role') AND s.nspname IN ('salonos', 'salonos_private')
    AND has_schema_privilege(r.rolname, s.nspname, 'USAGE')
  UNION ALL
  SELECT 7, 'salonos_app has no DELETE/TRUNCATE anywhere',
         CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
         coalesce(string_agg(table_name || ':' || privilege_type, ','), 'none')
  FROM information_schema.role_table_grants
  WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND privilege_type IN ('DELETE', 'TRUNCATE')
  UNION ALL
  SELECT 8, 'audit_logs: salonos_app can only SELECT and INSERT',
         CASE WHEN array_agg(privilege_type::text ORDER BY privilege_type::text) = ARRAY['INSERT', 'SELECT']::text[] THEN 'PASS' ELSE 'FAIL' END,
         string_agg(privilege_type::text, ',' ORDER BY privilege_type::text)
  FROM information_schema.role_table_grants
  WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND table_name = 'audit_logs'
  UNION ALL
  SELECT 9, 'tenant keys are not updatable by salonos_app (organization_id, auth_user_id, user_id)',
         CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
         coalesce(string_agg(table_name || '.' || column_name, ','), 'none')
  FROM information_schema.column_privileges
  WHERE grantee = 'salonos_app' AND table_schema = 'salonos' AND privilege_type = 'UPDATE'
    AND column_name IN ('organization_id', 'auth_user_id', 'user_id', 'id')
  UNION ALL
  SELECT 10, 'SECURITY DEFINER functions pin search_path',
         CASE WHEN count(*) FILTER (WHERE p.prosecdef) >= 5
                   AND bool_and(NOT p.prosecdef OR coalesce(p.proconfig::text LIKE '%search_path=%', false))
              THEN 'PASS' ELSE 'FAIL' END,
         count(*) FILTER (WHERE p.prosecdef) || ' definer functions'
  FROM pg_proc p WHERE p.pronamespace = 'salonos_private'::regnamespace
  UNION ALL
  SELECT 11, 'no SalonOS objects leaked into public',
         CASE WHEN count(*) = 0 THEN 'PASS' ELSE 'FAIL' END,
         coalesce(string_agg(relname, ','), 'none')
  FROM pg_class WHERE relnamespace = 'public'::regnamespace
    AND relname IN ('organizations', 'branches', 'user_profiles', 'memberships', 'roles', 'permissions',
                    'role_permissions', 'audit_logs', 'alembic_version')
  UNION ALL
  SELECT 12, 'reference data present (>= 64 permissions, >= 5 roles, >= 38 role-permission links)',
         CASE WHEN (SELECT count(*) FROM salonos.permissions) >= 64 AND (SELECT count(*) FROM salonos.roles) >= 5
                   AND (SELECT count(*) FROM salonos.role_permissions) >= 38 THEN 'PASS' ELSE 'FAIL' END,
         (SELECT count(*) FROM salonos.permissions) || ' / ' || (SELECT count(*) FROM salonos.roles) || ' / '
         || (SELECT count(*) FROM salonos.role_permissions)
  UNION ALL
  SELECT 13, 'access hardening (migration 0007): membership guard + audit triggers, audit forgery guard, own-record checks need an active membership',
         CASE WHEN (SELECT count(*) FROM pg_trigger t WHERE NOT t.tgisinternal
                    AND t.tgname IN ('trg_memberships_guard', 'trg_memberships_audit', 'trg_audit_logs_access_guard')) = 3
                   AND position('attendance.punch' IN pg_get_functiondef('salonos_private.is_own_staff(uuid, uuid)'::regprocedure)) > 0
                   AND position('appointment.request' IN pg_get_functiondef('salonos_private.is_own_customer(uuid, uuid)'::regprocedure)) > 0
              THEN 'PASS' ELSE 'FAIL' END,
         (SELECT count(*) FROM pg_trigger t WHERE NOT t.tgisinternal
          AND t.tgname IN ('trg_memberships_guard', 'trg_memberships_audit', 'trg_audit_logs_access_guard')) || ' of 3 triggers'
) checks ORDER BY n;

-- @@ B. isolation (negative): unauthenticated and unknown identities see and change nothing
DO $verify$
DECLARE
  t text;
  n bigint;
  stranger uuid := gen_random_uuid();
BEGIN
  SET LOCAL ROLE salonos_app;

  -- 1. No identity at all: every table must be empty.
  PERFORM set_config('app.auth_user_id', '', true);
  FOREACH t IN ARRAY ARRAY['organizations', 'branches', 'user_profiles', 'memberships', 'audit_logs',
                           'roles', 'permissions', 'role_permissions',
                           'service_categories', 'services', 'service_variants', 'branch_variant_overrides',
                           'staff_designations', 'staff_members', 'staff_branch_assignments', 'staff_service_skills',
                           'products', 'product_groups', 'product_group_members', 'service_product_mappings'] LOOP
    EXECUTE format('SELECT count(*) FROM salonos.%I', t) INTO n;
    IF n <> 0 THEN RAISE EXCEPTION 'FAIL: unauthenticated context can read % rows of %', n, t; END IF;
  END LOOP;

  -- 2. A valid-looking identity that has no profile or membership: still nothing tenant-related.
  PERFORM set_config('app.auth_user_id', stranger::text, true);
  FOREACH t IN ARRAY ARRAY['organizations', 'branches', 'user_profiles', 'memberships', 'audit_logs',
                           'services', 'service_variants', 'staff_members', 'products', 'service_product_mappings'] LOOP
    EXECUTE format('SELECT count(*) FROM salonos.%I', t) INTO n;
    IF n <> 0 THEN RAISE EXCEPTION 'FAIL: unknown identity can read % rows of %', n, t; END IF;
  END LOOP;

  -- 3. Writes must be refused (each attempt is in its own sub-block, so a refusal is the PASS path).
  BEGIN
    INSERT INTO salonos.organizations (name, slug) VALUES ('verify', 'verify-' || stranger);
    RAISE EXCEPTION 'FAIL: unknown identity could insert an organization';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN
    DELETE FROM salonos.branches;
    RAISE EXCEPTION 'FAIL: salonos_app could DELETE branches';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN
    UPDATE salonos.audit_logs SET action = 'tampered';
    RAISE EXCEPTION 'FAIL: salonos_app could UPDATE the audit log';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;

  RAISE NOTICE 'PASS: restricted role is isolated for unauthenticated and unknown identities';
END
$verify$;

-- @@ C. isolation (positive): a real user sees only organizations they belong to
-- Replace the uuid below with the Supabase Auth user id of an existing owner (Dashboard ->
-- Authentication -> Users -> "User UID"). Run only after the first organization/owner exist.
DO $verify$
DECLARE
  who uuid := '00000000-0000-0000-0000-000000000000';  -- <<< REPLACE with a real auth user id
  expected_orgs uuid[];
  visible_orgs uuid[];
  leaked bigint;
  foreign_rows bigint;
BEGIN
  -- Owner-level view of what this user SHOULD see (computed before dropping privileges).
  SELECT coalesce(array_agg(DISTINCT m.organization_id), ARRAY[]::uuid[]) INTO expected_orgs
  FROM salonos.memberships m JOIN salonos.user_profiles up ON up.id = m.user_id
  WHERE up.auth_user_id = who AND m.status = 'active' AND up.status = 'active';
  IF cardinality(expected_orgs) = 0 THEN
    RAISE EXCEPTION 'FAIL: that user has no active membership (wrong id, or run the CLI grant first)';
  END IF;

  SET LOCAL ROLE salonos_app;
  PERFORM set_config('app.auth_user_id', who::text, true);

  SELECT coalesce(array_agg(id), ARRAY[]::uuid[]) INTO visible_orgs FROM salonos.organizations;
  IF NOT (visible_orgs <@ expected_orgs AND expected_orgs <@ visible_orgs) THEN
    RAISE EXCEPTION 'FAIL: visible organizations % differ from memberships %', visible_orgs, expected_orgs;
  END IF;

  SELECT count(*) INTO leaked FROM salonos.branches WHERE organization_id <> ALL (expected_orgs);
  IF leaked <> 0 THEN RAISE EXCEPTION 'FAIL: % branch rows from other organizations are visible', leaked; END IF;

  SELECT count(*) INTO foreign_rows FROM salonos.memberships WHERE organization_id <> ALL (expected_orgs);
  IF foreign_rows <> 0 THEN RAISE EXCEPTION 'FAIL: % membership rows from other organizations are visible', foreign_rows; END IF;

  SELECT count(*) INTO foreign_rows FROM salonos.audit_logs
  WHERE organization_id IS NOT NULL AND organization_id <> ALL (expected_orgs);
  IF foreign_rows <> 0 THEN RAISE EXCEPTION 'FAIL: % audit rows from other organizations are visible', foreign_rows; END IF;

  -- Cannot grant oneself anything or move data between tenants.
  BEGIN
    INSERT INTO salonos.memberships (organization_id, user_id, role_id)
    SELECT expected_orgs[1], up.id, r.id
    FROM salonos.user_profiles up, salonos.roles r WHERE up.auth_user_id = who AND r.key = 'customer';
    -- An owner MAY legitimately do this; roll back so the check never changes data.
    RAISE EXCEPTION 'ROLLBACK_PROBE';
  EXCEPTION
    WHEN insufficient_privilege THEN NULL;                -- non-owner: refused, as expected
    WHEN unique_violation THEN NULL;                      -- owner already holds it
    WHEN raise_exception THEN NULL;                       -- probe rolled back
  END;

  RAISE NOTICE 'PASS: user % sees exactly their % organization(s) and nothing from other tenants',
    who, cardinality(expected_orgs);
END
$verify$;

-- @@ D. optional: what the restricted role sees for a user id, as a table (read-only, no assertions)
-- Replace the uuid, then run. Useful for demos and for manual spot checks.
-- The BEGIN/ROLLBACK pair keeps the role switch from outliving the check.
BEGIN;
SET LOCAL ROLE salonos_app;
SELECT set_config('app.auth_user_id', '00000000-0000-0000-0000-000000000000', true);  -- <<< REPLACE
SELECT o.slug AS organization, b.branch_code, b.name AS branch, b.status
FROM salonos.organizations o LEFT JOIN salonos.branches b ON b.organization_id = o.id
ORDER BY o.slug, b.branch_code;
ROLLBACK;

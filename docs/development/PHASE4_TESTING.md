# Phase 4 Testing

All tests use synthetic identities and isolated throw-away databases (embedded PostgreSQL locally, a `postgres:16` service plus `TEST_DATABASE_URL` in CI). No real salon, staff or customer data. Nothing connects to Supabase.

## Running
```powershell
./scripts/check-all.ps1        # everything: secret scan, ruff, format, mypy, pytest, tsc, oxlint, prettier, vitest, build
cd backend;  .\.venv\Scripts\python.exe -m pytest tests -q          # backend (needs the localdb extra or TEST_DATABASE_URL)
cd frontend; npm test                                                # frontend (run from an uppercase drive path on Windows)
```

## Results at hand-off
Backend **497** tests (Phase 2–3: 379, Phase 4: 118); frontend **132** tests (Phase 2–3: 87, Phase 4: 45). All gates green.

## Backend inventory (Phase 4)
| File | Covers |
|---|---|
| `test_availability_engine.py` | pure rules: overlaps (incl. unknown end), schedule windows, breaks, effective dates, overrides, leave, conflicts, unknown duration, overridable vs hard reasons, timezone loading |
| `test_appointments_api.py` | creation, history/notes, **missing duration**, naive timestamps, receptionist confirm/reject, other-branch isolation, customer requests (pending, unassigned, notifications), customer data isolation, internal-note privacy, withdraw vs change request, lifecycle & final states, no-show/cancel history, audit, staff progress limits, **overlap prevention**, branch assignment, schedule conflicts + override, missing schedule, approved leave, reschedule, assign, preferred-vs-assigned stylist, edits, **walk-ins**, availability endpoint, stylist directory, calendar filters/limits, 401/403 |
| `test_workforce_api.py` | schedules (validation, end-dating history, branch scope, overrides, own-only view, timezone), attendance (cycle, duplicate/orphan punches, assignment, no location accepted, missing timezone, visibility, **corrections audited**, inconsistent corrections, manual records), leave (types, workflow, rejection, validation, visibility, other-branch manager, **leave affects availability and booking**), notifications (privacy, read state, reschedule/cancel notices, reminder job idempotence) |
| `test_phase4_rls.py` | **restricted-role RLS**: tenant isolation for all 13 tables (+ anonymous, no-membership), branch isolation, customer isolation, staff own-only, write refusals (forged sender, other staff, location, lateness, born-approved leave), append-only tables, self-approval impossible (RLS and CHECK), final states, branch-assignment trigger, cross-tenant foreign keys, single open punch, CHECK constraints, no DELETE, definer-function leakage, branch settings, roles/permissions as data |
| `test_phase4_migration.py` | migration 0003 additive + reversible on a scratch database, data survives, nothing seeded, re-upgrade |
| (updated) `test_rls_isolation`, `test_schema_constraints`, `test_permissions`, `test_verify_sql` | counts (33 tables / 33 permissions), `receptionist` is now a real role |

## Frontend inventory (Phase 4) — `pages/phase4.test.tsx`, `lib/datetime.test.ts`
Permission-aware navigation and route blocking (front desk / staff / customer), calendar rendering in the branch time zone, empty/error/retry states, view switching and range requests, filters, appointment panel actions by permission, cancel/decline reasons, booking approval with preferred stylist and availability labels, conflict explanation, booking creation (absolute instant, no invented end), validation, walk-in registration and states, schedule display and edit (manager only), time zone warning, punch in without geolocation, large mobile tap target, duplicate-punch message, attendance history, leave submit/validate/no-types, approve/decline, customer request (no staff/status fields, no availability calls), withdraw, change request, notification bell; time-zone/DST/calendar arithmetic.

## Not covered
Browser end-to-end tests; true concurrent-writer race tests; hosted Supabase; Malayalam strings; accessibility audit with assistive technology (semantic roles/labels are asserted, not screen-reader tested).

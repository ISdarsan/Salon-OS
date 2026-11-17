# Phase 5 Testing

All tests use synthetic identities and throw-away databases (embedded PostgreSQL locally; a `postgres:16` service plus `TEST_DATABASE_URL` in CI). No real customer, ledger or business data. Nothing connects to Supabase.

## Running
```powershell
./scripts/check-all.ps1                       # every gate
cd backend;  .\.venv\Scripts\python.exe -m pytest tests -q
cd frontend; npm test                          # run from an uppercase drive path on Windows
```

## Backend (new files)
| File | Covers |
|---|---|
| `test_portal_api.py` | self-registration off by default and owner-only switch; enrolment grants only the customer role; unknown vs closed salon indistinguishable; fresh record for new accounts; **e-mail match never auto-links**; link review (who may see/decide; candidate choice; non-candidate, already-linked and already-decided refused; rejected account gets a fresh record; second account cannot take a linked record; ambiguous matches; cross-organization review refused); profile (validation, forged fields rejected, other customers unchanged, audit stores field names not values, non-customers refused); catalogue privacy (drafts/archived hidden, **no member price**, unknown price/duration stay null, branch override price and unavailability); branches/stylists minimal; availability (no slot length → manual review, verified slots honour schedule, breaks and bookings, no customer data in the response, staff filter, approved leave, unknown duration, missing time zone, role checks); booking (always PENDING and unassigned, preferred stylist kept, forged fields rejected, past times refused, receptionist confirms through the Phase 4 workflow, **slot re-validation**, off-grid/outside-hours refused, manual review for unknown duration, Phase 4 endpoint shares the rules); appointments (own only, exact response keys, forged ids → 404, scopes), withdraw and change requests |
| `test_portal_privacy_api.py` | nothing seeded; consent text authoring/publish/freeze/versioning; decisions append-only and per version; unpublished/retired refused; staff/other customers cannot record; privacy request lifecycle and transition rules, reviewer permissions, one open request per kind, **approval deletes nothing**, events trail, notifications; withdraw rules; `my-data` only own data; audit events |
| `test_phase5_rls.py` | **restricted-role RLS** on all 7 tables: tenant isolation, link requests/candidates visible only to requester/reviewers, no direct writes, link decision only through the checked function (also CHECK against self-decision), enrol/open-link functions do not help outsiders, profile function edits only own record, consent drafts private and published text frozen, forged consent/author/source refused, append-only, privacy requests ownership + reviewer-only decisions + final states for the owner connection, single open request, portal settings owner-only, roles/permissions as data |
| `test_phase5_review.py` | independent review checks: every SECURITY DEFINER function pins `search_path` and is not executable by PUBLIC; the login-to-customer column is not writable; a reviewer who is also the requester cannot approve; two accounts cannot claim one record; **four concurrent confirmations of one slot allow exactly one**; the portal cannot bypass appointment status rules (API and direct SQL); customer scheduling responses are minimal; every portal-admin endpoint is checked against eight roles; an exact e-mail match leaves the record unlinked |
| `test_phase5_migration.py` | 0004 upgrade → downgrade → re-upgrade on a scratch database; nothing seeded; Phase 4 tables untouched; widened helper restored on downgrade |
| (updated) `test_rls_isolation`, `test_schema_constraints`, `test_phase4_rls`, `test_phase4_migration`, `test_verify_sql` | counts (40 tables, 37 permissions); Phase 4 migration test now targets revision 0003; customers can read a stylist's busy time ranges (two columns, no identity) |

## Frontend (new files)
`pages/phase5.test.tsx` (31 tests): customer shell and tabs, mobile classes (bottom bar, hidden top tabs, 48px targets, skip link), role routing and `/book` redirect, home states, link-pending notice, join-a-salon form with generic failure, services (unknown price/length wording, no member price, search, branch filter, error/retry), booking wizard happy path (preferences only, no `staff_id`/`status`), manual-review path, slot-taken recovery, step validation, pending-link block, withdraw and change-request flows, history, profile (read-only e-mail, validation), consent and privacy (empty state, grant/withdraw, deletion notice and withdraw, data download), administration (front desk sees link review only; owner sees settings, consent texts, privacy requests; saves settings; blocked for staff).

## Results at hand-off
Backend **555** tests (Phase 2–4: 497, Phase 5: 58); frontend **159** tests (Phase 2–4: 128 after the four superseded Phase 4 customer-page tests were replaced, Phase 5: 31). All gates green: secret scan, ruff, format, mypy strict, tsc, oxlint, prettier, production build.

## Browser end-to-end tests: **not run**
The project has no browser test runner (no Playwright/Cypress dependency), and none was added in this phase. Everything above is unit/component/integration testing with a mocked API (frontend) and a real PostgreSQL (backend). Real-browser rendering, real devices, keyboard-only and screen-reader checks, and the hosted Supabase sign-up flow have **not** been tested.

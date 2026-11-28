# Stage 2: Branches and menu

Branch `stage-02-branches-menu` (from `stage-01-verify-plan`). Local only, not pushed. Hosted database untouched (D-017).

## What was built (master prompt 3.1)
* **One menu, one price.** Branch price and availability overrides are retired: `PUT .../override` answers 409 `branch_overrides_retired`; the menu, POS, portal and invoice pricing no longer read override rows. Existing rows are kept and listed by `python -m app.cli override-report` (read-only). Nothing deleted (D-027).
* **Branch time zone.** A new branch defaults to `Asia/Kolkata`; an unknown zone is refused (422). `PATCH /branches/{id}/settings` stays the single way to change it (D-028).
* **Closures.** New table `salonos.branch_closures` (holiday or closure, date range, reason, cancel instead of delete, audited). Organization-wide `branch.manage` writes; `staff.read` at the branch reads (D-026).
* **Readiness.** `GET /branches/{id}/readiness`: time zone, hours for all 7 weekdays with one open day, an active branch manager, a bookable staff member (active, assigned, with a schedule) are required for public booking; tax configuration is reported only (D-024).
* **Enforced hours.** Internal create, walk-in, customer request, confirm and reschedule are refused outside hours, on a closed weekday or on a closure (409 `outside_business_hours`). Override needs the flag, a reason of 3+ characters and `appointment.assign`, and is audited as `appointment.hours_override` (D-025). Hours not set yet is "unverified", never "open". Portal slots are filtered by the hours; a customer request to a non-ready branch gets 409 `branch_not_ready`.
* **Migration `0022_branch_readiness`** (additive, with downgrade): table, forced RLS, no grants to `anon`/`authenticated`/`service_role`, three `SECURITY DEFINER` helper functions with pinned `search_path`. 96 tables now.

## Tests changed because they encoded an old rule
| Test | Old rule | New rule |
|---|---|---|
| `test_app_role_set_option` (2) | head is 0021 | head is whatever is current |
| `test_business_hours::test_workflow_a...` | new branch has no zone; hours refused until zone set | new branch defaults to `Asia/Kolkata` |
| `test_catalogue_api` (4) | branch overrides change price and availability | overrides refused (409) and ignored |
| `test_billing_api::...override...` | override changes invoice price, hides a service | ignored: one price, one menu |
| `test_portal_api::...overrides...` | portal shows override price/availability | ignored |
| 15 customer-booking tests | a customer could request at any branch | branch must be ready: `ready_a1` fixture (synthetic hours, manager, scheduled stylist) |

## New tests
`tests/test_branch_readiness.py` (14): default/invalid zone, readiness step by step, all-days-closed, who may read, closures CRUD/validation/permissions/audit, hours enforcement (early, late, closed day, closure, reschedule), override rules and audit, hours-unset behaviour, portal gate, retired overrides in menu/portal, migration 0022 up/down from 0021 with data.

## Results
Full backend suite (embedded PostgreSQL, `--ignore=tests/live`): **1768 passed, 0 failed, exit 0** (1399 s). `ruff check`, `ruff format --check` and `mypy app` clean. Authz registry tests pass with 4 new routes classified by hand. The first run after the changes had 26 failures; all were tests encoding old rules (table above), none was a safeguard weakened.

## Not verified
* `override-report` CLI is not covered by an automated test (read-only; run by hand against a local database).
* Frontend not touched, so frontend checks were not re-run for this stage.
* Migration 0022 has not run on the hosted project (stays at 0021 by D-017).

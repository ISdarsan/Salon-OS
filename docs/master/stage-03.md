# Stage 3: Roles and access

Branch `stage-03-roles-access` (from `stage-02-branches-menu`). Local only, not pushed. Hosted database untouched (D-017). Synthetic users only (D-022).

## What was built (master prompt section 2)
* **Roles (D-030).** Keys reused, labels changed: Admin (`owner`), Manager (`branch_manager`). New standalone, organization-wide `hr`; `accountant` assignable again (organization-wide). HR and Accountant can view operational data in every branch by default (D-036). Retired and add-on roles keep working for the accounts that hold them.
* **Uniqueness in the database (D-031, D-032).** Trigger `enforce_single_holder` (one active org-wide HR, one org-wide Accountant per organization, one active Manager per branch, serialized per seat) and partial unique index `uq_staff_one_active_branch`. Migration 0023 refuses, changing nothing, if existing data has a staff member in several branches.
* **Staff in one branch.** The staff service refuses several branches (422); only an Admin can transfer (audited `staff.transferred`).
* **Permission switches (D-033).** Admin-only API `GET/PUT /access/permission-switches`; table with forced RLS; `has_permission`, `has_permission_anywhere` and the notification helpers read the same switches as the service layer. Never-delegable permissions cannot be switched on; `owner` cannot be switched; a trigger enforces both.
* **Role-mapping dry run (D-034).** `GET /access/role-mapping` (Admin only): every membership, its target role, permissions gained and lost, conflicts (several Managers at a branch, several HR/Accountant holders, staff in several branches). It changes nothing; no apply step exists.
* **Self-approval (D-035).** `allow_self_approval` can no longer be turned on. The audited Admin override with a reason arrives with the expense rework (Stage 8).

## Tests changed because they encoded an old rule
| Test(s) | Old rule | New rule |
|---|---|---|
| `test_access_api` (4) | several Managers per branch; Accountant retired; staff in two branches | one Manager per branch (seat taken = 409, reactivation refused); Accountant assignable; one branch per staff |
| `test_role_access_database`, `test_membership_guards`, `test_role_addons`, `test_legacy_cli` | Accountant is a retired role | Accountant is a current role; only Receptionist stays retired |
| `test_phase4_rls`, `test_appointments_api`, `test_workforce_api`, `test_reports_staff`, `test_role_access_database` (customer visibility) | organization-wide Accountant sees no bookings, customers, leave, attendance, complaints | the Accountant views them in every branch (2.1) |
| `test_role_profiles` | Accountant bundle has 17 permissions | 23 (six read permissions added) |
| `test_staff_api` (2), `test_phase3_schema` | staff may hold two active branches | exactly one active branch |
| `test_finance_api` | self-approval can be switched on | switch refused (422), own expense still 403 |
| `test_app_role_set_option` | n/a (Stage 2) | n/a |
| Authz golden files | | 3 routes classified by hand; matrix and bundles regenerated and reviewed |
Older-data shape (several managers at one branch) is still needed by many seeds. Tests that need it use the `legacy_seats` fixture or `legacy_holders` helper, which switch the trigger off for seeding only; the tests of the rule itself never do.

## New tests
`tests/test_role_model.py` (16): single HR/Accountant/Manager per seat incl. revoked and suspended holders, a threaded race on one seat (exactly one wins), org-wide assignment through the API, one active branch in the database, Admin-only transfer with audit, Accountant and HR defaults, switches off/on/granted with service and database agreeing and another organization unaffected, never-delegable and owner rules, who may switch, role-mapping dry run unchanged data, self-approval refused, migration 0023 up/down with data and its refusal on multi-branch staff.

## Results
Full backend suite: **1782 passed, 0 failed** (1020 s). `ruff check`, `ruff format --check`, `mypy app` clean. Reports performance test (20 s limit) still passes after inlining the switch checks.

## Not verified / not built
* No role migration was applied anywhere (dry run only; applying needs the Admin's confirmation and is a stop condition on real data).
* The golden role x route matrix still has six personas; HR is covered by `test_role_model.py` instead of a matrix column.
* Frontend untouched (role labels and switch screens are Stage 13); frontend checks not re-run.
* Migration 0023 not run on the hosted project (stays at 0021, D-017).

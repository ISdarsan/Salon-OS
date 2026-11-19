# Role & Access Management: Final Delivery Report

> **Superseded for test results and open verification gaps by [ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md](ROLE_REWORK_FINAL_ACCEPTANCE_REPORT.md)** (full backend run, one combined live run, lookup throttling added, migration comparison with 0007). Statements below about separate or incomplete test runs are historical.

> **Status: implemented locally, NOT committed, NOT pushed, NOT deployed. Waiting for owner review.** HEAD is still `b0d00b8` (Phase 7). S-1 (`0007_access_hardening`) is preserved exactly. No hosted Supabase or hosted database was contacted, no credential or `.env` was touched, no real customer data or real invitation/e-mail was used, and Phase 8 was not started.

## 1. Executive summary

The role rework (stages A to G) is built and verified locally: a four-role model with an Owner-only Users & access area, a safe Staff-administration delegation, branch-limited customer visibility, owner-confirmed legacy-role migration tooling, a multi-branch switcher, and the database and API rules that enforce all of it. Two things the owner should know first: (a) there is **no invitation mechanism** (that needs the identity provider; see 12 and 13) and (b) a suspension blocks the next API request but cannot end a token that was already issued.

## 2. Final role model

| Role (label) | Stored key | Scope | Who |
|---|---|---|---|
| Owner | `owner` | whole organization | The business owner(s). The last Owner cannot be removed. |
| Manager | `branch_manager` | one or more branches (never organization-wide) | Runs a branch: bookings, billing, stock, team in that branch. |
| Staff | `staff` | branches they work in | Stylists and floor staff: own work, own attendance and leave. |
| Customer | `customer` | own records | Portal customers. |
| Staff administration (technical, not a business role) | `delegate_staff_admin` | one branch per grant | Granted only by an Owner to a Manager. Lets that Manager add and change Staff logins and staff records in the branch. Nothing else. |
| Receptionist, Accountant (retired) | `receptionist`, `accountant` | unchanged | Flagged `is_assignable = false`. Existing memberships keep working until the owner migrates them. Not deleted. |

## 3. Permission matrix (capability level)

Owner has all 62 permissions; Manager 47; Staff 9; Customer 6 (counts verified by the registry tests). The delegation role carries exactly `user.manage_staff` and `user.read` (not `staff.contact.read`; a delegated Manager sees staff contact details through the Manager role).

| Capability | Owner | Manager | Manager + Staff administration | Staff | Customer |
|---|---|---|---|---|---|
| Users & access screen | all people | no | Staff only, own delegated branches | no | no |
| Grant Owner / Manager access | yes | no | no | no | no |
| Grant Staff access | yes | no | yes (own branch) | no | no |
| Suspend / reactivate / revoke | yes (not self, not last Owner) | no | Staff only, own branch | no | no |
| Grant or revoke delegation | yes | no | no | no | no |
| Access history | yes | no | no | no | no |
| Legacy accounts migration | yes | no | no | no | no |
| Staff records | all | read in own branches | create/edit in own branch | own | no |
| Staff contact details | all | own-branch staff | own-branch staff | no | no |
| Customer directory | all branches | own branches | own branches | no | own record |
| Exact customer lookup / link | yes | yes (minimal result) | yes | no | no |
| Appointments, billing, payments, refunds | yes | own branches (financial permissions kept, D-04) | same | progress own work | request own |
| Inventory | yes | own branches (no supplier or configuration) | same | no | no |
| Reports | yes (viewing logged) | own branches (viewing logged) | same | no | no |
| Branch settings, billing configuration, privacy requests, catalogue management | yes | no | no | no | no |
| Audit log | all | own-branch operational events, never `access.*` | same | no | no |

Machine-checked source: `backend/tests/authz/role_bundles.json`, `role_matrix.json` (194 routes by 6 roles) and `route_registry.json`.

## 4. Database changes (migration `0008_role_access_management`)

Details in `architecture/DATABASE_SCHEMA.md` section 6h. Summary: table `customer_branch_links` (backfilled from appointments and invoices); `roles.is_assignable` and `roles.grantable_by_delegate`; role `delegate_staff_admin` (carrying exactly `user.manage_staff` and `user.read`); new permissions `user.manage_staff` and `staff.contact.read`; helper functions `customer_in_my_branches`, `customer_lookup`, `find_profile_by_email` and delegate helpers; extended membership guard (retired roles refused, delegate limits); policy changes for customers, appointments, invoices, audit logs, memberships and staff. Revises `0007`; single head; `0007` and all older migrations untouched. Downgrade refuses if delegation memberships or customer links exist. 67 tables, all with RLS enabled and forced.

## 5. Backend API changes

194 routes (was 176). New: 16 under `/organizations/{id}/access` (roles, users list/get, lookup, assign, suspend/reactivate/revoke for a person or one membership, delegation grant/revoke, history, legacy dry run and apply) and 2 customer-directory routes (`/customers/lookup`, `/customers/{id}/associate`). Changed: staff routes mask contact details by branch and let delegates act in their branches; appointments, walk-in billing and customer creation write branch links; billing summary and inventory reports write `report.viewed` audit rows. Operator CLI: `legacy-report --org <slug>` (dry run) and `legacy-apply --org <slug> --plan plan.json` (needs owner confirmation plus a per-person `confirm`); `grant-role` refuses retired roles.

## 6. Frontend functionality

* **Users & access** (`/access`, Owners and delegates): searchable, filterable list; Add person (find an account by exact e-mail, role and branch choice, the role list shows only what the person may grant); person panel with all access, per-membership and all-access suspend, reactivate and revoke each behind a confirmation, Staff-administration grant and revoke (Owner), access history (Owner), staff-record note.
* **Legacy accounts** (`/access/legacy`, Owner): dry-run list, per-person confirmation, branch choice where needed, apply, result summary.
* **Manager workspace and branch switcher:** a Manager with several branches gets "All my branches"; role labels use the four-role vocabulary; retired roles are marked "(retired)".
* **Customer lookup** while booking: exact phone check, minimal result, add to this branch.
* **Team screens:** contact details hidden when the server withholds them; delegates see Staff administration only.
* Layout checked on a desktop and a phone-sized viewport (list and legacy screens were rebuilt as stacked cards after the phone check found controls outside the screen).

## 7. Branch and tenant isolation

Unchanged tenant and branch guarantees (every table RLS-enabled and forced; backend sets a transaction-local identity under the restricted role). Added: delegate rules are enforced in the database (their own branch only, Staff memberships only, never themselves, never Manager/Owner/delegation rows); retired roles cannot be assigned by the application; customers are branch-limited by RLS; access history rows are Owner-only by RLS. Proven by `test_role_access_database.py`, `test_rls_isolation.py`, `test_access_api.py` and the live access suite.

## 8. Delegation design

One technical role, granted by an Owner only, one grant per branch, carrying exactly `user.manage_staff` and `user.read`. It lives only while the Manager access it belongs to is active (migration 0009: suspended, reactivated and revoked together with it; see the acceptance report). It can only reach roles flagged `grantable_by_delegate` (today only Staff). The grant ceiling from S-1 still applies. A delegate cannot change their own access, cannot touch Owners, Managers or other delegations, cannot see access history, and cannot act in other branches. The Owner can revoke the grant at any time (confirmation required in the UI).

## 9. Customer visibility

The directory shows a Manager only customers linked to their branches (booked, billed, created or associated). For duplicates, an exact phone or e-mail lookup returns first name, last initial, last four-or-fewer phone digits and whether the customer is already in the caller's branches. Linking needs the exact details again, so a customer cannot be pulled in by ID alone. Accountant-style callers without booking rights cannot look up.

## 10. Legacy migration tooling

Dry run first, nothing changes until the Owner confirms each person and chooses branches. Applying creates Manager access (at the chosen branches) and revokes the old Receptionist/Accountant membership (kept, status `revoked`, audit rows written). Skipped or already-revoked rows are reported. Available as an Owner screen and as operator CLI commands. **Not run on any hosted or real data.**

## 11. Test results

| Check | Result |
|---|---|
| Backend lint, format, mypy | ruff lint clean, 173 files formatted, mypy clean (172 files), secret scan clean |
| Backend pytest (full) | 997 tests collected. Full run: 996 passed, 1 failed (349 s). The failure was `test_staff_api.py::test_contact_details_are_hidden_from_everyone_but_organization_wide_staff_managers`, whose old expectation (a Manager never sees staff contact details) contradicts decision D-13; it was rewritten to the approved rule (own-branch Manager sees contact; a role without `staff.contact.read` does not) and passes. The full suite was not re-run end to end after that one test edit; the file (18 tests) was re-run and passes. |
| Frontend typecheck, tests | TypeScript clean; Vitest 214 of 214 passed (14 files) |
| Live browser suite on a clean local stack (real FastAPI + PostgreSQL + production bundle) | Run 1: 57 passed (desktop and mobile layouts, flows, mobile billing and stock) until the access spec stopped on a test-selector mistake (the filter dropdown matched first). After fixing the selector and rebuilding the list as cards: `access.spec.ts` 11 of 11 passed on the same stack (10 in one run, the legacy test re-run alone after its fix). The full desktop+mobile run was not repeated end to end after the last test-only fixes. |
| Earlier live-suite failures and their causes | The seeded live customer had no branch link (invisible by design): seed fixed. Controls spilling outside the phone viewport: screens rebuilt. Timing of an API check right after a UI click: made a poll. A re-run on a dirty stack (flow test 3): not a defect. |
| Frontend lint, format, build, `npm run test:e2e` (mocked browser) | typecheck clean; oxlint: 0 errors (2 existing fast-refresh warnings in shadcn components); prettier clean (after formatting the new/edited files); production build succeeds; mocked browser suite 10 of 10 passed. These were run individually, not through `check-all.ps1` (its backend step stalled at about 40% for over an hour for a reason I could not identify, while the identical suite later ran to the end in 6 minutes; I stopped it. Worth a look if it recurs). |

Test changes were additive or driven by the decisions (customer branch links in fixtures; counts for 67 tables and 62 owner permissions; the route registry golden regenerated for the 18 new routes). No test was weakened or deleted to pass.

## 12. Known limitations

1. **Identity honesty (unchanged from S-1):** the database actor identity is set by the backend after it verifies the token; PostgreSQL does not verify it. The restricted role can set its own identity setting, so a compromised backend could impersonate.
2. **No invitations.** Add person only finds accounts that have already signed in. Enumeration of e-mails is limited to user administrators and every lookup is audited.
3. **Suspension is next-request, not instant session kill.** Ending issued tokens needs the identity provider.
4. **Manager financial limits (D-04):** Managers keep discount, price override and refund override permissions; limits bind only holders without them. Documented as decided.
5. **Staff contact masking is API-level.** The database returns the contact columns to any `staff.read` holder.
6. **Legacy suspended memberships** cannot be re-assigned, though existing ones keep working. Operator raw SQL can still assign a retired role.
7. A delegate sees only Staff memberships in the list; suspending a login does not change the separate staff record (set it inactive in Team).
8. Malayalam strings fall back to English for the new screens.

## 13. External dependencies

* Identity provider admin API for invitations and for ending sessions (service credentials must stay on the server, never in the frontend).
* A hosted-database migration run (`0008`) and, afterwards, the legacy dry run on the real organization: operator actions, not done here.

## 14. Remaining owner actions

1. Review this report and the diff; say whether to commit (nothing is committed).
2. Decide RR-02 (invitations through the identity provider) and RR-03 (session ending).
3. After approval, run the migration against the hosted development database yourself or ask for it; then run `legacy-report`, decide each person's mapping and apply on the Legacy accounts screen.
4. Credential rotation, repository privacy confirmation and push approval remain open from earlier phases (see project status).
5. Confirm the D-04 wording is acceptable (Managers keep financial overrides).

## 15. Files changed

75 paths in the working tree (modified and new), all uncommitted. Backend: migrations `0007` and `0008`, `core/permissions.py`, `models/{role,customer_link}.py`, `schemas/access.py`, `services/{access,customer_directory,legacy_access,staff,billing,portal_admin}_service.py`, `endpoints/{access,customer_directory,staff,appointments,inventory}.py`, `router.py`, `cli.py`, `sql/verify_rls.sql`, and tests (`test_role_access_database`, `test_access_api`, `test_role_access_migration`, `test_legacy_cli`, the S-1 suites, `authz/` goldens, helpers and edited existing suites). Frontend: `components/access/*`, `pages/access/*`, `pages/access.test.tsx`, `services/accessService.ts`, `types/access.ts`, `i18n/locales/en.access.ts`, navigation, routes, permissions, branch switcher, booking and team screens, `e2e-live/access.spec.ts`, `layout.spec.ts`, `support.ts`, `playwright.live.config.ts`. Tooling: `scripts/live_stack.py`. Docs: this report, the role-rework documents, DATABASE_SCHEMA, SECURITY_ARCHITECTURE, DATABASE_MIGRATIONS, TESTING, OPEN_QUESTIONS. Use `git status` for the exact list.

## 16. Git status and commit information

Branch `main`, HEAD `b0d00b8` (equal to `origin/main`), 75 uncommitted paths (38 modified, 37 untracked). No commit, push, branch, tag or deployment was made.

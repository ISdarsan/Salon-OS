# Phase 9 final acceptance report — complaints and customer reviews

Date: 2026-11-19 · Branch `main`, HEAD `d58f4bb` (Phase 8, accepted and committed locally) · Phase 9 is **uncommitted**.
Nothing was pushed, deployed or run against a hosted system. No secret was read, printed or stored; `.env` files and
credentials were not touched. Migrations 0001–0011 are unchanged (`git diff HEAD -- backend/alembic/versions` shows only
the new file `2026_11_27_1000-0012_complaints_reviews.py`).

**Overall: PASS (local), pending the owner's acceptance.** Phase 10 has **not** been started.

## A. Implemented functionality

* **Customers** (portal `/customer/feedback`): submit a private complaint (configurable categories, optional related
  visit, branch), follow its status, read customer-visible replies and the resolution, add information, reopen within
  the window; rate completed visits (1–5 stars + text), edit once within 24 hours (the original is kept), withdraw
  (never delete), read management responses; see the same external public-review link as every other customer.
* **Management and staff** (`/complaints`, `/reviews`, `/feedback/settings`): complaint list with search and filters
  (branch, status, priority, category, assignee, unassigned, overdue, date range), summary counts, detail with the
  conversation (internal notes clearly marked and kept apart from customer-visible messages), assignment to staff of
  the complaint's branch, priority / due date / category, validated status moves with a mandatory resolution or
  reason, history; log a complaint for a walk-in (`submitted_via = 'staff'`); review list with rating / branch /
  service / staff / status / low-rating / text / date filters, moderation with mandatory reasons and history,
  management responses, and opening a complaint from a review (always a person's decision); Owner settings for the
  public review link (organization and branch), the reopen window and the complaint categories.
* **Notifications** through the existing in-app mechanism (no provider): complaint submitted, assigned, status
  changed, information requested, resolved, customer reply, review submitted (low ratings titled as such), management
  response. No notification carries complaint or review text; moderation notifies nobody.
* **Audit** events for every meaningful action (ids, states and ratings only, never free text).

Design, decisions and interpretations: `docs/architecture/PHASE9_DESIGN.md`. Owner decisions D1–D12 are recorded as
T-75…T-86 in `OWNER_DECISIONS.md`.

## B. Database (migration `0012_complaints_reviews`, additive)

Nine tables (87 tables in total), all with composite tenant keys, **RLS enabled and forced**:
`feedback_settings`, `feedback_branch_settings`, `complaint_categories`, `reviews`, `complaints`, `complaint_messages`,
`complaint_status_history`, `review_responses`, `review_moderation_history`. Sixteen permissions added to five roles
(nothing removed). Six `SECURITY DEFINER` helper functions and seven guard/history triggers. Messages, responses and both
history tables are append-only; the history tables have no INSERT grant (written by triggers); the application role has
no DELETE or TRUNCATE anywhere. Downgrade is clean without data and **refuses** while any complaint, review, branch
link or customized setting exists. Full description: `DATABASE_SCHEMA.md` §6k, `DATABASE_MIGRATIONS.md`.

## C. API (31 new routes, all under `/api/v1/organizations/{organization_id}`)

| Area | Routes |
|---|---|
| Customer complaints | `GET /portal/complaint-categories`, `POST /portal/complaints`, `GET /portal/complaints`, `GET /portal/complaints/{id}`, `POST …/messages`, `POST …/reopen` |
| Customer reviews | `GET /portal/reviews/eligible`, `GET /portal/review-link`, `GET\|POST /portal/reviews`, `PATCH /portal/reviews/{id}`, `POST …/withdraw` |
| Complaint management | `GET\|POST /complaint-categories`, `PATCH /complaint-categories/{id}`, `GET /complaints`, `GET /complaints/summary`, `POST /complaints`, `GET\|PATCH /complaints/{id}`, `POST …/assign`, `POST …/status`, `POST …/messages` |
| Review management | `GET /reviews`, `GET /reviews/{id}`, `POST …/moderate`, `POST …/responses`, `POST …/complaint` |
| Settings | `GET\|PUT /feedback-settings`, `PUT /feedback-settings/branches/{branch_id}` |

Every route is classified in `tests/authz/route_registry.json` (the registry test fails on an unclassified route);
**none is public and none is a "member-only" exception**: every route needs a permission in the organization, and the
service and database re-check it at the record's branch.

## D. Permissions (16 new, none removed)

Owner: all 16 · Manager: `complaint.log|read|read_involved|manage|resolve|note`, `review.read|read_about_me|moderate|respond`
· Front desk: `complaint.log`, `complaint.read` · Staff: `complaint.read_involved`, `complaint.note`,
`review.read_about_me` · Customer: `complaint.submit|read_own`, `review.submit|read_own`. The role bundle golden files
changed by additions only (verified: no removed permission). The permission matrix is in `PHASE9_DESIGN.md` §6.

## E. Security verification against the ten required checks

| # | Requirement | Evidence (test) |
|---|---|---|
| 1 | Customer A cannot access Customer B's complaints | `test_customer_isolation_between_customers` (404 on read, message, reopen); database: `test_customers_cannot_submit_forged_complaints` |
| 2 | Customer A cannot modify another customer's review | `test_only_the_customer_can_edit_or_withdraw_their_review`; database: `test_review_updates_follow_who_may_change_what` (other customer: 0 rows) |
| 3 | Manager A cannot access an unassigned branch | `test_a_manager_never_reaches_another_branchs_complaints` (list, detail, summary, status, assign, notes, with a `branch_id` parameter trick), `test_moderation_is_limited_to_authorized_people_and_branches` |
| 4 | Staff cannot read private management notes | `test_staff_see_only_the_complaints_they_are_involved_in`; database: `test_internal_notes_are_invisible_to_customers_at_the_database_level` |
| 5 | One organization cannot reach another's data | `test_another_organization_cannot_reach_the_complaints` (403 on every route family), RLS tests, composite-key test |
| 6 | Cross-branch assignment is rejected | `test_cross_branch_assignment_is_rejected`; database: state-machine test |
| 7 | Unauthorized moderation is rejected | `test_moderation_is_limited_to_authorized_people_and_branches`; database: customer, manager-as-editor and wrong-state cases |
| 8 | Customers cannot manipulate moderation status | unknown fields rejected (422), the trigger forces PENDING (`test_a_review_row_cannot_be_forged_through_the_database`), `only a moderator can change the moderation status` |
| 9 | Audit history cannot be silently changed | append-only tests (even the table owner is refused), no INSERT/UPDATE/DELETE grants on history tables |
| 10 | Closed or deleted records follow the retention rules | closed complaints are read-only and refuse messages; no DELETE or TRUNCATE privilege on any new table (catalog test); nothing is deleted automatically |

Also verified: the public review link is identical for every customer and rating (`test_the_public_review_link_is_identical…`),
internal notes never appear in anything a customer can fetch (API and browser), and the staff view of reviews carries
no customer name.

## F. Tests and results

All commands run from `d:\SalonOS`; every number below was produced by a real run in this session.

| Check | Result |
|---|---|
| `powershell -File scripts\check-all.ps1` (unmodified, `REQUIRE_DB_TESTS=1`): secret scan, backend ruff / format / mypy, backend pytest, frontend lint / format / tsc / Vitest / mocked browser tests / production build, build credential scan | **exit 0**, "All checks passed.": secret scan clean; backend ruff, format and mypy (206 source files) clean; backend **1130 passed**, 0 skipped (1081 before Phase 9, +49); Vitest **255 of 255** (234 before, +21); mocked browser tests 10 of 10; production build and build credential scan clean |
| New backend tests: `test_complaints_api.py` 20, `test_reviews_api.py` 14, `test_feedback_database.py` 13, `test_feedback_migration.py` 2 | 49 new, all pass |
| Existing tests adjusted (counts and revision pins only, nothing weakened): `test_schema_constraints.py` (Owner permissions 81 → 97), `test_rls_isolation.py` and `verify_rls.sql` (78 → 87 tables), `test_phase7_migration.py` (+16 permissions), `test_payroll_payments_migration.py` (pins revision 0011), authz goldens (additions) | pass |
| New frontend tests: `src/pages/feedback.test.tsx` | 21 |
| Live suite on the real local stack (real Chromium, FastAPI, PostgreSQL with RLS and the 0012 triggers; only the identity provider is a stand-in): `e2e-live/feedback.spec.ts` adds 6 flows | **94 passed** (88 before, +6), exit 0, on a freshly rebuilt production bundle |
| Migration upgrade, downgrade refusal with data, clean downgrade and re-upgrade | pass (`test_feedback_migration.py`; earlier migration tests unchanged) |
| Model vs migration parity (`test_models_match_the_migration`) | pass |

Performance: complaint and review lists are paginated (default 25 in the UI, maximum 200), counted with a single
subquery and fed by indexes on `(organization_id, branch_id, status)`, `(organization_id, customer_id)`,
`(organization_id, assigned_staff_id)`, `(organization_id, submitted_at)` and the review equivalents; names are fetched
in batches (no per-row queries). No load test was run; Phase 10 will document reporting performance.

## G. Defects found during verification and fixed

1. **Delegated Staff administration broke** (`test_access_api`): the Staff role gained permissions a Manager-delegate did
   not hold, and the anti-escalation guard refused the grant. Fixed by giving the Manager bundle
   `complaint.read_involved` and `review.read_about_me` (adds nothing a Manager cannot already see); the guard is unchanged.
2. A status change to the **same** status was silently accepted for complaints and reviews; it is now refused (409).
3. Values set by **triggers** (`edited_at`, `reopen_count`, `resolved_at`) were stale in the response of the same request;
   rows are refreshed after the write and reads use `populate_existing`.
4. A route that returns the review link was first a "member" exception; it now requires the customer's review
   permission, so the set of permission-less routes is unchanged.
5. **Frontend:** an open complaint sheet disappeared (and forms lost their "Saved." confirmation) while the list
   reloaded; sheets and forms now keep the last loaded data (`useKept`). The live browser test found the settings case.
6. Test-side corrections (wrong expectation about which defence fires first: column grants and BEFORE triggers answer
   before RLS; a reason shorter than 3 characters; setup rolled back by an expected failure).
7. An existing customer-portal test (`phase5.test.tsx`, "nothing changes until the salon agrees") asserts that no text on
   the page matches `/fee|deposit|penalty/i`; the new tab label "Feedback" contained "fee". The label is now
   "Complaints & reviews"; the existing test was **not** changed.
8. Tooling note: Vitest fails from Git Bash on this machine ("failed to find the runner"); it runs correctly from
   PowerShell, which `check-all.ps1` uses.

## H. Known limitations

* No SLA timers, escalation or breach notifications (D10; `due_at` is stored only). No evidence uploads (D12). No
  compensation, refund or redo in this module (D5). No public page or automatic publishing (D6).
* Staff see a review only after a moderator publishes it, so a staff member sees nothing before moderation.
* A customer who is not linked to an account cannot self-submit (D9: staff log it for them). A customer with no
  customer record yet is linked through the existing Phase 5 account-link process.
* Dates are shown in the viewer's locale (English strings only); the date filters use UTC day boundaries (branch time
  zones are a Phase 10 reporting concern).
* The Owner holds every permission by role design, so an Owner can in principle act as a customer only if they have a
  customer record of their own (none exists by default; they receive a 404).
* 0012 has never run on a hosted database.

## I. Unresolved decisions (not blocking)

**Unresolved owner decisions (documented, none implemented by assumption):** P9-01 SLA, escalation and compensation
limits; P9-02 written complaint/refund/redo policy; P9-03 where public reviews go (provider and per-branch links, and
when to ask customers); the review moderation policy (P9-06). Also open: P9-04 customer-facing wording of statuses;
P9-05 evidence with consent. Current behaviour of each is in `OPEN_QUESTIONS.md`.

## J. Git status at the time of this report

`main`, HEAD `d58f4bb9688892cab3beab4f69ca2b49665ad106` (Phase 8). Nothing staged, committed, pushed or deployed. The
uncommitted Phase 9 changes are listed by `git status`; they consist of migration 0012, backend models / schemas /
services / routes / tests, frontend types / services / pages / tests / strings / routes / navigation, the live-stack
persona and live spec, the authz goldens (additions) and documentation. **Phase 10 has not been started** and no commit
is made without the owner's approval.

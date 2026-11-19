# Role Rework: S-2 Readiness Report

> **Status: PLANNING AND REVIEW ONLY. No implementation was performed.** Prepared 2026-11-18. Companion: [ROLE_REWORK_OWNER_DECISIONS.md](ROLE_REWORK_OWNER_DECISIONS.md) (all 17 decisions, recommended package, risk register, migration implications, approval checklist). Nothing here approves any business decision; every owner decision is `NOT YET DECIDED`.

## 1. Repository state (inspected, nothing changed)

| Check | Result |
|---|---|
| Branch / HEAD | `main`, `b0d00b84d8802d4f4b4429a9d82c4585e05b223a` ("Phase 7: inventory management") |
| Remote | `origin/main` is the same commit after a fetch (0 ahead, 0 behind) |
| Approved S-1 changes | **Present, uncommitted**: 8 modified tracked files and 15 untracked entries (23 total), exactly the approved set (migration `0007_access_hardening`, S-1 tests and registry data, the portal-settings fix, docs, and the four `ROLE_REWORK_*` documents from before this task) |
| Unexpected files or changes | **None**. No frontend change, no env, credential, workbook or state file |
| Local test environment | running on the S-1 code (web 200, API 200) |
| Reset, clean, stash, commit, push | **None performed** |

## 2. Documents and code inspected

`ROLE_REWORK_PROPOSAL.md`, `ROLE_REWORK_ENDPOINT_INVENTORY.md`, `ROLE_REWORK_S1_TEST_REPORT.md`, `ROLE_REWORK_S1_FINAL_REVIEW.md`, `OPEN_QUESTIONS.md`, `OWNER_DECISIONS.md` and `USER_ROLES_AND_PERMISSIONS.md` (for recorded decisions); code: `app/cli.py`, `app/api/deps.py`, `app/core/permissions.py`, `app/services/billing_service.py`, `staff_service.py`, `portal_admin_service.py`, `portal_service.py`, `inventory_service.py` (transfer checks), the S-1 migration, `tests/authz/*.json`; frontend `lib/permissions.ts`, `config/navigation.ts`, `features/branch/*`, `components/navigation/BranchSwitcher.tsx`; and, from a freshly migrated scratch database (deleted afterwards), the live RLS policies on memberships, staff and branches and the definer function `can_access_staff` / `can_read_profile`.

## 3. Discrepancies: documents versus code (reported, not corrected)

| # | Document statement | Actual code or S-1 outcome | Consequence |
|---|---|---|---|
| 1 | Proposal 9.7 and F-07: own-record checks require "an active membership of the **matching role**" | Final S-1 rule is **permission-based** (RR-01 resolved); Section 18 and the final review state it, but 9.7 still reads as role-based | Stale wording in 9.7 |
| 2 | Proposal D-08 default: "as today (per-branch rows, **no combined view**)"; 7.4 presents "All my branches" as new | The frontend **already** offers "All branches" (no selection means all accessible); 7 pages require one branch | The D-08 default is wrong; corrected in the decisions document |
| 3 | Proposal 9.4: "`user.read` made branch-aware" | `memberships_select` and `can_read_profile` are **already** branch-aware. What is not: the **write** rules | Understates the S-2 database work |
| 4 | Proposal 9.6: "`staff.manage` honoured at branch scope (`can_access_staff` already exists for reads)" | True for reads, but **all six write policies** on `staff_members`, `staff_branch_assignments`, `staff_designations` and the memberships write policies require an **organisation-wide** grant | Branch-aware writes are new database work, not a flag |
| 5 | Proposal 4.4 and the inventory totals: 168 named permission routes, 8 without | Audit-time snapshot. The registry now: 176 routes = 136 route-guarded + 5 handler + 28 service (169 named) + 7 documented exceptions (2 public, 3 authenticated, 1 self, 1 member) | The inventory carries a post-S-1 note; totals are historical |
| 6 | Proposal F-05: "32 further routes enforce permissions only inside services" | 33 are enforced outside the route dependency now (5 handler + 28 service) after the portal-settings route was classified | Minor |
| 7 | Proposal D-07 lists no existing question | Same as already-open **P4-12** | Cross-referenced in the decisions document |
| 8 | Proposal 9.2(d) (legacy roles refused) and 9.2c ("only an Owner may assign `branch_manager`") | Not in S-1 by design (Section 18 explains); both are S-2 work (below) | Expected |
| 9 | S-1 test report, first run figures | Superseded in places by the final review (banner added) | Documented |

**No document claims something about S-1 that the code contradicts** other than items 1 to 3 above. Role bundles and the 176-route matrix still equal `HEAD` except `GET /portal-admin/settings` (verified in S-1 and by the registry tests).

## 4. D-01 to D-17 review

Full per-decision analysis (question, current behaviour, proposal, options, recommendation, consequences, impact, migration, dependencies, deferral) is in the decisions document, Section B. Summary:

| ID | Topic | Recommended (not approved) | Changes anything? | Defer safely? |
|---|---|---|---|---|
| D-01 | Four roles; retire two | A flag, nothing deleted | Yes (assignment) | Yes |
| D-02 | Map existing memberships | A dry run, per person | Yes (S-5) | Yes until S-5 |
| D-03 | Role key | A keep, relabel | Label only | Yes |
| D-04 | Manager financial controls | A keep, C later | No | Yes, but limits then bind nobody |
| D-05 | Manager manages Staff | B delegated, own branch | Yes | Yes |
| D-06 | Delegation | B1 one role | Yes | With D-05 |
| D-07 | Customer visibility | A if one business | No | Yes |
| D-08 | Multi-branch Manager | A | No (wording) | Yes |
| D-09 | Staff-entered usage | A | No | Yes |
| D-10 | Deactivation | A | API/UI | Partly (needed for S-3) |
| D-11 | Approval thresholds | A | No | Yes |
| D-12 | Manager audit view | A | No | Until S-4 |
| D-13 | Staff contact | B | API rule | Yes |
| D-14 | Branch settings | A | No | Yes |
| D-15 | Exports | A | Audit rows | Partly |
| D-16 | Privacy access | A | No | Yes |
| D-17 | Customer invoices | B later | Later feature | Yes |

**Obsolete decisions: none.** Refined by S-1 or this review: D-04 (limits bind nobody who bills after retirement), D-05/D-06 (database write rules are organisation-wide today; S-1 guard ceiling tested), D-08 (switcher already has "All branches"), D-10 (own-record access now ends on suspension; self-suspension and last-owner refused), D-12 (S-1 access audit visible to branch audit readers), D-03 (role keys are now also in immutable audit history).

## 5. Recommended owner decision package

See decisions document Section C. In one sentence: **Manager is the single branch operator; Owner keeps everything organisation-wide; the only new Manager authority is Owner-granted Staff administration in their own branch; everything else keeps today's behaviour.** Only D-01, D-05, D-06, D-10, D-13 and D-15 change behaviour; the rest are confirmations. It is a proposal, not an approved configuration.

## 6. Decision dependencies

Dependency map, unsafe combinations (11 listed) and stage prerequisites: decisions document Section F. Key chains: **D-05 -> D-06 -> S-2 delegation**; **D-01 -> D-02 -> S-5** (and the legacy workspaces must stay until S-5 finishes); **D-04 -> D-11 -> a later approval workflow**.

## 7. S-2 technical scope

### 7.1 Gate

S-2 builds on migration `0007`, which is **uncommitted**. **S-1 must be committed first (your call) and 0007 must not be edited afterwards.** S-2 would be a new migration revising it.

### 7.2 Recommended stage boundaries (safest)

S-2 as one stage is larger than it needs to be. Recommended split:

| Sub-stage | Content | Needs | Behaviour change |
|---|---|---|---|
| **S-2a** (own migration, `0008`) | `roles.is_assignable`; flag legacy roles false; guard refuses **new** legacy assignments by application callers; operator `grant-role` refuses them | **D-01 only** (and D-03 label if approved) | Only: legacy roles cannot be newly assigned |
| **S-2b** (own migration, `0009`) | New permission(s); delegation role(s); `roles` flag for roles a delegate may grant; memberships write rules made branch-aware; guard rules for non-owner actors | **D-05 and D-06** | **None for anyone**: nobody holds the new right until you grant it |
| **S-3** | Branch-aware **staff** writes (RLS plus API), user-management API with an **invitation design**, contact rule (D-13), export audit (D-15) | D-05, D-06, D-10, D-12, D-13, D-15 | Yes |
| **S-4** | Users and access screens, audit screen, workspace consolidation, wording | D-01, D-08, D-10, D-12 | Yes |
| **S-5** | Membership mapping tool, flag finalisation, remove legacy constants and fixtures | D-02 and hosted-data check | Yes |

Both S-2 sub-stages add **no routes** (the registry stays at 176), which is a useful invariant to test.

### 7.3 Exact schema and data changes (S-2a and S-2b)

| # | Change | Stage | Conditional on |
|---|---|---|---|
| 1 | `roles.is_assignable boolean NOT NULL DEFAULT true`; set `false` for `receptionist` and `accountant` | S-2a | D-01 |
| 2 | Guard function (replaced via `CREATE OR REPLACE`): for **application** callers refuse a new membership, a role change or a reactivation into a non-assignable role | S-2a | D-01 |
| 3 | Operator CLI `grant-role` refuses non-assignable roles with a clear message (application code in the operator tool) | S-2a | D-01 |
| 4 | New permission `user.manage_staff` (create, change, suspend Staff-role memberships in the caller's branches); Owner bundle gains it | S-2b | D-05 |
| 5 | Delegation role `delegate_staff_admin` (branch-scoped only; bundle: `user.manage_staff`, `user.read`) | S-2b | D-06 |
| 6 | A second `roles` flag: "may be granted by a non-owner" (true for `staff` only). It lets one rule express "only the Owner assigns Owner, Manager, delegation and legacy roles" | S-2b | D-05/D-06 |
| 7 | `memberships_insert` and `memberships_update` policies replaced: today `has_permission(org, NULL, 'user.manage')` (organisation-wide only); add a branch path: `branch_id IS NOT NULL AND has_permission(org, branch_id, 'user.manage_staff') AND the role is flagged grantable` | S-2b | D-05/D-06 |
| 8 | Guard function additions for non-owner actors: may only create or change memberships whose role is flagged grantable; **may only suspend or revoke memberships of a grantable role** (S-1 deliberately did not restrict reductions because the database rules only let organisation-wide owners write; widening the write rule makes this rule mandatory); ceiling and self-edit rules stay; non-owners can never assign a delegation role | S-2b | D-05/D-06 |
| 9 | Model `app/models/role.py` mirrors the new columns (the autogenerate parity test requires it); permission constants in `core/permissions.py` and the frontend mirror | both | |

**Not changed:** `has_permission`, `has_permission_anywhere`, `is_own_staff`, `is_own_customer`, the audit triggers, any Owner or Manager permission, and the six role bundles other than the Owner gaining the new permission.

### 7.4 Existing functions and policies affected

`guard_membership_change` (replaced), `memberships_insert`, `memberships_update` (replaced), the `roles` table and model, `app/cli.py` (`grant-role`), `core/permissions.py` and `frontend/src/lib/permissions.ts`. Everything else in the S-1 safeguards is untouched.

### 7.5 Required tests

* **Migration:** upgrade from 0007 with legacy data; bundles, memberships and audit rows unchanged; downgrade restores the S-1 guard and policies; re-upgrade; the downgrade **refuses with a clear message** if any membership still uses the delegation role (never silently deletes).
* **Guard (as the restricted role):** legacy role refused for application callers on insert, role change and reactivation; operator raw SQL unaffected; a delegate can create or change **Staff** memberships at their own branch only; cannot do it at another branch, organisation-wide, for Manager, Owner, delegation or legacy roles, for themselves, or by suspending or revoking a non-grantable membership; ceiling and last-owner rules still hold.
* **Database matrix for memberships writes:** Owner, Manager, delegated Manager at branch A, delegated Manager at branch B, multi-branch Manager delegated at A only, Staff, Customer, another organisation's Owner, suspended and revoked delegates.
* **Registry and approved matrices:** regenerate `role_bundles.json` deliberately (Owner gains one permission) and confirm the **route matrix is unchanged** (no routes added or re-guarded).
* **Regression:** full `check-all.ps1`, the 53-test live browser suite on the new migration, `sql/verify_rls.sql` including its structure check.

### 7.6 Potential breaking changes (all expected, listed so none is a surprise)

* `tests/test_schema_constraints.py` asserts the Owner has exactly 60 permissions; Owner bundle golden (`role_bundles.json`); possibly `test_phase7_rls` "roles carry exactly the documented permissions".
* `grant-role` refuses legacy roles (operators who still type `receptionist` get an error). Test fixtures that grant legacy roles through **raw SQL (11 files)** keep working because the operator SQL path is not restricted.
* Frontend `Perm` mirror and its test when permissions are added.
* A hosted database has not received 0007 either; nothing hosted exists to break.

### 7.7 Rollback

Each sub-stage is its own migration with a tested downgrade: restore the previous guard body and policies, drop the added columns, roles and permission rows only if unreferenced, and fail loudly otherwise. Memberships created by a delegate are ordinary rows and remain. Audit rows are never removed.

### 7.8 Work that should NOT be in S-2

| Work | Move to | Why |
|---|---|---|
| Branch-aware **staff** write rules (`staff_members`, assignments, designations) | **S-3** | A staff record has **no branch column** at insert time, so a branch-scoped rule cannot judge it; the creation flow (staff record plus branch assignment atomically, or a pending state) must be designed together with the API |
| User-management API, **invitations** | **S-3** | `can_read_profile` only reveals profiles that already have a membership the viewer can read, so **nobody can currently find a person with no membership**; a delegate adding a new staff login needs an invitation mechanism (a new table or a hosted-provider invite). This is a design gap that affects whether D-05 is useful |
| Contact-detail rule (D-13), export audit (D-15) | S-3 | API behaviour |
| Frontend (workspaces, Users screen, audit screen) | S-4 | |
| Mapping tool, removing legacy constants and workspaces | S-5 | |
| Manager bundle changes (D-04 B/D), customer visibility rewrite (D-07 B/C), staff-proposed usage (D-09), customer invoices (D-17), approval workflow | separate, later | Not role-rework; own decisions and tests |

## 8. Risks and unresolved questions

Full register: decisions document Section D (18 risks). Open items you should know:

1. **S-1 is uncommitted**; S-2 should not start on top of an uncommitted migration.
2. **Invitation design (S-3)** is unresolved and may limit what a delegate can do.
3. **Staff record creation without a branch** needs an atomic or pending design (S-3).
4. **D-04:** limits bind nobody who bills after retirement unless an approval workflow is built.
5. **Hosted data unknown:** legacy membership counts and scopes, staff or customer records linked to logins without the self-service permissions. Not inferred. Read-only queries exist (proposal Appendix A, final review Section 3).
6. **The database still does not verify caller identity independently of the backend** (S-1 limitation); unchanged by S-2 and affects trust in delegated administration.
7. **P3-02 (franchise restrictions)** is unanswered and decides D-07.
8. **P5-03** (privacy, retention, what a customer export must contain) is unresolved and touches D-16/D-17.
9. The local test environment's `reception@` and `accountant@` accounts and the acceptance-test fixtures will need updating in S-5 (outside production data).

## 9. Files created or modified in this task

| File | Action |
|---|---|
| `docs/development/ROLE_REWORK_OWNER_DECISIONS.md` | **created** (new, untracked) |
| `docs/development/ROLE_REWORK_READINESS_REPORT.md` | **created** (this file; new, untracked) |

No other file was created, modified, deleted or moved. Scratch inspection scripts were written only to the session scratchpad outside the repository.

## 10. Confirmation: no implementation

* **No** application code, SQL, test, frontend, migration (including `0007`), historical migration, role definition or permission bundle was modified.
* **No** S-2 and **no** Phase 8 work was started.
* **No** hosted Supabase access, secret inspection, or business document access.
* **No** commit, push, deploy, reset, clean or stash.
* **No** business decision was made on your behalf: all 17 are `NOT YET DECIDED`; recommendations are labelled as such.

Waiting for your explicit approval of the owner decisions (Section G of the decisions document) before starting S-2.

# Role Rework: Consolidated Owner Decisions (D-01 to D-17)

> **Update:** the owner's master role & access assignment fixed decisions D-01 to D-17 and they were implemented locally (see `ROLE_REWORK_FINAL_DELIVERY_REPORT.md`). The text below is the original decision paper, kept as the record of options.
>
> **Original status: FOR OWNER DECISION. Every decision below was `NOT YET DECIDED`.** Recommendations are advice, not approved business requirements, and nothing here has been implemented beyond the already-approved, uncommitted S-1 hardening. Prepared 2026-11-18 from the code and documents in the repository (`HEAD b0d00b8` plus the approved S-1 working-tree changes).
> **How to answer:** use the checklist in Section G (one line per decision), or write in the approval box under each decision. Status words: **APPROVED**, **REJECTED**, **DEFERRED**, **NEEDS CLARIFICATION**, **NOT YET DECIDED**.
> **Facts not available to me:** what exists in any hosted database (number of Receptionist or Accountant accounts, who is linked to what). I never connect to hosted systems, so every such figure below is **UNKNOWN**. A read-only query for an operator is in [ROLE_REWORK_PROPOSAL.md](ROLE_REWORK_PROPOSAL.md) Appendix A and [ROLE_REWORK_S1_FINAL_REVIEW.md](ROLE_REWORK_S1_FINAL_REVIEW.md) Section 3.

---

## A. Executive summary

**What is changing.** You told us the salon has four kinds of people: **Owner, Manager, Staff, Customer**, and that reception, cashier and accounting are *responsibilities* the Manager carries out. The system today has six roles. Two of them, **Receptionist and Accountant, hold nothing a Manager does not already hold** (every one of their 21 and 13 permissions is also a Manager permission), and both can be given organisation-wide reach, which your model forbids for a Manager.

**Why it matters.** More important than the two extra roles: **there is no way to manage access in the product at all.** No screen or API invites a manager, adds a staff login, assigns a branch, changes a role, or suspends a person; only a command-line tool run by an operator can grant a role. Every write rule for memberships and staff is "organisation-wide owner only" in the database, so a branch-scoped Manager *cannot* administer anyone, even if you wanted them to.

**What is already done (S-1, approved, uncommitted).** The safety rules that must exist before delegating access: nobody can change their own access, the last owner cannot be removed, nobody can grant more than they hold, every access change is audited by the database, and own-record access ends when a membership is suspended. Roles and permissions were not changed.

**What approval is needed.** The 17 decisions below. The main ones: **D-01** (retire Receptionist and Accountant), **D-04** (what financial controls a Manager keeps), **D-05/D-06** (may Managers manage Staff, and how you grant that), **D-07** (do Managers see every customer or only their branches'). Others have safe defaults that change nothing if you leave them undecided. **Nothing in S-2 to S-6 starts until you approve** the decisions each stage needs (Section F).

**Three things this review found that you should know before deciding:**
1. **D-04 has a hidden consequence.** The discount and refund *limits* you may set later bind only people who lack the override rights. The Manager holds both overrides, and the Receptionist (the only role the limits would have bound) is being retired, so **a limit would bind nobody who bills**. If you want real control above a limit, an owner-approval workflow is needed, and none exists yet.
2. **D-05/D-06 need a database change.** A Manager at one branch cannot write memberships or staff records today (all those rules require an organisation-wide grant). Delegation therefore needs new, carefully tested database rules (planned for S-2/S-3), not just a new role.
3. **D-08 was described incorrectly in the proposal.** The product already offers an "All branches" selection to anyone with more than one branch; the proposal assumed it did not (details in D-08).

---

## B. The 17 decisions

**Evidence found since the proposal that refines (but does not obsolete) the decisions:**

| New evidence | Affects |
|---|---|
| Discount/refund limits bind only holders without the override right; Manager holds both overrides (`billing_service.py`) | D-04, D-11 |
| All write policies on memberships, staff records, staff branch assignments and staff designations require an **organisation-wide** grant | D-05, D-06 |
| S-1's guard ceiling was tested with a delegated administrator (can grant `staff`, cannot grant `branch_manager`); owners are exempt; four self-service rights excluded | D-05, D-06 |
| S-1 `access.*` audit rows carry the membership's branch, so branch audit readers (Managers) can see them | D-12 |
| The frontend already offers "All branches" (no selection = all accessible); 7 pages require one branch, 17 pages read the selection | D-08 |
| `access.*` audit metadata stores role **keys** (immutable history) | D-03 |
| Customer "my data" export contains no invoices or payments; the portal has no invoice or payment routes | D-17, D-16 |
| Only the invoice PDF is audited; the collection summary and the inventory movement report are not | D-15 |
| D-07 is the same question as already-open **P4-12** | D-07 |
| RR-01 resolved: a Manager or Owner who is also a stylist keeps own-record rights through permissions, no second membership | D-01, D-05 |
| Operator changes are now audited at database level and the last owner is protected even from operators | D-02, D-10 |

**No decision became obsolete.** D-05, D-06, D-08 and D-10 are refined as above; D-04's premise ("limits when you set them") is weakened; the rest are unchanged.

---

### D-01: Four-role model; retirement of Receptionist and Accountant

| | |
|---|---|
| **Question** | Do you confirm that the only assignable business roles are Owner, Manager, Staff and Customer, and that Receptionist and Accountant are retired? |
| **Current behaviour** | Six roles exist. Receptionist (21 permissions) and Accountant (13) are strict subsets of Manager (46). Both may be organisation-wide or branch-scoped. The frontend has separate `/reception` and `/accountant` workspaces. Recorded decisions C-08, C-09, T-28, T-56 and part of T-65 describe them. |
| **Proposed behaviour** | Receptionist and Accountant stay in the database but can no longer be newly assigned (a flag, not a deletion). Manager does their work. The two workspaces are replaced by redirects. |
| **Options** | **A** Retire both via a flag (reversible). **B** Retire Receptionist only; keep Accountant defined but unassigned for a possible *external* bookkeeper. **C** Keep all six. |
| **Recommendation** | **A.** (Not approved.) |
| **Why** | Removes two organisation-wide-capable roles that give nothing a Manager lacks and confuse "who does what". Because roles are database rows, retiring is reversible: a future external-accountant role can be re-enabled or created without code changes. |
| **Consequences** | Security: fewer wide roles, smaller attack surface. Operational: a read-only finance viewer for an outside accountant would need a new role later. Privacy: none. Supersedes C-08, C-09, T-28, T-56 and the Accountant part of T-65, which this document asks you to confirm. |
| **DB / API / frontend impact** | DB: `roles.is_assignable` flag; guard refuses new legacy assignments. API: assignment lists show assignable roles only; the operator `grant-role` command refuses legacy roles. Frontend: remove two role workspaces and their navigation entries, add redirects, rename labels. Tests/fixtures: legacy role names appear in 48 (Accountant), 42 (Receptionist) and 32 (Manager key) files. |
| **Migration impact** | Existing legacy memberships are **not touched** by retirement; they keep working until D-02 mapping. No role or permission row is deleted. |
| **Dependencies** | D-02, D-03, D-04, D-08. Stage ordering: the flag may ship before the frontend change, but the workspaces must stay until memberships are mapped (see F). |
| **Can it be deferred?** | Yes, nothing breaks. But the retirement flag's meaning must be settled before S-2 is designed. If deferred, S-2 omits it. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-02: Mapping existing Receptionist and Accountant memberships

| | |
|---|---|
| **Question** | When the roles are retired, what happens to people who already hold them? |
| **Current behaviour** | Hosted counts are **UNKNOWN**. Locally only synthetic accounts exist. Memberships are changed only by the operator command line or SQL; since S-1 every such change is audited by the database (no actor, `via = operator`, the PostgreSQL login recorded). |
| **Proposed behaviour** | A dry-run tool lists every affected membership and a proposed mapping. **No automatic remapping.** You confirm per person. |
| **Options** | **A** Dry run, then owner-confirmed mapping: branch-scoped Receptionist becomes Manager at the same branch; every organisation-wide Receptionist and every Accountant is decided person by person. **B** Automatic bulk conversion. **C** Leave existing accounts untouched indefinitely and only block new assignments. |
| **Recommendation** | **A**, with **C** as the interim state until you have reviewed the list. (Not approved.) **B is not recommended.** |
| **Why** | A Manager can never be organisation-wide (database rule), so an organisation-wide Receptionist cannot simply become a Manager: you must choose which branches. Silent conversion would change who can do what without anyone deciding. |
| **Consequences** | Security: converting to Manager at chosen branches never adds reach. Operational: until converted, legacy users keep today's access. Audit: each change is recorded (`access.role_changed`, `access.revoked`). |
| **DB / API / frontend impact** | A migration tool (S-5) using the existing operator path; no schema change. |
| **Migration impact** | New Manager memberships are *created*; old ones are set to `revoked`, **never deleted**; staff records and audit history untouched. Unknown hosted data must be inspected first. |
| **Dependencies** | D-01, D-03, D-08 (which branches). |
| **Can it be deferred?** | Yes until S-5, but the mapping must be decided before legacy roles are removed from the frontend. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-03: Stored Manager role key

| | |
|---|---|
| **Question** | Keep the stored key `branch_manager` and show the label "Manager", or rename the key? |
| **Current behaviour** | Key `branch_manager`, referenced by 32 files: 6 production or tooling files (role constants, frontend role lists, navigation, routes, labels, the acceptance-test launcher) and the rest tests and approved access matrices. It is also written into immutable audit history (`role_before`/`role_after`). |
| **Proposed behaviour** | Key unchanged; the visible label becomes "Manager". |
| **Options** | **A** Keep the key, change the label. **B** Add a new key `manager` and migrate everyone. **C** Rename the key in place. |
| **Recommendation** | **A.** (Not approved.) |
| **Why** | A rename touches code, tests, approved access matrices and the operator tooling, and would leave historical audit rows using a key that no longer exists. The label is what people see. |
| **Consequences** | None for security or privacy. Operators still type `branch_manager`. |
| **DB / API / frontend impact** | Label text only (a data update of the role's display name and frontend labels). |
| **Migration impact** | None for memberships. |
| **Dependencies** | D-01 (the role model). |
| **Can it be deferred?** | Yes; trivial. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-04: Manager financial controls

| | |
|---|---|
| **Question** | The Manager now also does the front-desk work. Which financial rights does the Manager keep: invoice cancellation, price override, discount override, refund override, cash count? |
| **Current behaviour** | The Manager holds all five (the Receptionist held none, per T-56). A discount limit (percent) and a refund limit (amount) exist as settings but are **unset**. When set, they stop only people **without** the override right (`billing_service.py`). **No approval workflow exists.** |
| **Proposed behaviour** | Manager keeps today's rights (see recommendation). |
| **Options** | **A** Keep Manager rights as today. **B** Make overrides Owner-only (the Manager is bound by the limits; the Owner acts above them). **C** Keep rights now and build an owner-approval workflow later. **D** Split: keep cancellation, price override and cash count; make discount and refund overrides Owner-only once limits exist. |
| **Recommendation** | **A now, with C as the later goal.** (Not approved.) |
| **Why** | A preserves today's behaviour and your statement that the Manager does the billing. B and D create real control but make the Owner a bottleneck (every large refund needs the Owner signed in, possibly at another branch) without a workflow to request approval. |
| **Consequences** | **Financial: with A, any limit you configure would bind nobody who bills**, because the only role it bound (Receptionist) is retired. Control would rest on audit and reports, not on blocking. Operational: no change. |
| **DB / API / frontend impact** | A: none. B/D: change the Manager permission bundle (migration), hide controls in the billing screens, update approved matrices and tests. C: a new feature (requests, approvals), not part of S-2. |
| **Migration impact** | A: none. B/D: existing Managers lose the rights immediately on migration. |
| **Dependencies** | D-01, D-11 (approvals), D-12 (audit visibility), related open questions P6-06, P6-15. |
| **Can it be deferred?** | Yes; A is the current behaviour. But decide before relying on limits. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-05: Manager authority over Staff

| | |
|---|---|
| **Question** | May a Manager manage users and staff? Which ones, where, and only when you allow it? |
| **Current behaviour** | No. User and staff management is Owner-only. A Manager can only *view* staff of their own branch, plus schedules, attendance and leave (and approve leave and correct attendance). Database write rules for memberships, staff records and staff assignments all require an organisation-wide grant. |
| **Proposed behaviour** | A Manager may add and change **Staff-role** logins and staff records for **their own branch**, only if the Owner has granted that to that Manager. Never Managers or Owners. |
| **Options** | **A** Owner only. **B** Staff-role only, own branch, only when delegated per Manager. **C** Staff-role only, own branch, for every Manager by default. **D** Broader (Managers manage Managers). |
| **Recommendation** | **B.** (Not approved.) D is not recommended. |
| **Why** | Matches "scope explicitly granted by the owner", removes an Owner bottleneck for routine staff onboarding, and the S-1 guards (no self-edit, no granting beyond your own rights, no organisation-wide grants from a branch user) already contain the risk. C ignores "explicitly granted". |
| **Consequences** | Security: needs new, tested database rules (S-2/S-3). Privacy: a delegated Manager can see and create staff personal details for their branch (see D-13). Operational: faster onboarding. Audit: every change is recorded. |
| **DB / API / frontend impact** | DB: a new permission, a changed memberships write rule, changed staff write rules (branch-aware). API: user-management endpoints; staff endpoints made branch-aware. Frontend: a Users and access area. |
| **Migration impact** | None for existing memberships; nobody holds the new right until you grant it. |
| **Dependencies** | D-06 (how it is granted), D-08 (multi-branch Managers), D-10, D-12, D-13. |
| **Can it be deferred?** | Yes. Owner-only user management can ship first (S-3) and delegation be added later. If deferred, S-2 omits the branch-aware rules. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-06: Delegation model

| | |
|---|---|
| **Question** | If a Manager may do more than the standard Manager, how do you grant it? |
| **Current behaviour** | No mechanism. A Manager holds exactly the role's bundle. |
| **Proposed behaviour** | A small, fixed list of technical "delegation" roles (one to start: staff administration) that you assign to a Manager as an extra membership at a branch. |
| **Options** | **A** No delegation. **B1** Delegation roles (extra membership). **B2** Per-person permission overrides in a new table consulted by the permission check. |
| **Recommendation** | **B1, only if D-05 is B or C; otherwise A.** (Not approved.) |
| **Why** | B1 reuses existing machinery, is visible and auditable as membership rows, is covered by the S-1 guards, and leaves the central permission function (used by every database rule) untouched. B2 changes that function, the riskiest code in the system. |
| **Consequences** | A few extra roles (technical, not job titles). Only the Owner may assign them (an S-2 guard rule). Operational: the Users screen shows it as a checkbox. |
| **DB / API / frontend impact** | DB: delegation role rows, a flag so only the Owner assigns them, new permission(s). API/frontend: part of user management. |
| **Migration impact** | None for existing users. |
| **Dependencies** | D-05, D-01, D-03. |
| **Can it be deferred?** | Yes, together with D-05. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-07: Customer directory visibility

| | |
|---|---|
| **Question** | May a Manager see every customer of the organisation, or only customers connected to their own branches? (Same question as already-open **P4-12**.) |
| **Current behaviour** | Anyone holding `appointment.read` in any scope (every Manager) sees **all** customers of the organisation, including phone, email and notes. Customers have no branch field. Appointments and invoices are branch-scoped. |
| **Proposed behaviour** | Depends on your answer; no change if undecided. |
| **Options** | **A** Organisation-wide shared directory (today). **B** Branch-limited: only customers with an appointment or invoice at the Manager's branches. **C** Hybrid: branch-limited list, plus an exact phone or email lookup across the organisation that returns minimal details (to avoid duplicate customers). |
| **Recommendation** | **A, if all branches are one business sharing customers** (and no franchise restriction applies, open question P3-02); **C if privacy or franchise rules require separation.** (Not approved.) |
| **Why** | A matches how salon groups usually work (a customer may visit any branch). B causes duplicates and blocks walk-ins at a second branch unless C's lookup exists, and needs a rewrite of a core table's rules plus a backfill. |
| **Consequences** | Privacy: A is the widest exposure of customer personal data to branch managers; B/C reduce it. Operational: B/C add complexity at the front desk. |
| **DB / API / frontend impact** | A: none. B/C: new customer-visibility rules and indexes, API search changes, lookup screen. |
| **Migration impact** | B/C: customers with no appointment or invoice would become invisible to all Managers unless a backfill rule is chosen. |
| **Dependencies** | D-08, D-13, D-15, D-16. |
| **Can it be deferred?** | Yes (A stays), but decide before adding any customer-list export. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-08: Multi-branch Manager access

| | |
|---|---|
| **Question** | How should a Manager assigned to several branches work? |
| **Current behaviour** | One membership row per branch (supported). The branch switcher lists the branches the person can access and **already offers "All branches"** (no selection). Seven pages require one selected branch; others filter by it. The server validates the branch on every request. Inventory transfers check the source branch to create and dispatch and the destination branch to receive. **The proposal wrongly said no combined view existed today.** |
| **Proposed behaviour** | Confirm the current design; "All branches" for a Manager means "all *my* branches", read-only where a page supports it; every action needs one specific branch. |
| **Options** | **A** Confirm. **B** Managers limited to one branch each. **C** A new single multi-branch membership (a new table). |
| **Recommendation** | **A.** (Not approved.) |
| **Why** | It already works and keeps every permission check per branch. |
| **Consequences** | Security: no organisation-wide reach for Managers. Operational: a two-branch Manager must pick a branch for billing, stock movements and appointments. |
| **DB / API / frontend impact** | A: wording only ("All my branches"); optional work to make more pages support the combined view later. |
| **Migration impact** | None. |
| **Dependencies** | D-02 (which branches a mapped Manager gets), D-05 (delegation is per branch), D-07. |
| **Can it be deferred?** | Yes; it is current behaviour. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-09: Staff-entered service usage

| | |
|---|---|
| **Question** | May Staff record the product used in a service, or only Managers? |
| **Current behaviour** | Usage must be confirmed by a person with `inventory.consume` (Owner, Manager). Staff have no inventory rights. The original brief said staff enter usage; Phase 7 chose human confirmation by an accountable person. The policy that creates the usage queue is still unset (P7-01). |
| **Proposed behaviour** | Manager-only for now. |
| **Options** | **A** Manager-only. **B** Staff propose a usage entry; a Manager confirms it. **C** Staff confirm their own services directly. |
| **Recommendation** | **A now; B later as a separate feature.** (Not approved.) |
| **Why** | B is a new workflow (proposal state, staff mobile screen), not part of role changes. C removes the accountable human check Phase 7 was built around. |
| **Consequences** | Operational: Managers carry the data entry. Inventory accuracy depends on Manager discipline. |
| **DB / API / frontend impact** | A: none. B: new permission, proposal records, staff screen. |
| **Migration impact** | None. |
| **Dependencies** | D-11, P7-01 (usage queue policy). |
| **Can it be deferred?** | Yes, strongly. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-10: Deactivation and suspension behaviour

| | |
|---|---|
| **Question** | What does "deactivate a person" mean, and does it also affect their staff record? |
| **Current behaviour** | No screen or API. In the database a membership is `active`, `suspended` or `revoked`; access requires an active profile, an active membership and an active organisation on every request, so suspension takes effect on the **next request**. Since S-1 own-record access also ends. The application cannot change a profile's own status (that is platform level, operator-only). A suspended person's sign-in token stays valid until it expires (they are refused everything except `/me`). Nobody can suspend themselves, and the last active owner cannot be suspended. |
| **Proposed behaviour** | See recommendation. |
| **Options** | **A** "Deactivate" = suspend all of that person's memberships **in this organisation** (reversible); "revoke" = permanent. A person's staff record is **not** changed automatically. **B** Also deactivate the platform-level profile (all organisations; operator-only). **C** Also force sign-out through the identity provider's admin tools (hosted; later). |
| **Recommendation** | **A**, with **C** as a later hosted task; and an explicit rule that suspending a login does **not** silently deactivate the staff record. (Not approved.) |
| **Why** | A is reversible, organisation-scoped and already enforced by the database. Automatic staff-record deactivation would silently remove a stylist from bookings. |
| **Consequences** | Security: effective immediately for business requests, not for session tokens. Operational: after suspending a stylist you must also set their staff record inactive if they should stop being booked. |
| **DB / API / frontend impact** | API and screen for suspend/reactivate/revoke (S-3, S-4). No schema change. |
| **Migration impact** | None. |
| **Dependencies** | D-05, D-12. |
| **Can it be deferred?** | Partly: the meaning must be settled before the user-management API (S-3). |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-11: Inventory, supplier and purchasing approval thresholds

| | |
|---|---|
| **Question** | Which stock, supplier or purchasing actions need the Owner's approval, and above what amounts? |
| **Current behaviour** | Only stock-import approval is Owner-only. Suppliers are Owner-only. Managers create, place and cancel purchase orders, record receipts, adjustments and write-offs with **no thresholds and no approval workflow**. There are no threshold settings. |
| **Proposed behaviour** | No new approval gates now. |
| **Options** | **A** None beyond import approval (today). **B** Thresholds plus an owner-approval workflow. **C** Report-only flags (no blocking) from the reporting phase. |
| **Recommendation** | **A now**, designing approvals once with Phase 8 (expenses also need approval limits, P8-05). (Not approved.) |
| **Why** | One approval mechanism should serve expenses, refunds and stock rather than three different ones. |
| **Consequences** | Financial: write-offs and purchases rely on audit and reports. |
| **DB / API / frontend impact** | A: none. B: settings, request/approve records, screens. |
| **Migration impact** | None. |
| **Dependencies** | D-04, D-06 (supplier delegation). |
| **Can it be deferred?** | Yes. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-12: Manager audit-log visibility

| | |
|---|---|
| **Question** | May a Manager read the audit log of their own branch? |
| **Current behaviour** | Yes through the API (no screen exists). Managers see audit rows of their branch(es); organisation-level rows are visible to organisation-wide readers only. **Since S-1, access changes (`access.*`) carry the branch of the membership, so a Manager also sees who changed access for people in their branch, including actions by the Owner.** |
| **Proposed behaviour** | Keep, until the audit screen is designed. |
| **Options** | **A** Managers see own-branch audit, including access history. **B** Managers see operational events but not access history. **C** Owner only. |
| **Recommendation** | **A for now**; revisit **B** when the audit screen is built, especially if D-05 is A (Managers manage nobody, so need no access history). (Not approved.) |
| **Why** | Delegated staff administration needs access history for the branch; if Managers do not administer access, seeing it is unnecessary. |
| **Consequences** | Privacy/HR: a Manager can see colleagues' access changes. |
| **DB / API / frontend impact** | A: none now; the audit screen is S-4. B: a rule to exclude access events for non-owners. |
| **Migration impact** | None. |
| **Dependencies** | D-05, D-15. |
| **Can it be deferred?** | Yes until S-4. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-13: Manager access to staff contact information

| | |
|---|---|
| **Question** | May a Manager see staff phone and email? |
| **Current behaviour** | No: contact details are returned only to callers who can manage staff (Owner). Masking is done in the API; the database rule that lets branch readers read staff rows returns the columns. |
| **Proposed behaviour** | See recommendation. |
| **Options** | **A** Owner only (today). **B** Managers see contact details of staff assigned to their own branch. **C** Only delegated staff administrators. |
| **Recommendation** | **B.** (Not approved.) |
| **Why** | A Manager who runs the day (cover for sick leave, rota changes) needs to reach their own team. |
| **Consequences** | Privacy: branch managers hold their team's personal numbers. Contact details stay out of audit metadata. |
| **DB / API / frontend impact** | API: change the "include contact" rule to the staff member's branches. No schema change. |
| **Migration impact** | None. |
| **Dependencies** | D-05. |
| **Can it be deferred?** | Yes; today's default keeps them hidden. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-14: Branch settings permissions

| | |
|---|---|
| **Question** | May a Manager change their branch's settings (timezone, address, opening details, location for attendance)? |
| **Current behaviour** | No: creating or editing branches and branch settings needs an organisation-wide `branch.manage` (Owner). |
| **Proposed behaviour** | Unchanged. |
| **Options** | **A** Owner only. **B** Managers edit own-branch settings. **C** Managers edit only low-risk fields (address, phone). |
| **Recommendation** | **A.** (Not approved.) |
| **Why** | Timezone drives availability and attendance; these rarely change and affect everyone at the branch. |
| **Consequences** | Operational: the Owner makes the occasional change. |
| **DB / API / frontend impact** | A: none. B/C: a branch-scoped rule and screen. |
| **Migration impact** | None. |
| **Dependencies** | None. |
| **Can it be deferred?** | Yes. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-15: Export permissions and audit requirements

| | |
|---|---|
| **Question** | Who may export data, and must every export be logged? |
| **Current behaviour** | "Exports" today are the invoice PDF (`invoice.read`; **audited**), the daily collection summary and the inventory movement report (viewed on screen; **not audited**), and a customer's own data export. There are no customer or staff list exports. |
| **Proposed behaviour** | Owner: everything. Manager: own branch. Every export or report view is logged. |
| **Options** | **A** As proposed. **B** Owner only. **C** Keep today (log PDFs only). |
| **Recommendation** | **A**, adding audit rows for the report endpoints; no new bulk exports until the reporting phase. (Not approved.) |
| **Why** | Financial and personal data leaving the system is the highest-value event to record. |
| **Consequences** | Privacy/financial: a trail of who viewed what. Operational: slightly more audit volume. |
| **DB / API / frontend impact** | API: audit calls on report endpoints; an `export` permission only when PII exports exist. |
| **Migration impact** | None. |
| **Dependencies** | D-07, D-12. |
| **Can it be deferred?** | Partly: logging can wait; decide before any customer or staff export is built. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-16: Privacy requests and consent-version access

| | |
|---|---|
| **Question** | Who handles customer privacy requests and the wording of consent versions? |
| **Current behaviour** | Owner only (`privacy.manage`, `privacy.read`). Managers and Receptionists can review customer-account link requests only. Customers submit their own requests. Consent wording and retention are unresolved (**P5-03**, needs legal review). |
| **Proposed behaviour** | Unchanged. |
| **Options** | **A** Owner only. **B** Owner plus Managers (own branch, view only). |
| **Recommendation** | **A.** (Not approved.) |
| **Why** | Privacy requests are organisation-wide, legally sensitive and unresolved. |
| **Consequences** | Privacy: tight control. Operational: the Owner handles them. |
| **DB / API / frontend impact** | A: none. |
| **Migration impact** | None. |
| **Dependencies** | P5-03; D-17 (what a customer's own data includes). |
| **Can it be deferred?** | Yes. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

### D-17: Customer invoice and payment-history visibility

| | |
|---|---|
| **Question** | May customers see their own invoices and payments in the portal? |
| **Current behaviour** | No. The portal has no invoice or payment routes. A customer's "my data" export contains profile, appointments, consents and privacy requests, **not** invoices or payments (a legal point for P5-03). |
| **Proposed behaviour** | None now. |
| **Options** | **A** Not available (today). **B** Read-only own invoices and PDF download. **C** B plus payment history and receipts. |
| **Recommendation** | **B, as a later, separate portal feature.** (Not approved.) |
| **Why** | Customers reasonably expect their bills, and the own-record rules from S-1 provide the base; but it adds a new permission, database rule, routes and screen, and is not part of the role rework. |
| **Consequences** | Privacy: customers see only their own financial records. Audit: PDF downloads logged (D-15). |
| **DB / API / frontend impact** | New permission, an own-invoice rule on invoices, portal routes and screens. |
| **Migration impact** | None. |
| **Dependencies** | D-15, D-16, P5-03. |
| **Can it be deferred?** | Yes. |

**Owner approval** Status: `NOT YET DECIDED`  ·  Chosen option: ______  ·  Notes: ______

---

## C. Recommended decision package (NOT approved)

| ID | Recommended | In one line |
|---|---|---|
| D-01 | **A** Retire both via a flag | nothing deleted; reversible |
| D-02 | **A** Dry run then per-person confirmation (C in the meantime) | no silent remapping |
| D-03 | **A** Keep key, label "Manager" | no churn, history stays readable |
| D-04 | **A** Keep Manager rights (goal **C** later) | knowingly: limits would bind nobody who bills |
| D-05 | **B** Staff-only, own branch, only when delegated | smallest useful authority |
| D-06 | **B1** One delegation role (staff administration) | no change to the core permission check |
| D-07 | **A** Shared directory, *if* branches are one business | otherwise **C** |
| D-08 | **A** Confirm current multi-branch design | "All branches" means all of *my* branches |
| D-09 | **A** Manager-only now (B later) | not part of role work |
| D-10 | **A** Suspend all memberships in the organisation; staff record separate | reversible, enforced today |
| D-11 | **A** No new approval gates now | design once with Phase 8 |
| D-12 | **A** Own-branch audit, revisit with the audit screen | |
| D-13 | **B** Managers see own-branch staff contact | needs an API change only |
| D-14 | **A** Owner only | |
| D-15 | **A** Owner all, Manager own branch, log every export and report view | |
| D-16 | **A** Owner only | |
| D-17 | **B**, later, as a separate feature | |

**Why these fit together.** The Manager becomes the single branch operator: front desk, billing, branch finance, stock, staff coordination, with no organisation-wide reach (D-01, D-03, D-08, D-14). The Owner keeps everything organisation-level: settings, suppliers, imports, privacy, managers and their access (D-04 to D-06, D-11, D-14, D-16). The only new authority a Manager can receive is narrowly scoped and Owner-granted: Staff administration in their own branch (D-05, D-06), contained by the S-1 guards and audit (D-10, D-12). Customer data stays shared across branches because the business is assumed to be one salon group (D-07), which is the one assumption you must confirm. Everything else keeps today's behaviour, so **only D-01, D-05, D-06, D-10, D-13 and D-15 change anything**; the rest are confirmations. **This is a proposal; none of it is approved.**

---

## D. Risk register

| # | Risk | Type | Likelihood / impact | Mitigation | Stage |
|---|---|---|---|---|---|
| R1 | Discount and refund limits bind nobody who bills once the Receptionist is retired (D-04) | Financial | High / Medium | Decide D-04 knowingly; audit visibility (D-12, D-15); approval workflow later | S-0 |
| R2 | Delegated staff administration escalates privileges | Security | Low / High | S-1 guards (no self-edit, ceiling, no org-wide from a branch user); Owner-only assignment of delegation roles (S-2 guard rule); RLS matrix tests | S-2, S-3 |
| R3 | New branch-aware write rules on memberships and staff are wrong (a Manager reaches another branch) | Security | Medium / High | Database-level matrix tests per branch; ship inert (nobody holds the new right) first | S-2, S-3 |
| R4 | The database does not verify caller identity independently of the backend (S-1 limitation) | Security | Low / High | Unchanged by this work; tracked for a later hardening stage; guards still bind the impersonated identity | all |
| R5 | Managers see all customers' personal data across branches (D-07 = A) | Privacy | Medium / Medium | Confirm one-business assumption; option C if not; audit exports (D-15) | S-0 |
| R6 | Remapping existing legacy users silently changes access | Migration | Medium / High | Dry run, per-person owner confirmation, never delete, old memberships `revoked` | S-5 |
| R7 | Legacy workspaces removed from the frontend before memberships are mapped, leaving legacy users with no landing page | Operational | Medium / Medium | Stage order: keep workspaces and redirects until S-5 completes | S-4, S-5 |
| R8 | Organisation-wide Receptionist cannot become an organisation-wide Manager (scope rule) | Migration | Certain if any exist / Low | Owner picks branches (D-02); hosted data UNKNOWN | S-5 |
| R9 | Hosted data unknown: counts of legacy accounts, staff linked to logins without staff permissions | Migration | Unknown | Operator runs the read-only queries before S-5 | S-5 |
| R10 | Suspending a login leaves the stylist bookable (staff record separate) | Operational | Medium / Low | Explicit rule in D-10; UI prompt to also set the staff record | S-3, S-4 |
| R11 | A suspended person's session token stays valid until it expires | Security | Medium / Low | Business requests already refused; forced sign-out needs hosted admin tools (later) | later |
| R12 | S-2 changes approved access matrices and bundle tests (Owner bundle grows) | Operational | Certain / Low | Regenerate approved files deliberately with reviewed diffs | S-2 |
| R13 | Operator command line refuses legacy roles and breaks routine habits | Operational | Medium / Low | Clear error message; documented | S-2 |
| R14 | Large test and fixture churn (legacy roles in about 50 files) | Operational | Certain / Medium | Mechanical updates in S-5; golden diffs reviewed | S-5 |
| R15 | Manager sees colleagues' access changes in audit (D-12 = A) | Privacy | Medium / Low | Revisit with the audit screen | S-4 |
| R16 | Staff contact masking is API-only, not database-level (D-13) | Privacy | Low / Medium | Accept for now; note for a later column-level rule | S-3 |
| R17 | Building on an uncommitted S-1 migration | Operational | Medium / High | Commit S-1 (owner's call) before S-2 starts; never edit 0007 afterwards | S-2 gate |
| R18 | Customer data export omits invoices (legal gap, P5-03) | Privacy/legal | Unknown / Medium | Legal review; D-16/D-17 | later |

---

## E. Migration implications (by decision)

**Principles that never change:** additive migrations; no historical migration edited; **no role, permission or membership row is deleted** (superseded memberships become `revoked`); every remap is audited by the database; staff records, customers, appointments, invoices, payments, inventory history and audit rows are untouched; rollback of every migration is tested.

| Decision | Existing memberships | Roles | Permissions | Branch assignments |
|---|---|---|---|---|
| D-01 | untouched at retirement | two flagged non-assignable, kept | none deleted | none |
| D-02 | remapped only after your per-person confirmation; old rows set to `revoked` | none | none | an organisation-wide Receptionist becomes one Manager membership per branch **you choose** |
| D-03 | none | display label only | none | none |
| D-04 (A) | none | none | none | none. (B/D: Manager bundle loses rights immediately) |
| D-05/D-06 | none (nobody holds the new right until granted) | new technical delegation role(s) | new permission(s); Owner bundle grows | delegation is an extra membership at one branch |
| D-07 (A) | none | none | none | none. (B/C: needs a visibility rule and backfill) |
| D-08 | none | none | none | one membership row per branch stays the model |
| D-09, D-11, D-14, D-16, D-17 | none | none | none (new permissions only if a later feature is built) | none |
| D-10 | none | none | none | none |
| D-12, D-13, D-15 | none | none | none | none (logging and masking rules only) |

**Unknown (hosted):** the number and scope of Receptionist/Accountant memberships, and staff or customer records linked to logins. Not inferred or invented.
**Local synthetic test environment:** its `reception@` and `accountant@` accounts and the acceptance-test fixtures use the legacy roles; they are updated in S-5, outside production data.

---

## F. Implementation dependencies (what must be decided before each stage)

| Stage | Content | Must be settled first |
|---|---|---|
| Before S-2 | Commit the approved S-1 | **Your decision to commit S-1** (S-2 builds on it) |
| **S-0** | Record decisions in project docs | **All answers you intend to give.** At minimum D-01 and D-04 (they supersede recorded decisions) |
| **S-2** (database foundation) | `is_assignable` (and `is_delegable`), new permission(s), delegation role(s), memberships write rule, guard additions | **D-01** (flag semantics); **D-05 and D-06** for the delegation parts; D-03 for the label. D-02, D-07 to D-17 are not needed |
| **S-3** (API) | User-management API, branch-aware staff management, contact rule, audit on exports | D-05, D-06, D-10, D-12, D-13, D-15; D-07 only if B/C |
| **S-4** (frontend) | Users and access, audit screen, workspace consolidation, branch switcher wording | D-01, D-08, D-10, D-12; D-02 must be **decided** (legacy workspaces stay until S-5 completes) |
| **S-5** (membership migration) | Dry-run tool, mapping, flag flip, removal of legacy constants | **D-02**, D-01, D-03, D-08 and the hosted-data read-only check |
| **S-6** (verification) | Full database/API/browser matrix | all approved decisions |
| Later, separate | Approval workflow (D-04 C, D-11 B), staff-proposed usage (D-09 B), customer invoices (D-17), customer visibility rewrite (D-07 B/C) | their own decisions |

**Dependency map** (X = the decision affects that area):

| Area \ Decision | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Role definitions | X | X | X | | | X | | | | | | | | | | | |
| Permission bundles | X | | | X | X | X | | | X | | X | | | X | | X | X |
| Branch isolation | | X | | | X | X | X | X | | | | X | X | X | | | |
| Customer privacy | | | | | | | X | | | | | | | | X | X | X |
| Billing and refunds | X | | | X | | | | | | | X | | | | X | | X |
| Staff management | | | | | X | X | | | | X | | | X | | | | |
| Inventory | | | | | | X | | | X | | X | | | | X | | |
| Multi-branch operations | | X | | | X | X | X | X | | | | | | | | | |
| Audit logs | | X | | X | X | | | | | X | | X | | | X | | X |
| User-management APIs | X | | | | X | X | | | | X | | X | X | | | | |
| Frontend workspaces | X | X | X | | X | X | | X | X | X | | X | | | | | X |
| Membership migration | X | X | X | | | X | | X | | | | | | | | | |

**Combinations that would be inconsistent or unsafe:**
1. **D-05 = B or C with D-06 = A:** contradictory (no way to grant the authority).
2. **D-04 = A with limits configured:** looks like control, binds nobody who bills.
3. **D-04 = B or D without an approval workflow:** Owner becomes a bottleneck; refunds stall when the Owner is absent.
4. **D-07 = B without C's lookup, with D-08 multi-branch:** duplicate customers and blocked walk-ins at the second branch.
5. **D-10 = A with an automatic staff-record deactivation (not recommended):** silently removes a stylist from bookings.
6. **D-12 = A with D-05 = A:** Managers see colleagues' access history without needing it (privacy, low).
7. **D-01 approved and legacy workspaces removed (S-4) before D-02 mapping (S-5):** legacy users lose their landing page.
8. **D-02 = B (bulk conversion):** an organisation-wide Receptionist cannot be an organisation-wide Manager; conversion would silently drop or invent branches.
9. **D-06 delegation without an Owner-only assignment rule:** a delegated Manager could assign delegation to themselves or others (the S-2 guard rule closes it).
10. **D-13 = B with D-05 = A:** consistent, but contact masking remains API-level only.
11. **D-17 = B before D-15 logging:** customer invoice PDFs downloaded without a trail.

---

## G. Approval checklist (answer and return)

Write the option letter, or one of: APPROVED / REJECTED / DEFERRED / NEEDS CLARIFICATION. Recommended option shown for reference only.

| ID | Decision | Recommended (not approved) | Your answer | Notes |
|---|---|---|---|---|
| D-01 | Retire Receptionist and Accountant | A | | |
| D-02 | Existing memberships | A (C meanwhile) | | |
| D-03 | Keep role key `branch_manager`, label "Manager" | A | | |
| D-04 | Manager financial controls | A (C later) | | |
| D-05 | Manager manages Staff | B | | |
| D-06 | Delegation model | B1 (if D-05 is B or C) | | |
| D-07 | Customer directory visibility | A, if one business | | |
| D-08 | Multi-branch Manager | A | | |
| D-09 | Staff-entered usage | A now | | |
| D-10 | Deactivation meaning | A | | |
| D-11 | Approval thresholds | A now | | |
| D-12 | Manager audit visibility | A for now | | |
| D-13 | Manager sees staff contact | B | | |
| D-14 | Branch settings | A | | |
| D-15 | Exports and logging | A | | |
| D-16 | Privacy requests and consents | A | | |
| D-17 | Customer invoices | B, later | | |

**Two confirmations needed in addition:**
1. **Do you confirm that all branches are one business sharing customers?** (decides D-07). Yes / No / Unsure: ______
2. **Do you want S-1 committed before S-2 begins?** Yes / No: ______ (the commit is your call; I will not do it unless you ask.)

**Minimum to start S-2:** D-01, and (for the delegation parts) D-05 and D-06. Everything else can be answered later or left at its default.

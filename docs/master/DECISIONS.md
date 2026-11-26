# Decisions log

Source of truth for scope: `docs/SALONOS_MASTER_PROMPT.md`. Where older documents disagree with it, it wins and the conflict is recorded here.
Newest entries at the bottom. Each entry: what was decided, who decided, and where it applies.

## Stage 0

| ID | Date | Decision | Decided by | Notes |
|---|---|---|---|---|
| D-001 | 2026-11-26 | The master prompt's actual filename is `docs/SALONOS_MASTER_PROMPT.md`. It was referred to in conversation as `docs/MASTER_PROMPT.md`, which does not exist. | Owner | Use the real filename in every document. |
| D-002 | 2026-11-26 | Stage branch `stage-00-baseline` was created from the current HEAD of `ui/premium-redesign` and carries the whole working tree. `ui/premium-redesign` is left where it was (at `f03b368`). | Owner | Later stages use `stage-NN-name`. |
| D-003 | 2026-11-26 | Migrations 0001-0021 are frozen. Migration 0021 (`0021_app_role_set_option`) stays as written. Any fix goes into a new migration. | Owner | 0021 is not yet applied to the hosted project (its effect was applied by hand with an approved GRANT). |
| D-004 | 2026-11-26 | Role changes (section 2 of the master prompt) wait for Stage 3. The roles that exist today are unchanged. | Owner | Current roles: owner, branch_manager, receptionist, accountant, staff, customer, plus add-on bundles. |
| D-005 | 2026-11-26 | Backend and API come first. Public pages and role screens belong to Stage 13, apart from minimal frontend changes that keep type checks, tests and existing screens working. | Owner | |
| D-006 | 2026-11-26 | The hosted Supabase database is not touched in Stage 0 or without explicit approval of the exact command. | Owner | Standing rule 7. |
| D-007 | 2026-11-26 | Credit notes are not built. `docs/engineering/CREDIT_NOTE_DESIGN.md` stays a design until the accountant answers its open questions. | Owner | |
| D-008 | 2026-11-26 | LangGraph is not added for now. The course document lists it as a suggested tool, not a Project 15 acceptance criterion. The owner will confirm with the course mentor. | Owner | If the mentor says it is required, propose a thin adapter for the Orchestrator that keeps the approval, permission and audit layers unchanged (master prompt section 5). Open until confirmed. |
| D-009 | 2026-11-26 | The unfinished audit files (`00-summary.md`, `04-features.md` to `07-issues.md`) are completed in Stage 1, not now. `01`, `02` and `03` exist and are committed as-is. | Owner | `03` has the per-route role matrix summary but not the per-route table; that table is generated in Stage 1. |
| D-010 | 2026-11-26 | The Stage 0 commit includes the new documentation, `docs/audit/` and `docs/SALONOS_MASTER_PROMPT.md`, subject to secret and confidential-data checks. | Owner | Checks are recorded in `docs/master/stage-00.md`. |
| D-011 | 2026-11-26 | The `frontend/package-lock.json` change in the working tree is a patch-level dependency refresh from earlier work (for example `@babel/*` 7.29.14 to 7.29.15). It is committed as found, in its own commit, and no dependency is changed in Stage 0. | Engineering | Stage 0 runs no dependency upgrade or `npm audit fix`. |

## Hosted setup (separate task, before Stage 1)

| ID | Date | Decision | Decided by | Notes |
|---|---|---|---|---|
| D-012 | 2026-11-26 | The hosted target is Supabase project `kszkfcmhjslstkphizia`, confirmed by the owner from the dashboard. Backend `DATABASE_URL` (Session pooler), `SUPABASE_URL` and `frontend/.env.local` all point to it (checked by project reference only). | Owner | PostgreSQL 17.12. Do not assume another project. |
| D-013 | 2026-11-26 | Owner approved one hosted `alembic upgrade head` over the Session pooler. Run once: only 0021 was pending (head was 0020), and it completed. Hosted head is now `0021_app_role_set_option`. | Owner | No other hosted write: no grant, seed or user creation. |
| D-014 | 2026-11-26 | Post-upgrade hosted checks (read-only): RLS enabled and forced on 95/95 `salonos` tables, 243 policies, no table, column, schema, or function privilege for `anon`/`authenticated`/`service_role`/PUBLIC on the `salonos` schemas; `verify_rls.sql` blocks A (13/13 PASS) and B (PASS) run; blocks C and D not run (they need an owner user id). | Engineering | Block B attempts writes that are refused and rolls back. Whether `salonos` is exposed in Dashboard > API settings could not be read from SQL: the owner should confirm Exposed schemas is `public` only. Even if added, no privilege exists to read the tables. |
| D-015 | 2026-11-26 | The hosted project holds no data: 0 organizations, branches, user profiles, memberships, Auth users and audit rows. Setup steps for the first organization, branch and owner are in `docs/development/SUPABASE_SETUP.md` section 6. The owner enters their own details; nothing was created. | Owner | |
| D-016 | 2026-11-26 | `docs/development/SUPABASE_SETUP.md` was updated from the 0009/67-table description to head 0021/95 tables and now explains the Table Editor `public` vs `salonos` schema view. | Engineering | |

## Credential rotation and checkpoint mode

| ID | Date | Decision | Decided by | Notes |
|---|---|---|---|---|
| D-017 | 2026-11-26 | The owner is **postponing Supabase credential rotation** (old project, the new project's database password and secret key, and the Gemini key) and accepts the risk. Rotation is a **hard blocker before any of: real data, any push, any deployment or staging, other users.** Until it is done, **do not connect to the hosted database**; develop and test locally only. Every checkpoint report repeats this reminder. Production will use a **new, separate Supabase project**. | Owner | Supersedes the order in stage-00.md section 7 only in timing. The checklist there still applies. Standing rule 7 (hosted DB off limits) now has no exceptions until rotation. |
| D-018 | 2026-11-26 | **Checkpoint mode** added as section 10 of `docs/SALONOS_MASTER_PROMPT.md`: checkpoints C1 = Stage 1, C2 = Stages 2-4, C3 = Stages 5-9, C4 = Stages 10-11, C5 = Stage 12, C6 = Stage 13. Within a checkpoint stages continue without asking once their "Done when" passes; the listed stop conditions and all other safeguards stay. `docs/master/PROGRESS.md` tracks state. | Owner | C1 (Stage 1) was approved on 2026-11-26. |

## Checkpoint C2 (Stages 2-4) owner answers, 2026-11-26

| ID | Date | Decision | Decided by | Notes |
|---|---|---|---|---|
| D-019 | 2026-11-26 | **Overlap guard:** use a `btree_gist` exclusion constraint on active bookings that have a stylist, start and end, if it works in the local test database and Supabase supports it. Existing incomplete or overlapping rows are handled safely by the migration. If it cannot work, use a tested locking trigger. The reason `btree_gist` was avoided earlier is recorded in Stage 4. | Owner | Decided at C1 approval. |
| D-020 | 2026-11-26 | **OTP and notifications:** use the fake provider only. It must be impossible to enable in production (startup refuses it when `ENVIRONMENT=production`). No real SMS, WhatsApp or e-mail provider is configured. | Owner | |
| D-021 | 2026-11-26 | **Remove `allow_self_approval`.** Nobody approves their own leave, advance, expense or payroll line. An audited Admin override that requires a reason stays, so a single Admin is not deadlocked. | Owner | Applied in Stage 3/8 where the rule is touched. |
| D-022 | 2026-11-26 | Tests and demos use **synthetic** Admin, HR, Accountant, Manager and Staff users only. No real personal data. | Owner | |
| D-023 | 2026-11-26 | **GST, discount and refund limits, credit notes and statutory payroll deductions stay unset.** Synthetic values are allowed in tests only. LangGraph is not added (D-008 stands). Hosted database stays untouched (D-017). | Owner | |

## Stage 2 decisions (branches and menu), 2026-11-27

| ID | Date | Decision | Decided by | Notes |
|---|---|---|---|---|
| D-024 | 2026-11-27 | **Tax configuration is reported in branch readiness but does not block public booking.** Invoicing stays blocked on its own until a GST rate or an explicit exempt setting exists (Stage 6). Nothing is guessed (D-023). | Assistant (simplest secure option), listed at C2 | Master prompt 3.1 lists tax as a readiness item; booking does not need a tax rate, billing does. |
| D-025 | 2026-11-27 | **Who may override opening hours** reuses the permission that already guards the stylist-schedule override (`appointment.assign`, held today by Owner, Branch Manager and Receptionist), plus an explicit flag, a reason of 3+ characters and an audit event `appointment.hours_override`. Stage 3 decides which role holds it under the section 2 role model. | Assistant, listed at C2 | Master prompt 3.1 says "Manager or Admin may override ... with a reason"; a receptionist currently also holds `appointment.assign`. Not widened, not narrowed in Stage 2. |
| D-026 | 2026-11-27 | **Readiness and the closures list need `staff.read` at the branch** (not `branch.read`), so customers and the plain Staff role cannot read staffing counts or internal closure reasons. Creating or cancelling a closure needs organization-wide `branch.manage`. | Assistant | Opening hours stay readable with `branch.read` (public information). |
| D-027 | 2026-11-27 | **Branch overrides are retired, not dropped.** `PUT .../override` answers 409 `branch_overrides_retired`; existing rows are kept and ignored by the menu, POS, portal and invoices; `python -m app.cli override-report` lists them read-only. The table is removed only after the owner has seen the report. | Owner rule (3.1), approach by assistant | No data deleted. |
| D-028 | 2026-11-27 | **Default time zone for a new branch is `Asia/Kolkata`** (approved default, 3.1). An unknown zone is refused with 422. The existing `PATCH /branches/{id}/settings` remains the single way to change a zone. | Owner default (3.1) | |
| D-029 | 2026-11-27 | **Branch hours use weekday 0 = Monday ... 6 = Sunday; staff schedules use 1 = Monday ... 7 = Sunday** (pre-existing). Both are kept as is; the conversion is in one place per feature. | Assistant | Recorded so nobody mixes them up. |

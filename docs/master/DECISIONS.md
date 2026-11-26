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

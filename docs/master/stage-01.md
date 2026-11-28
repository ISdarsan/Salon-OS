# Stage 1 report: verify and plan (Checkpoint C1)

Date: 2026-11-26. Branch `stage-01-verify-plan`, created from `stage-00-baseline`. Nothing pushed. **No application code, migration, test or dependency was changed** (only files under `docs/`).

## What changed
* Completed the audit in `docs/audit/`: `00-summary.md`, `04-features.md` (requirement status, 76 page rows (68 routed staff and auth pages plus 8 customer-portal routes), all 317 API routes with the role matrix), `05-logic.md`, `06-ai-and-vision.md`, `07-issues.md` (37 issues by severity: 1 Critical, 9 High, 17 Medium, 10 Low). `01`-`03` already existed (Stage 0). `02-database.md` lists all 95 tables.
* Verified F1-F19 against the code: 18 confirmed (some narrower or corrected), F1 resolved in Stage 0, F2 open by the owner's decision.
* Wrote `docs/master/GAP_REPORT.md` (Keep / Change / Build / Remove per rule, migration plan 0022+, order, risks), `docs/master/PROGRESS.md` and this report.

## Files
`docs/audit/00-summary.md`, `04-features.md`, `05-logic.md`, `06-ai-and-vision.md`, `07-issues.md`; `docs/master/GAP_REPORT.md`, `PROGRESS.md`, `stage-01.md`.

## Migrations
None. Head remains 0021.

## Commands run (real results)
* Read-only code inspection (grep, file reads) and read of the git-ignored vision reports.
* `python scripts/check_secrets.py`: clean.
* Completeness check: 95 table sections in `02-database.md` and every table name found in the migrations is present; 317 route rows in `04-features.md` (registry has 317); every requirement of the audit brief has a status row.
* Backend and frontend test suites were **not re-run**: no code changed since the Stage 0 baseline (1756 passed / 8 skipped; 335 frontend tests), verified by `git diff stage-00-baseline` showing only `docs/` paths.
* No hosted database connection (D-017).

## Tests changed
None. Temporary verification tests: none were needed.

## Not verified
Items listed in `docs/audit/07-issues.md` "What was not checked" and `00-summary.md` "Could not be checked": stock-take/transfer/receipt/leave-balance/import line-level rules, cash-closing fields, exact prompts, vision accuracy re-run, GitHub Actions, Docker, Playwright, hosted API behaviour.
Statements labelled INFERRED in the audit were deduced and not read line by line.

## Risks
See `GAP_REPORT.md` section 5. Main ones: role migration on real data, overlap-guard choice, SMS provider and budget, business values, vision accuracy, hosted database off limits until rotation.

## Decisions needed
Listed in `00-summary.md` (questions 1-7) and `GAP_REPORT.md` section 6. Defaults chosen without asking are in `docs/master/DECISIONS.md`.

## Credential rotation reminder (D-017)
Rotation is postponed by the owner and is a hard blocker before real data, any push, any deployment or staging, or other users. Production will use a new, separate Supabase project.

## Next
C2 = Stages 2-4 (branches and menu, roles and access, public booking), after the owner approves.

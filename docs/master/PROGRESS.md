# Progress

Resume rule: when the owner says "continue", read this file, `docs/master/DECISIONS.md` and `docs/SALONOS_MASTER_PROMPT.md` (section 10), then continue with "Next". Update this file at every stage end and checkpoint.

Last updated: 2026-11-27 (after "C4 fixes"). Everything is local; **nothing is pushed, merged or deployed; the hosted database is untouched.**

## Done (all committed locally on stacked branches)
* **Stage 0** baseline, **Stage 1 / C1** verify and plan (`stage-00.md`, `stage-01.md`, `GAP_REPORT.md`). Hosted project migrated once to 0021 earlier, no data (D-012 to D-016); no further hosted connection until credentials are rotated (D-017).
* **C2 = Stages 2-4**: branches and menu, roles and access, public booking (`stage-02` to `stage-04`, `checkpoint-C2.md`).
* **C3 = Stages 5-9**: usage and inventory, billing, workforce and payroll, expenses and feedback, notifications and churn (`stage-05` to `stage-09`, `checkpoint-C3.md`).
* **C4 = Stages 10-11**: scenarios S1 to S5 with events, cases, proposals and executors; shelf vision connected to S1 (`stage-10.md`, `stage-11.md`, `checkpoint-C4.md`).
* **C4 fixes** (branch `c4-fixes`, report `docs/master/c4-fixes.md`, decisions D-077 to D-084): the model is used for ranking, explanation and drafts in S2 to S5 (code still decides facts); the Orchestrator routes, checks conflicts, escalates and traces in all five scenarios; the branch Manager decides own S2/S3 proposals (database-enforced); D-055 and D-067 completed (Manager loses payroll and advance rights, two-step leave with booking-clash alert, Admin approval of salary drafts); reorder limit set by the Admin (unset, so only the Admin approves); messages need an approved proposal; upload size checked before reading and a per-person quota; message templates marked as drafts; photo retention kept at 30 days; demo screens (shelf zones and photos, counts, cases with progress and trace, approvals with execution, KPIs).

## Corrections to earlier notes
* Old entries said the Manager-right removal, two-step leave and clash alert were not built (D-055), and that the reorder limit was not built (D-050): they are built now (D-079, D-080).
* Old entry said S2, S4 and S5 "finish in about 0.2 s": that was because they made no model call; they now do and take 15 to 41 s on the local model (`c4-fixes.md`).
* Stage 10 once said the Admin approves S2/S3 because the requesting Manager cannot: the Manager now can (D-078).
* The frontend has screens for agents, cases, shelf photos and KPIs (they were absent at C4).
* The earlier branch list ended at `stage-04`; the real chain is below.

## In progress
* Nothing. Stopped after C4 fixes as instructed. **C5 not started.**

## Next
* Wait for the owner's go-ahead for C5. Before that, the owner decisions below.

## Blockers / open items
* **Credential rotation (D-017):** hard blocker before real data, any push, deployment, staging or other users. Do not connect to the hosted database.
* **Owner values still missing:** reorder limit amount (D-080); upload quota numbers (D-082); approval and provider registration of every message template (D-083); whether a Manager may see a margin view without payroll cost (D-079); a stronger model for case drafts (D-077).
* LangGraph: not added, pending mentor confirmation (D-008). Credit notes: waiting for the accountant's answers (D-007).
* **Vision target missed:** 73.1% of zones within +/-1 against a 90% target, on 13 local photos (D-075). Photo data and weights licences are unchecked.
* Honest limits: the 4B local model leaves drafts empty most of the time; the real-stack browser suite has no scenario data; KPI timing starts at case creation.

## Branches (local, none pushed)
`ui/premium-redesign` -> `stage-00-baseline` -> `stage-01-verify-plan` -> `stage-02-branches-menu` -> `stage-03-roles-access` -> `stage-04-public-booking` -> `stage-05-usage-inventory` -> `stage-06-billing` -> `stage-07-workforce-payroll` -> `stage-08-expenses-feedback` -> `stage-09-notifications-churn` -> `stage-10-agents` -> `stage-11-vision` -> `c4-fixes`.

## Test results (C4 fixes)
* Backend, full suite: **1978 passed, 18 skipped** (the skips are the opt-in live-model tests). Two tests that need pytest's log capture errored only because the run disabled that plugin; they pass when run normally (2 passed). Ruff, ruff format, mypy (220 files) and the secret scan are clean.
* Frontend: lint 0 errors, type check clean, build succeeds, **350 tests passed** in 22 files (run from `D:/SalonOS/frontend`; a lowercase drive letter breaks Vitest), plus one browser test (`e2e/demo-flow.spec.ts`, stubbed API) passed.

## Stop conditions to remember (section 10)
Hosted database action; push/merge/deploy; deleting data or files not created by me; secrets or paid services; role or data migration on real data; missing business or legal value that blocks work; conflict with the master prompt; a failure that can only be fixed by weakening a safeguard.

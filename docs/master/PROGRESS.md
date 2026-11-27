# Progress

Resume rule: when the owner says "continue", read this file, `docs/master/DECISIONS.md` and `docs/SALONOS_MASTER_PROMPT.md` (section 10), then continue with "Next". Update this file at every stage end and checkpoint.

Last updated: 2026-11-27.

## Done
* **Stage 0** (safety and baseline): branch `stage-00-baseline`; secret scans clean; 8 commits; baseline 1756 passed / 8 skipped, frontend 335 passed. Report: `docs/master/stage-00.md`.
* **Hosted setup** (separate task): hosted project `kszkfcmhjslstkphizia` migrated to head 0021 once, RLS/grants verified, no data. DECISIONS D-012 to D-016. Note: **no further hosted connection until credentials are rotated (D-017).**
* **Stage 1 / Checkpoint C1** (verify and plan): audit completed (`docs/audit/00`-`07`), F1-F19 verified, `docs/master/GAP_REPORT.md` written. Report: `docs/master/stage-01.md`. Branch `stage-01-verify-plan` (from `stage-00-baseline`).

* **Stage 9** (notifications and churn): F16 outbox with template, category, consent, idempotency key and attempts; background worker with retries and provider-side idempotency (a lost acknowledgement does not double-send); marketing needs recorded consent, checked at queueing and again at sending; deterministic churn with stored reasons; review links and booking messages queued automatically; escalation run by the worker. Not built: a real provider, a STOP link, a scheduler. Report `docs/master/stage-09.md`. Branch `stage-09-notifications-churn`.
* **Stage 8** (expenses and feedback): F13 Accountant verification with Admin approval above the limit, private receipts, self-approval switch removed; F14 single-use review links without an account, one automatic complaint for a rating of 3 or below, same public link for every rating; F15 24 h / 72 h SLA with escalation tested on a controlled clock. Not built: automatic sending of the link (Stage 9), file storage outside the database (D-058). Report `docs/master/stage-08.md`. Branch `stage-08-expenses-feedback`.
* **Stage 7** (workforce and payroll): unresolved days, accountant workflow, separation, advance chain built; Manager right removal, leave two-step and clash alert NOT built (D-055). Report `docs/master/stage-07.md`. Branch `stage-07-workforce-payroll`.
* **Stage 6** (billing): 1835 passed + 1 pinned test fixed; cash closing reason + Accountant verification built; rest of 3.4 re-verified; credit notes NOT built (D-007). Report `docs/master/stage-06.md`. Branch `stage-06-billing`.
* **Stage 5** (usage and inventory): built locally, 1829 passed + 1 pinned-count test fixed (see report); reorder approval limit NOT built (D-050, owner value missing). Branch `stage-05-usage-inventory`.
* **Stage 4** (public booking): done locally, 1821 backend tests pass; independent review done and fixed. Reports: `docs/master/stage-04.md`, `docs/master/checkpoint-C2.md`. Branch `stage-04-public-booking`. **C2 complete.**
* **Stage 3** (roles and access): done locally, 1782 backend tests pass. Report: `docs/master/stage-03.md`. Branch `stage-03-roles-access`.
* **Stage 2** (branches and menu): done locally, 1768 backend tests pass. Report: `docs/master/stage-02.md`. Branch `stage-02-branches-menu`.

## In progress
* C3 (Stages 5-9) then C4 (Stages 10-11), unattended per the owner's overnight instruction (2026-11-27); stop after C4.

## Next
* **C2 = Stages 2-4**: branches and menu (stage-02-branches-menu), roles and access (stage-03-roles-access), public booking (stage-04-public-booking). Each from the previous stage's branch.

## Blockers / open items
* **Credential rotation postponed by the owner (D-017):** hard blocker before real data, any push, any deployment or staging, other users. Do not connect to the hosted database; develop and test locally.
* LangGraph: not added, pending mentor confirmation (D-008).
* Credit notes: waiting for the accountant's answers (D-007).
* Not pushed: all branches are local only.

* Stage 10 (agents, S1 to S5) done locally: 1937 tests pass; see `stage-10.md`. Latency numbers come with Stage 11.

* Stage 11 (vision, S1 connected) done locally; accuracy measured honestly (73.1% of zones within +/-1, target 90% missed); see `stage-11.md`.

## Branches (local, none pushed)
`ui/premium-redesign` (f03b368) -> `stage-00-baseline` -> `stage-01-verify-plan` -> `stage-02-branches-menu` -> `stage-03-roles-access` -> `stage-04-public-booking`.

## Stop conditions to remember (section 10)
Hosted database action; push/merge/deploy; deleting data or files not created by me; secrets or paid services; role or data migration on real data; missing business or legal value that blocks work; conflict with the master prompt; a failure that can only be fixed by weakening a safeguard.

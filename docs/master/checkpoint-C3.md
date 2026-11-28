# Checkpoint C3 (Stages 5 to 9)

Branches `stage-05` to `stage-09-notifications-churn`, local only. Hosted database untouched. Synthetic data only.

## What works (tested)
* **5 Inventory:** staff enter usage for their own appointments, 20% tolerance, manager review queue, ledger test.
* **6 Billing:** cash closing needs a reason; Accountant verifies; nobody verifies their own.
* **7 Payroll:** unresolved days block a payroll; HR prepares, Accountant approves, finalizes and pays; preparer cannot approve; advance chain; hand-calculated examples to the paisa.
* **8 Expenses and feedback:** Accountant verifies, Admin approves above the limit, private receipts; single-use review links; one automatic complaint for a rating of 3 or below; 24 h / 72 h escalation on a controlled clock.
* **9 Notifications and churn:** outbox with template, consent and idempotency key; worker with retries; a lost acknowledgement does not double-send; marketing needs consent, checked at queueing and at sending; deterministic churn with stored reasons.

## Real results
* Full backend suite after Stage 9: **1914 passed, 8 skipped, 0 failed** (23 min 28 s). After the review fixes below: see the last line of this file.
* Review agent (read-only, whole Stage 5 to 9 diff against the master prompt): nothing high. Confirmed and **fixed**: stale payroll lines after a day is resolved; HR decisions across branches; paying your own salary; personal data in worker logs; win-back using stale churn and a permanently suppressed key. Each has a new test. No test was weakened; the payroll test helper now recalculates after resolving days, as the new rule requires.
* Recorded, **not fixed** (D-067): Manager keeps payroll and attendance rights (one Manager can resolve, prepare and submit); advance HR-skip is checked in the service only; Stage 5 self-review and under-use; five database-level hardening gaps behind service checks.

## Not verified
Frontend for stages 5 to 9 (untouched). No real provider, no scheduler for the worker. Concurrency was tested with threads on the embedded PostgreSQL, not on the hosted database. "Never double-sends" relies on the provider honouring the idempotency key (the fake one does; a real one must be checked).

## How to check
`cd backend; python -m pytest tests -q` (about 24 minutes). Stage reports: `docs/master/stage-05.md` to `stage-09.md`. Worker: `python -m app.cli worker`.

## Decisions needed
D-067 (a) and (b) before any real payroll; D-063 marketing consent text; D-065 7-day review-link window; owner items listed in each stage report.

## Reminder (D-017)
Credential rotation is still postponed. It is a hard blocker before real data, push, deploy, staging or other users.
After the review fixes: **1918 passed, 8 skipped, 0 failed** (23 min 31 s); ruff, format, mypy clean.

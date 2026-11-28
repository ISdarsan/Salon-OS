# Stage 8: Expenses and feedback

Branch `stage-08-expenses-feedback` (from `stage-07-workforce-payroll`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only.

## What was built
**Expenses (3.7, F13; D-056, D-057, D-058), migration 0029**
* Manager enters and submits; the **Accountant verifies and pays**; HR views; the **Admin approves above the limit**. Reject returns the expense with a reason. States: DRAFT, SUBMITTED, VERIFIED, PAID, REJECTED, CANCELLED.
* Above the limit an expense can be verified but **cannot be paid** until the Admin approves it. The database enforces this, not only the service.
* Nobody verifies, approves or pays their own expense; the Admin may, with a reason (audited, database-checked). The `allow_self_approval` switch is gone.
* Receipts: private, in the database, PDF/PNG/JPEG decided by the file's own bytes, 5 MB, 5 files, hashed, append-only, creator only, before verification.

**Reviews and complaints (3.8, F14, F15; D-059, D-060), migration 0030**
* One signed, expiring, single-use review link per completed, billed visit; no account; the public page runs as the table-less `salonos_public` role.
* The same Google review link is returned for every rating.
* A rating of 3 or below opens **one** complaint automatically (unique per review in the database) and notifies the branch's complaint managers. Also for a signed-in customer's review and for editing a rating down.
* Complaint SLA: first response 24 h, resolution 72 h (settings), restarted on reopening. Overdue items escalate to the Admin once per level, audited. The clock is injectable only by the system, never by a person.

## Done-when checks
* *Duplicate triggers create one complaint*: six threads using the same link at once give one 200, five 404, one review and one complaint; a direct second insert hits `uq_complaints_review`; calling the database function twice returns the same complaint.
* *Escalation tested with a controlled clock*: 23.9 h nothing, 24.1 h level 1, repeat nothing, 72.1 h level 2, 200 h nothing more; answered, resolved, waiting-for-customer, reopened and other-organization cases; people cannot set the clock ahead.

## Tests
New `tests/test_expense_rules.py` (10) and `tests/test_review_links.py` (19). Updated old-rule tests (none weakened): expense tests in `test_finance_api` and `test_finance_database` now follow Manager enters, Accountant verifies and pays, Admin approves above the limit; `test_reports_margin` and `test_reports_insights` verify instead of approve; `test_reviews_api` (a low rating used to open nothing automatically); pinned counts (104 tables, 113 owner permissions, legacy Accountant bundle 30, permission sum); authz registry (new routes, public exceptions) and role bundles.

## Results
Full backend suite: **1886 passed, 8 skipped, 0 failed** (22 min 45 s). `ruff`, `ruff format --check`, `mypy app` clean. Migrations 0029 and 0030 tested from empty to head and from the previous head, with downgrade and upgrade again.

## Not built / not verified
* The link is not **sent** automatically after billing (the outbox and worker are Stage 9); staff copy it.
* No rate limit on the public review endpoints (the token is unguessable); no virus scan of receipts; no object storage.
* Manager payroll rights, leave two-step and Admin approval of HR salary drafts remain open from Stage 7 (D-055).
* Frontend untouched (the old `/approve` expense button no longer exists in the API: the screen needs a "Verify" action, and a review-link page).
* Nothing runs escalation on a schedule yet (Admin endpoint now, worker in Stage 9).

## Decisions needed from the owner
Receipt limits (5 MB, 5 files); review link validity (14 days); SLA hours (24/72) and whether waiting-for-customer pauses the clock; the setting still named `manager_expense_limit`.

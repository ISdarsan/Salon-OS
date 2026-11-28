# Stage 6: Billing

Branch `stage-06-billing` (from `stage-05-usage-inventory`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only.

## What was checked (already built, D-052)
GST-inclusive math, tax-setup gate, immutable gap-free per-branch numbers, split payments, discount and refund limits (Admin only while no limit is set), idempotent issue/payment/refund, and threaded concurrency tests (payments, refunds, invoices, membership cards, one idempotency key, one appointment) all existed and still pass.

## What was built (D-051)
* Daily cash closing: a **difference needs a reason** (service check and a database CHECK for new rows).
* **Accountant verification**: `POST /branches/{id}/billing/reconciliations/{id}/verify`, permission `cash.verify` (Admin, Accountant). Once per closing, not by the person who recorded it, not for a replaced count, audited, shown in the day summary (`verified_by`, `verified_at`, `verify_note`).
* Migration 0027: CHECK (NOT VALID), permission, table `cash_closing_checks` with forced RLS, SELECT/INSERT only, guard trigger.

## Tests
New `tests/test_cash_closing.py` (6): reason required, verify once and idempotent, roles refused, own count refused, replaced count refused (409), database refuses self-verification and any edit/delete of closings, **4 threads verifying leave exactly one check**, migration 0027 round trip (empty to head and from 0026).
Tests changed because they encoded an old rule: `test_billing_security` (the permission probe now gives a reason for its difference; the Accountant's permissions now include `cash.verify`), pinned counts (101 tables, 110 owner permissions), authz registry (one new route; matrix diff = `cash.verify` only).

## Results
Full backend suite: **1835 passed, 8 skipped, 1 failed** (21 min 18 s). The one failure was `test_role_profiles` pinning the legacy Accountant bundle (it now also holds `cash.verify`); both pins were updated and that file then passed on its own (8 passed). The full suite was not re-run after that test-only change. `ruff`, `ruff format --check`, `mypy app` clean.

## Not built
* **Credit notes** (D-007, waiting for the accountant's answers).
* The discount and refund limits and the GST registration values are not set (owner/accountant values, D-023).
* Frontend untouched (closing verification screen is Stage 13).
* Payment methods are recorded manually only; no gateway (out of scope).

## Decisions needed from the owner
* The discount percentage limit and refund amount limit (otherwise only the Admin can approve).
* Accountant answers for credit notes.

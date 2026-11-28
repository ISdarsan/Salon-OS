# 05 - Business logic: what the code actually does

Labels: **VERIFIED** = read in the cited code (and in most cases covered by a test); **INFERRED** = deduced, not read line by line in this audit. Paths are under `backend/app/`.
This document describes behaviour, not intent. Where it differs from `docs/SALONOS_MASTER_PROMPT.md` the difference is listed in `07-issues.md` and `docs/master/GAP_REPORT.md`.

## 1. Booking
1. A customer (signed in, role `customer`) calls `POST /portal/...` booking; `portal_service.create_booking` requires the `appointment.request` permission (`services/portal_service.py:330-353`). VERIFIED.
2. `appointment_service.create_booking_request` (`appointment_service.py:634-660`) finds or creates the customer record (`ensure_customer`), checks any requested stylist is bookable, calls `verify_requested_slot`, and stores the appointment as `PENDING` with `source='customer'`, `staff_id=NULL` and `ends_at` computed from service durations (NULL when a service has no duration; `needs_manual_scheduling` is then set). VERIFIED.
3. A `PENDING` request does **not** reserve a slot: `staff_id` is NULL, and conflicts are checked only at confirmation. Two customers can hold overlapping `PENDING` requests for the same stylist. VERIFIED (`:660`, `:725`).
4. A manager confirms (`confirm`, `:725`): only `PENDING` may be confirmed (`:731`); the end is recomputed (`:738`); the stylist is `body.staff_id or appointment.staff_id or appointment.requested_staff_id` (`:743`); `check_stylist` (`:227`) runs only `if staff_id is not None` (`:746`). With no stylist the appointment is confirmed with no conflict check. VERIFIED.
5. `check_stylist` evaluates the schedule, leave, breaks and existing bookings for the stylist (`services/availability.py` `evaluate`, `overlaps`). Existing bookings are read under a transaction-level advisory lock (`repositories/scheduling.py:194`, `pg_advisory_xact_lock(hashtextextended(key, 0))`), so two concurrent confirmations for one stylist serialise. There is no database exclusion constraint (migration 0003 line 18 says so on purpose). VERIFIED.
6. `overlaps` (`availability.py:43-53`): with both ends known it is the usual interval test; if either end is unknown it compares only the start instants. So a booking with an unknown end can sit inside another booking without a conflict being raised. VERIFIED.
7. States (`appointment_service.py` TRANSITIONS): `PENDING -> CONFIRMED | CANCELLED`; `CONFIRMED -> IN_PROGRESS | CANCELLED | NO_SHOW`; `IN_PROGRESS -> COMPLETED`; others are final. The database constraint allows only these six statuses (`ck_appointments_status`). There is no `REJECTED` or `EXPIRED` state and no automatic expiry of a pending request. VERIFIED.
8. Business hours: stored (`models/business_hours.py`, `services/branch_service.py`) but not read by `availability.py`, `portal_availability.py` or `appointment_service.py` (grep: only `branch_service.py` and `endpoints/organizations.py` reference them). A booking outside opening hours is accepted if the stylist's own schedule allows it. VERIFIED.
9. Time zones: availability uses the branch's IANA zone (`load_timezone`); when the zone is missing the result is `unverified: branch_timezone_missing` rather than a guess (`availability.py:158`). The database session runs in UTC (`SET LOCAL TIME ZONE 'UTC'`, `db/session.py:73`). VERIFIED.
10. Race conditions: confirmations are serialised per stylist by the advisory lock; creating two `PENDING` requests is unconstrained. No per-customer overlap check exists (one customer can book two places at once). INFERRED from the absence of such a check in the code read.

## 2. Service usage and stock
1. Stock is held per branch in base units (`g`, `ml`, `piece`, `kit`; `services/inventory_units.py:13`) in an append-only ledger (migration 0006). Only kg->g and l->ml conversions exist. VERIFIED.
2. When a visit completes, `consumption_service.preview` resolves the approved service-product mapping into standard quantities; `confirm` (`consumption_service.py:310`) records the actual quantities a person enters and posts ledger rows; `reverse` (`:602`) posts compensating rows; `pending` (`:693`) lists visits whose usage is unconfirmed. VERIFIED.
3. When the actual quantity exceeds the standard, `_flag` (`:507-523`) flags it only if it is above `standard x (1 + tolerance%/100)` where `tolerance` is the organization's `overuse_tolerance_percent`; with none set the tolerance is 0, so any excess is flagged. There is no built-in 20% default and no manager review queue. VERIFIED.
4. Who may enter usage: only permission `inventory.consume`, held by `owner` and `branch_manager` (role bundles). Staff and Accountant cannot. VERIFIED (`role_bundles.json`).
5. Negative stock is allowed and flagged (INFERRED from earlier reading of `inventory_service`; not re-read in this audit).
6. Automatic posting depends on the owner's setting `consumption_trigger`; when unset the effective trigger is `RECOMMENDED_TRIGGER` (`inventory_service.py:183-187`). VERIFIED.

## 3. Retail sales
`consumption_service.post_retail` (`:858-885`): a cancelled invoice cannot take stock; manual mode needs `inventory.adjust`; automatic modes (`on_invoice`, `on_full_payment`) act only when they equal the owner's `retail_stock_posting` setting, else nothing happens. For each `product` invoice line, a posting record per line (`InvoiceStockPosting`) prevents posting the same line twice. With the setting unset (the default) a retail sale **does not reduce stock** unless someone posts manually. VERIFIED.

## 4. Billing
1. Prices are GST-inclusive. Tax is extracted with Decimal arithmetic and `ROUND_HALF_UP` to 0.01 (`services/billing_math.py:14-23`). VERIFIED.
2. Invoice issue is idempotent by `idempotency_key` per organization (`billing_service.py:984,1035`; conflicting reuse raises `idempotency_key_reused`, `:107`). Payments and refunds also carry idempotency keys (`:21,66` within `refund`). VERIFIED.
3. Invoice totals must equal the sum of lines (deferred constraint trigger); payments cannot exceed the amount due and refunds cannot exceed what was received, enforced with row locking in the database (migration 0005 docstring, lines 16-17). The service also checks `amount > paid - refunded` (`billing_service.py` in `refund`). VERIFIED by reading the migration comment and service; concurrency is covered by the database layer (INFERRED that the trigger body matches the comment; Stage 6 should prove it with a concurrency test).
4. Refund approval: `refund_limit_amount` (organization, optionally per branch). With no limit configured only a person holding `REFUND_OVERRIDE` may refund (`:31-39`); above the limit also needs the override (`:42-47`). Discount has the equivalent `discount_limit_percent` and codes `discount_limit_exceeded` / `discount_limit_not_configured` (`:97-98`). VERIFIED.
5. Branch price overrides: billing reads `BranchVariantOverride` for the branch and uses its prices instead of the variant's (`billing_service.py:562-575`), so the same service can have different prices per branch. VERIFIED.
6. Cash closing: `cash.reconcile` permission and an audit event `cash.reconciled` exist (`billing_service.py:1908-1935`). Whether it records expected, counted and difference was not read in detail. INFERRED.
7. Credit notes are not built (design only, `docs/engineering/CREDIT_NOTE_DESIGN.md`). VERIFIED.

## 5. Expenses
Flow: create (`created_by`), edit and submit only by the creator (`expense_service.py:132,166`), approve with a per-role limit (`:181-191`; above the approver's limit an owner must approve), pay (`:259+`). Self-approval is blocked unless the organization setting `allow_self_approval` is true (`:181`). There is no `verify` step and no Accountant permission to approve or pay: `expense.approve` and `expense.pay` are held by `owner` and `branch_manager` only. A branch manager can create, approve and pay an expense (subject to the setting and limit). VERIFIED.

## 6. Advances and payroll
1. Advances (`advance_service.py`): staff request; limit check is `body.amount > monthly x limit% ` for that request alone (`:117-128`); the amount already outstanding or pending is not added. Today's date uses UTC (`:89`). Approve and pay refuse self-decisions (`:205,235,263`). Flow `REQUESTED -> APPROVED -> PAID -> PARTIALLY_RECOVERED/RECOVERED`, with `REJECTED`/`CANCELLED`. VERIFIED.
2. Payroll calculation (`payroll_calc.py`): gross = monthly salary prorated by employed days / divisor days; a full month at one salary is exactly that salary (`:161-162`). Deductions per day by `_classify` (`:102-119`): paid leave never deducts; unpaid leave and absence deduct a full daily rate; half day deducts half; `pending_review` attendance is not deducted; a scheduled day with no attendance record is classified `absence` (`:119`) and is **deducted**. Deduction is capped at gross (`:213`). Advance recovery is oldest-first and never more than what remains (`:226-237`); any balance is carried forward (`:251`). All money is Decimal rounded `ROUND_HALF_UP` to 0.01 (`:38-39`). VERIFIED.
3. Example 15000 - 5000: with a 15000 monthly salary, a full month, no deductions and one 5000 outstanding advance, gross = 15000.00 and recovery = min(5000, 15000) = 5000, net = 10000.00 (by the code path above). The existing test uses 25000 and 2000 (`tests/test_workflow_g_payroll.py:273-274`), not 15000/5000. The arithmetic is VERIFIED by reading; the exact example is not asserted by a test.
4. Workflow (`api/v1/endpoints/payroll.py:41-187`): permissions `payroll.generate`, `review`, `approve`, `finalize`, `pay`. `generate` and `review` are held by `owner`, `branch_manager`, `addon_hr`; `approve`, `finalize` and `pay` by `owner` only. Adjustments only after finalization (INFERRED, from the earlier reading). Statutory deductions are not calculated. VERIFIED (bundles).
5. Rounding and time zones: payroll periods use a month string; a branch without a zone falls back to the UTC date (`business_date.py` docstring). VERIFIED.

## 7. Leave and attendance
Leave (`leave_service.py`): request `PENDING`; one decision (`:169-171`) sets `APPROVED` or `REJECTED`; cancel allowed from `PENDING`/`APPROVED` (`:208-210`). There is no manager-then-HR two-level approval, and approved leave does not create a scheduling alert for clashing bookings (no such code found). Attendance (`attendance_service.py`): `punch_in` (`:72`), `punch_out` (`:115`), manager `correct` (`:143`) and `create_manual` (`:199`); records carry snapshots for audit; location fields exist but no location is captured. VERIFIED (function list read; behaviour of `correct` not read line by line).

## 8. Reviews and complaints
`review_service`: customers create ratings; ratings up to `LOW_RATING = 3` are flagged to management and raise a notification (`:56,237-247`) and `low_rating` in reports (`:375`); the public review link is offered to every customer alike and is never conditioned on rating (module docstring). A complaint from a review is opened only by a person calling `open_complaint` (`:538-554`); it is idempotent (`ConflictError` if one exists). Complaints store `due_at`; there is an `overdue` filter and counts (`complaint_service.py:496-568`), but no automatic escalation job. Review links are not single-use or expiring and need a customer account. VERIFIED.

## 9. Notifications
`notification_service.notify` writes one in-app row per recipient with channel `in_app` (`:3,44`); `send_upcoming_reminders` (`:90`) exists. There is no outbox, no provider interface, no consent record for marketing and no SMS/WhatsApp/e-mail sending. VERIFIED.

## 10. Churn
Not implemented. `reporting/customers.py:332` states cards have "no renewal or churn". No at-risk calculation exists. VERIFIED.

## 11. Reports
Report builders in `services/reporting/*` with permission checks in `scope.py`; exports in `export.py` with CSV safety (`services/csv_safety.py`). Branch-local dates are used where the branch has a zone (INFERRED from `periods.py` naming; not read in detail).

## 12. Items not examined in detail
Expense receipts storage, leave balance accrual, schedule overrides, privacy-request workflow, import services, PDF layout, and the internals of `inventory_service` stock-take and transfer logic were not read line by line. They are covered by the test suite (1756 tests) but their rule-level behaviour is not asserted in this document.

# Stage 7: Workforce and payroll

Branch `stage-07-workforce-payroll` (from `stage-06-billing`). Local only, not pushed. Hosted database untouched (D-017). Synthetic data only.

## What was built (D-053, D-054)
* **F10 unresolved days.** A scheduled day with no attendance and no approved leave is unresolved (not absent, not deducted). HR resolves each as present, paid leave, unpaid leave or absent with a reason; a payroll cannot leave DRAFT until none is left. Staff without a salary structure or schedule appear as blocking exceptions. Run detail lists both and always states that statutory deductions are not calculated.
* **F11 roles.** Accountant: approve, finalize, pay payroll and pay advances. HR prepares and submits. Whoever prepared a run cannot approve or finalize it unless the Admin overrides with a reason (audited; CHECK for new rows).
* **F12 advances.** Request, HR review, Admin approval (override with reason may skip the review), Accountant payment. The limit counts outstanding plus pending; dates use the branch time zone. Nobody reviews or pays their own advance.
* Migration 0028 (permission, advance state `REVIEWED` and trigger, review columns, CHECKs, `payroll_day_resolutions` with forced RLS, role grants). Tested from empty to head and from 0027, and downgrade/upgrade.

## Tests
New `tests/test_payroll_rules.py` (21): unresolved day blocks and clears; each resolution (present, paid leave, unpaid leave, absent) gives the hand-calculated pay (25,000 less 806.45 = 24,193.55); decisions append and the latest wins; days with attendance or unscheduled cannot be resolved; blocking exceptions; statutory note; HR to Accountant workflow incl. payment; preparer cannot approve (service and database); Admin override audited; advance review chain; limit on outstanding plus pending (6,000 + 4,000 = the 10,000 cap, a rejected request frees its share); branch clock (UTC+14 branch); four hand-calculated pay examples to the paisa (30-day divisor 45,000 gives 41,250.00; 20,000 with three absences and a half day gives 2,258.06 and 17,741.94; advance recovery never makes pay negative and 2,322.58 carries forward; unresolved days are not deducted); migration 0028.

Tests changed because they encoded an old rule (listed, none weakened): a scheduled day with no record was an absence (`test_payroll_calc` x3, `test_finance_api`, `test_workflow_g_payroll`: the day is now resolved by HR first); one Admin ran the whole workflow (now through `tests/payroll_flow.py`: the Admin override, and open days resolved as *present* so asserted amounts stay the same); advances were approved straight from REQUESTED (HR review step added; the database test now also proves it refuses an unreviewed approval); pinned counts (102 tables, 111 owner permissions, Accountant bundle).

## Results
Full backend suite: 1854 passed, 8 skipped, 3 failed in 22:34. The 3 failures were `test_reports_margin` tests whose module never bound the admin connection to `payroll_flow` (a test-setup gap, not a rule problem); fixed by an autouse fixture, then that module re-run: 7 passed. Not re-run as a second full suite. ruff, ruff format and mypy clean.

## Not built (D-055) and not verified
* Manager still holds payroll preparation and advance approve/pay rights (master 2.1: None).
* Leave is still one step; no Manager-first, HR-final flow and no booking-clash scheduling alert.
* Admin approval of HR-drafted salary structures.
* Holidays are only handled as schedule day-offs (no separate holiday calendar); transfer mid-month follows the existing latest-salary-branch rule.
* Frontend untouched.

## Decisions needed from the owner
Confirm removal of the Manager's payroll and advance rights (D-055); leave two-step and clash alert on the backlog.

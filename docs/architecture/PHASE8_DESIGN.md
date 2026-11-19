# Phase 8 Design: Payroll, Salary Advances, Expenses and Financial Settings

Status: implemented locally (migration `0010_payroll_expenses`), not committed, not deployed. Evidence: `docs/development/PHASE_8_FINAL_ACCEPTANCE_REPORT.md`.

## 1. Architecture

Phase 8 follows the existing layers: SQLAlchemy models (`app/models/finance.py`), one additive Alembic migration, services that run every query as the restricted role `salonos_app` (so row-level security applies), FastAPI routers (`endpoints/payroll.py`, `endpoints/finance.py`), and React screens under `src/pages/finance/`. Nothing duplicates an existing table: employees are `staff_members`, branches are `branches`, attendance and leave come from Phase 4, billing limits from Phase 6, audit rows go to the existing `audit_logs`.

Every rule is enforced three times: the route guard (permission somewhere in the organization), the service (permission at the record's branch, plus business rules), and the database (RLS policies, composite foreign keys, CHECK constraints and triggers). The screens only hide what a person may not do.

## 2. Data model (migration 0010)

| Table | Purpose |
|---|---|
| `finance_settings` | One row per organization (created by a trigger with the organization): payroll processing day, salary divisor, manager expense limit (default ₹5,000), self-approval switch, advance limit % |
| `finance_branch_settings` | Optional per-branch overrides: payroll day, manager expense limit, front-desk discount limit %, refund limit ₹ (NULL inherits) |
| `salary_structures` | Monthly fixed salary per employee and branch, `effective_from`/`effective_to`; never overlapping (trigger); a change closes the old row and adds a new one |
| `payroll_runs` | One per branch and month (`UNIQUE(org, branch, period_start)`), state and totals, who did each step and when |
| `payroll_lines` | One per employee per run (`UNIQUE(run, staff)`), and one *included* line per employee per month across the organization (partial unique index); full calculation in `breakdown` (JSON) |
| `payroll_adjustments` | Corrections after finalization (signed amount, reason, who) |
| `salary_advances` | Request, decision, payment and recovered amount; recovered never exceeds paid (CHECK) |
| `advance_recoveries` | What one finalized payroll line recovered from one advance (`UNIQUE(advance, line)`) |
| `expense_categories` | Owner-editable; the eight defaults are created per organization; deactivated, never deleted |
| `expenses` | Branch expense with category, amounts, payee, method, references, approval and payment |

Also `leave_types.is_paid` (default true). Money is `numeric(12,2)` / `numeric(14,2)`; Python uses `Decimal` with half-up rounding to paise once per component. All ten tables have RLS enabled and FORCED; the app role has SELECT and INSERT, UPDATE only on listed columns, no DELETE.

## 3. Salary calculation rules

Implemented in `app/services/payroll_calc.py` (pure, deterministic, unit-tested):

* **Confirmed (owner brief):** monthly fixed salary; approved paid leave does not reduce salary; approved unpaid leave reduces it proportionally; unapproved absence counts as unpaid; approved advances that were actually paid are deducted; no statutory deductions (PF, ESI, professional tax) are applied.
* **Defaults (configurable):** daily rate = monthly salary ÷ days in the month (`calendar_days`); the alternative `fixed_30` (÷ 30) is an organization setting and is snapshotted on each payroll run, so changing it never alters an existing run.
* **Proration:** gross = Σ (salary of each employed day ÷ divisor). A full month at one salary is exactly that salary. Joining (`joined_on`) and leaving (salary `effective_to`) prorate; a salary change mid-month uses each salary for its days.
* **Unapproved absence:** an `ABSENT` attendance record; an `ON_LEAVE` record without an approved leave request; or a scheduled working day (weekly schedule at the payroll branch, after day-off and custom-hours overrides) with no attendance and no approved leave.
* **Half days (owner decision, final policy reconciliation):** a `HALF_DAY` attendance record is an unpaid half-day absence and deducts **half** of the daily rate. If an approved PAID leave covers that day (paid half-day leave) nothing is deducted. A half day inside an approved UNPAID leave deducts half (the employee worked half of it). Half-day counts and amounts are shown on the payslip (`half_days`, `breakdown.half_day_deduction`, one `unpaid_dates` row per half day with fraction 0.5 and its amount) and in the CSV (`half_day_deduction`). `PENDING_REVIEW` records are still only reported until reviewed. Leave requests have no half-day granularity yet; a half-day leave is therefore recognised through the attendance record of that day.
* **Unpaid leave days** are the **calendar days** of approved unpaid leave within employment (owner decision).
* **Divisor and rounding (one rule everywhere):** daily rate = the salary of that day ÷ divisor days (days in the month, or 30), kept exact. Each component (leave and absence; half days) is rounded half-up to the paisa once and the components are added; gross is rounded once. The payslip prints this rule.
* **Cut-off:** when a payroll is calculated before the month ends, days from today on are not judged (a warning says so); recalculate after month end.
* **Advance recovery:** outstanding (paid − recovered) of advances whose payroll month is on or before the period, oldest first, never more than what remains payable; any remainder is carried to a later payroll (warning).
* **Which branch pays:** the branch of the employee's latest salary in the month.

## 4. Payroll workflow

`DRAFT → REVIEWED (submit) → APPROVED → FINALIZED → PARTIALLY_PAID → PAID`; a rejection (with reason) returns REVIEWED or APPROVED to DRAFT. Required permissions per step (also checked by the database trigger): recalculate `payroll.generate`, submit `payroll.review`, approve/reject `payroll.approve`, finalize `payroll.finalize`, pay `payroll.pay`. Finalizing books the planned advance recoveries (with row locks, once) and locks the run and its lines; corrections are adjustments. Exports: CSV per run.

### 4a. Payroll payments (individual employee payments, migration 0011)

A payroll run can hold many payment records (`payroll_payments`). Each record names the employee, the run and the payroll line, the amount, payment date, method, an optional reference, who recorded it and when (`recorded_by`, `created_at`), and every payment is audited (`payroll.payment_recorded`). Rules, all enforced by the API **and** by database triggers:

* payable to an employee = net payable + adjustments; a payment can never exceed what is still payable (`payable − already paid`), so a payment never exceeds the net payable;
* payments exist only for a FINALIZED or PARTIALLY_PAID run (finalized payroll stays immutable: totals never change, only adjustments and payments are added);
* the first payment makes the run PARTIALLY_PAID; the run becomes PAID **only when every employee balance is zero**; the database refuses `PAID` while any balance is outstanding;
* a positive adjustment after PAID reopens the run as PARTIALLY_PAID (with exactly that balance outstanding); an adjustment below what was already paid is refused;
* the same payment reference can be recorded only once per employee line; concurrent payments are serialised (run row lock + per-line advisory lock), so two simultaneous payments cannot exceed the balance;
* payment records are append-only (the app role has SELECT and INSERT only; a trigger also refuses UPDATE/DELETE for the table owner);
* `POST /payroll/lines/{line_id}/payments` records one payment (partial or full); `POST /payroll/runs/{run_id}/pay` is the convenience that records one payment per employee for everything still outstanding; `GET /payroll/runs/{run_id}/payments` lists them. The old run-level payment columns remain for history and are no longer written;
* **legacy paid runs:** Runs paid before payment records existed (migration 0010) are flagged `payroll_runs.paid_before_payment_records` by migration 0011 and counted as paid in full for each line's net payable as it was then. The flag is a settlement baseline, **not** a payment: no payment rows, dates, methods, references or audit entries are invented, and the run-level payment record of 0010 (date, method, reference, paid_by, paid_at) stays untouched and is shown with a note. Only adjustments recorded afterwards are owed; an adjustment that already existed under 0010 reopens that run as PARTIALLY_PAID during the migration. Downgrade refuses while payments exist or a run is PARTIALLY_PAID (this includes a legacy run reopened that way).
* visibility: payroll readers see the payments of their branches; an employee sees only their own payments and adjustments; other branches and organizations see nothing;
* reports: run list and run detail show payable, paid and outstanding totals and employees paid / still owed; the dashboard shows paid and outstanding payroll and counts PARTIALLY_PAID runs; the CSV has payable, paid, outstanding and payment status per employee.

## 5. Salary advances

`REQUESTED → APPROVED → PAID → PARTIALLY_RECOVERED → RECOVERED`, or `REJECTED` (reason) / `CANCELLED` (requester or approver, before payment). An employee requests for themselves (current or a future payroll month); an approver cannot decide or pay their own advance; payment may be less than approved (partial payment); only what was paid is ever recovered; the database refuses decreasing or over-recovery and re-payment. Optional limit: % of the current monthly salary.

## 6. Expenses

`DRAFT → SUBMITTED → APPROVED → PAID`, `REJECTED` (reason; the creator may revise it back to draft) and `CANCELLED`. Only drafts can be edited (trigger). Approval: `expense.approve` within the effective manager limit (branch override, else organization; NULL = no limit), or `expense.approve_any` (owner) for any amount; `approval_basis` records which. Nobody decides on their own expense unless the organization switches self-approval on. Payment is a separate step (`expense.pay`). Receipts: a text reference only (no file storage exists yet). Default categories: Rent and Maintenance; Electricity and Water; Staff-related Expenses; Salon Supplies; Product Purchases; Marketing and Advertising; Equipment and Repairs; Miscellaneous Expenses.

## 7. Permissions and roles

New permissions: `payroll.read`, `payroll.read_own`, `salary.manage`, `payroll.generate`, `payroll.review`, `payroll.approve`, `payroll.finalize`, `payroll.pay`, `advance.request`, `advance.read`, `advance.approve`, `advance.pay`, `expense.create`, `expense.read`, `expense.approve`, `expense.approve_any`, `expense.pay`, `expense.category.manage`, `finance.configure`.

| Role | Granted |
|---|---|
| Owner | all 19 |
| Manager (`branch_manager`, own branches) | payroll read/generate/review, own payroll, advance request/read/approve/pay, expense create/read/approve (within limit)/pay. Not: salary amounts, payroll approval/finalization/payment, settings, categories |
| Staff | own payroll (`payroll.read_own`), request own advances |
| Accountant (retired legacy role, membership scope) | read payroll, advances and expenses |
| **Receptionist (front desk)** — new role `front_desk`, branch-scoped, assignable by an Owner | invoice create/read, payment record, discount apply, refund approve (within the configured limits), membership read/issue, appointment read/create (customer access for billing), staff read (names; contact masked), catalogue/branch/organization/notification read. No payroll, salary, advance, expense, settings, staff administration, inventory or user management |

Legacy Receptionist and Accountant memberships are not converted. Discount and refund limits are the existing Phase 6 organization settings plus the new branch overrides; people with `discount.override` / `refund.override` (Managers, Owners) are not limited.

## 8. API (all under `/api/v1/organizations/{organization_id}`)

Settings: `GET/PUT /finance/settings`, `PUT /finance/settings/branches/{branch_id}`, `GET /finance/summary?month&branch_id`. Categories: `GET/POST /expense-categories`, `PUT /expense-categories/{id}`. Expenses: `GET/POST /expenses`, `GET/PUT /expenses/{id}`, `POST /expenses/{id}/submit|approve|reject|pay|cancel`, `GET /expenses/export.csv`. Salaries: `GET/POST /salaries`, `POST /salaries/{id}/end`. Payroll: `GET /payroll/runs`, `POST /branches/{branch_id}/payroll/runs`, `GET /payroll/runs/{id}`, `GET /payroll/runs/{id}/export.csv`, `POST /payroll/runs/{id}/submit|approve|reject|finalize|pay`, `POST /payroll/lines/{id}/adjustments`, `GET /payroll/my`. Advances: `POST /advances`, `GET /advances`, `GET /advances/my`, `GET /advances/summary`, `GET /advances/export.csv`, `POST /advances/{id}/approve|reject|pay|cancel`. Forty routes, all in the authorization registry.

## 9. Frontend routes

`/finance` (dashboard), `/expenses`, `/expenses/categories`, `/payroll`, `/payroll/runs/:runId`, `/payroll/salaries`, `/advances`, `/my/advances`, `/my/payslips`, `/finance/settings`, `/front-desk` (front-desk workspace). Leave types gain an "unpaid" switch on the leave screen. Lists are stacked cards (no horizontal scrolling on phones); amounts are shown in ₹ with Indian grouping.

## 10. Known limitations and deferred decisions

* Overtime, incentives, commissions and statutory deductions are not implemented (architecture allows `other_earnings` / `other_deductions`, always 0 today). Leave requests are whole-day only; a paid half-day leave is recognised through the day's `HALF_DAY` attendance record.
* Absences count scheduled working days only (employees without a schedule cannot be marked absent except by an `ABSENT` record).
* Attendance and schedules are read at the payroll branch; work at a second branch is not counted.
* Receipts are text references only in Phase 8 (owner decision). **Future enhancement:** secure file uploads (private storage bucket, size/type limits, malware scanning, signed short-lived URLs, branch-scoped access, retention). No partial or insecure attachment code exists.
* Payment records cannot be voided or reversed in Phase 8; a mistaken payment is handled outside the system or through an adjustment (a future reversal workflow would be an additive append-only record).
* No approval workflow beyond one approver per step; no multi-level expense approval chains.
* The front-desk role creates customers and appointments **at its assigned branch only** (owner decision): the customer is linked to the creator's branch, appointments at another branch are refused, and the role has no organization-wide access. It cannot edit customers (no `appointment.update`).
* **Discount and refund limits (T-52 kept, owner decision):** separate, Owner-configurable limits (Billing settings per organization, Financial settings per branch override); nothing is hard-coded. Until a limit of that kind is configured the Receptionist (front desk) cannot independently approve it (`discount_limit_not_configured` / `refund_limit_not_configured`); the manager-level override right is the approval path; managers and the Owner keep their previous behaviour.
* Exports are CSV only.

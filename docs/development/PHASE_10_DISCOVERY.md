# Phase 10 discovery — reports, business intelligence and staff performance

Date: 2026-11-20 · Branch `main`, HEAD `9af66e7` (Phase 9) · **Discovery only.** No application code, migration, test or
configuration was changed. Nothing was run against a hosted system; no secret was read.

Everything below was taken from the repository as it is today. Where something was **not verified**, it says so. Where a
formula needs a business rule the owner has not given, it is listed in section 16 with a recommended default and is
**not** decided here.

---

## 1. Existing implementation inventory

### 1.1 What reporting exists today

| Area | What exists | Where |
|---|---|---|
| Finance dashboard | One month: expenses, payroll runs, salary advances; by branch and category; 6-month trend. Each block appears only if the caller holds the matching read permission. | `services/finance_report_service.py`, `GET /finance/summary`, `pages/finance/FinanceDashboardPage.tsx` |
| Daily collection report | One branch, one **business day** in the branch time zone: invoices issued, discounts, tax, membership fees, received / refunded / net **per payment method**, outstanding from that day, cash reconciliation. Requires `report.financial` at the branch; every view is written to the audit log (`report.viewed`, decision D-15). | `billing_service.collection_summary` / `_day_totals`, `GET /branches/{id}/billing/summary` |
| Inventory overview | Per-branch counts (products with stock, low, negative, expired batches). | `inventory_service._branch_comparison`, `GET /inventory/overview` |
| Inventory movement report | Sum of stock movements by branch, product and movement type for a date range. | `inventory_service.movement_summary`, `GET /inventory/reports/movements` |
| Complaints / reviews | Summary counts only (Phase 9 list screens). **No** ratings distribution, trends or resolution-time reporting. | `complaint_service`, `review_service` |
| Appointments, customers, attendance, leave | List and detail screens only. **No** aggregate reporting. | `appointment_service`, `attendance_service`, `leave_service` |
| Staff performance | **None.** | — |

There is no organization-wide dashboard, no appointment, customer, revenue-by-service or staff report, and no
profitability view.

### 1.2 Export, PDF and charting

* **CSV:** one endpoint, `GET /expenses/export.csv` (`expense_service.expenses_csv`, Python `csv` module, same filters and
  permission as the screen). Frontend downloads use a Blob in a few pages (`ExpensesPage`, `PayrollRunPage`, `PosPage`,
  inventory `ImportPage`).
* **PDF:** `reportlab` (backend, used for invoice PDFs in `invoice_pdf.py`; `pypdf` is a test-only dependency used to read
  PDFs back). **XLSX:** `openpyxl` (used for the stock-sheet import).
* **Charting:** **no chart library** in `frontend/package.json` (React 19, Tailwind 4, shadcn/base-ui, i18next, no code
  splitting, bundle about 0.8 MB). The existing dashboards are semantic sections with cards and lists
  (`CardList`/`CardRow`, `Money`), including the 6-month trend. Nothing draws SVG charts today.
* **Throttling:** `core/throttle.py` exists (usable for heavy report and export routes; not inspected in detail).

### 1.3 Data model (source tables), as implemented

| Domain | Tables and the columns Phase 10 needs |
|---|---|
| Billing | `invoices` (`kind` service/membership, `status` issued/cancelled, `subtotal`, `discount_total`, `total`, `taxable_total`, `tax_total`, `tax_rate_percent`, `tax_treatment` inclusive/not_applied, `member_pricing_applied`, `issued_at`, `cancelled_at`, `branch_id`, `customer_id`, `appointment_id`, `seller_snapshot`); `invoice_lines` (`line_type` service/membership/product, `service_id`, `variant_id`, `product_id`, `staff_id` **nullable**, `gross_amount`, `discount_amount`, `net_amount`, `taxable_amount`, `tax_amount`, `price_basis`, `service_started_at/ended_at` optional); `payments` — **the ledger**: `kind` payment/refund, `method` cash/upi/card, `amount > 0`, `recorded_at`, never updated; `membership_cards` (lifetime, no expiry, active/revoked); `cash_reconciliations`; `billing_settings`, `branch_tax_settings` (branch GSTIN and rate). |
| Expenses / payroll | `expenses` (`expense_date`, `amount`, `category_id`, `branch_id`, `status` incl. SUBMITTED/APPROVED/PAID); `expense_categories`; `payroll_runs` (`period_start/end`, `status`, `gross_total`, `unpaid_deduction_total`, `advance_recovery_total`, `net_total`, `paid_before_payment_records` legacy flag); `payroll_lines` (individual salary: **sensitive**); `payroll_payments` (`payment_date`, `amount`); `salary_advances`, `advance_recoveries`. |
| Appointments | `appointments` (`status` PENDING/CONFIRMED/IN_PROGRESS/COMPLETED/CANCELLED/NO_SHOW, `source` internal/customer/walk_in, `starts_at`, `completed_at`, `staff_id`, `requested_staff_id`, `branch_id`, `customer_id`, `cancelled_reason`); `appointment_services`; `appointment_status_history` (append-only; `event_type` includes `rescheduled`, `status_changed`; `from/to_starts_at`, `changed_by`). |
| Customers | `customers` (`created_at`, `status`, `user_profile_id`), `customer_branch_links`, `membership_cards`. (`memberships` is the *user-role* table, not a customer membership.) |
| Inventory | `stock_movements` (ledger; `movement_type` opening, inward, outward, consumption, wastage, damage, expiry_writeoff, adjustment, transfer_out, transfer_in, sale, reversal; signed `quantity` in base unit; `occurred_at`); `stock_levels`; `stock_batches` (`expiry_date`); `branch_stock_settings.min_stock`; `inventory_settings.expiry_alert_days` (NULL until decided); `purchase_order_lines.unit_cost` and `goods_receipt_lines.unit_cost` (**both nullable**, per batch); `service_consumptions` / `_lines` (service → product usage, with `staff_id`); `invoice_stock_postings`. **Stock movements carry no cost.** |
| Staff | `staff_members`, `staff_branch_assignments`, `staff_service_skills`, `staff_schedules` / `_overrides`, `attendance_records` (`status` PRESENT/ABSENT/LATE/HALF_DAY/ON_LEAVE/PENDING_REVIEW, punch in/out), `leave_requests` (`status`, dates, `leave_types.is_paid`). |
| Experience | `reviews` (`rating` 1–5, `status`, `branch_id`, `staff_id`, `appointment_id`, `withdrawn_at`, `edit_count`, original values), `review_responses`, `review_moderation_history`; `complaints` (`status`, `priority`, `branch_id`, `assigned_staff_id`, `category_id`, `submitted_at`, `resolved_at`, `closed_at`, `reopen_count`, `due_at`, `submitted_via`), `complaint_status_history`. |

### 1.4 Permissions and who holds them (from the golden `role_bundles.json`)

Existing report-related permissions: **`report.financial`** (branch-level; accountant, branch_manager, owner),
**`inventory.report`** (accountant, branch_manager, owner). Relevant read permissions: `invoice.read`, `expense.read`,
`payroll.read`, `payroll.read_own`, `advance.read`, `attendance.read`, `leave.read`, `appointment.read`, `review.read`,
`review.read_about_me`, `complaint.read`, `complaint.read_involved`, `membership.read`, `staff.read`.

| Role | Relevant permissions today |
|---|---|
| owner | everything above (organization-wide) |
| branch_manager (branch-scoped) | all of the above **including `payroll.read`**, `report.financial`, `inventory.report`, `attendance.read`, `leave.read`, `review.read`, `complaint.read` |
| accountant | `report.financial`, `inventory.report`, `inventory.read`, `expense.read`, `payroll.read`, `invoice.read`, `staff.read`, `audit.read` |
| front_desk, receptionist | `invoice.read`, `appointment.read`, `membership.read`, `staff.read` (+ `complaint.read` for front_desk); no report permission |
| staff (branch-scoped) | `payroll.read_own`, `review.read_about_me`, `complaint.read_involved`, `attendance.punch`, `leave.request`, `advance.request`; **no** `invoice.read`, `appointment.read`, `attendance.read` |
| customer | none relevant |

### 1.5 RLS as it affects reporting

* Requests run as the restricted `salonos_app` role (`SET LOCAL ROLE`, NOBYPASSRLS) with a transaction-local
  `app.auth_user_id`; every table has RLS enabled **and forced**. A report written as an ordinary query through the
  request session is **automatically** limited to what the caller may read.
* `invoices`, `invoice_lines`, `payments`: SELECT needs `invoice.read` or `report.financial` at the branch.
* `appointments`: `appointment.read` at the branch, or own staff row, or own customer row.
* `attendance_records`: `attendance.read` at the branch, or own staff row. `leave_requests`: `leave.read`/approver scope,
  or own staff row.
* `payroll_lines`: `payroll.read` or own line. `reviews`: staff see only PUBLISHED, non-withdrawn reviews about
  themselves, with no customer name (Phase 9, D7). Complaints: staff see only the ones they are involved in and only the
  internal notes they wrote.
* **Consequence for staff personal reports:** a staff member cannot read their own invoice lines (no `invoice.read`), so
  "my attributed revenue" cannot be produced by a plain query. It needs a narrow `SECURITY DEFINER` helper (section 10).

---

## 2. Reusable infrastructure (and what must not be duplicated)

| Reuse | For |
|---|---|
| `AuthContext` (`has_permission(perm, org, branch)`, `has_permission_anywhere_in`), `require_*` dependencies | route guards; the finance summary's "sections drop out when the caller lacks the permission" pattern |
| Request session with forced RLS | the real data boundary; no service role anywhere |
| `billing_math` (`money`, rounding) and `Decimal` everywhere | no float arithmetic in any report |
| `collection_summary` / `_day_totals` / `_sums` | the **reference implementation** for collected, refunded, outstanding. Phase 10 numbers must reconcile with it (a test) |
| `payroll_calc.month_bounds`, `payroll_service.money_state` | payroll periods; paid vs outstanding of finalized runs |
| `inventory_service.movement_summary`, `list_levels`, `list_batches` | stock quantities; extend rather than rewrite |
| `record_audit_event` (`report.viewed` precedent) | view and export auditing |
| `expense_service.expenses_csv` + the Response/`Content-Disposition` pattern | CSV export shape |
| `reportlab` | PDF export (already a dependency and already tested via `pypdf`) |
| Frontend: `useResource`, `DataBoundary`, `CardList`/`CardRow`, `Money`, i18n typed-hook pattern (`useFin`, `useFb`), `useKept`, Sheet | screens |
| Authz registry (`tests/authz/route_registry.json`) and its golden tests | every new route must be classified; additions only |

**Findings to reconcile (existing behaviour, not changed in discovery):**

1. `finance_report_service` loads rows into Python and sums them; fine for a month, not for year-over-year or
   organization-wide reports. Phase 10 aggregates in SQL.
2. The existing finance dashboard's `expenses.total` counts **SUBMITTED + APPROVED + PAID** (`COUNTED`); an unapproved
   expense is therefore in the headline. A profit calculation should not use that rule (decision D8).
3. The existing dashboard's payroll `net_total` sums **every run of the month regardless of status** (DRAFT and rejected
   included). It must not feed a cost figure; Phase 10 uses finalized/paid runs only (decision D9).
4. `_day_totals` computes outstanding as `invoice.total − Σ payments(kind='payment')` and ignores refund rows. That is
   consistent only if a refund is treated as a **reduction of the invoice's value** (value after refund = total −
   refunded; collected after refund = paid − refunded; so outstanding stays `total − paid`). The system has no credit
   note and refunds are only blocked on cancelled invoices, so this interpretation must be confirmed by the owner
   (decision D3) and then stated in every report.

---

## 3. Metric definitions

Conventions for every metric below:

* **Amounts:** `Decimal`, INR, two places, rounded half-up. Never float.
* **Period:** `[from, to]` in **business dates**; a date is interpreted in the **branch's** time zone
  (`branches.timezone`, nullable). A branch with no time zone is **excluded and flagged** ("time zone not set"), never
  silently treated as UTC (Phase 4 rule: unknown stays unknown). Organization-wide totals bucket each branch by its own
  local date, then add.
* **Branch scope:** the branches in which the caller holds the metric's permission, intersected with the requested
  branch filter. RLS is the second layer.
* **Status rules** are stated per metric. A metric never silently includes drafts, pending or cancelled records.
* Each metric is displayed with its **definition on screen** (an info panel generated from a single metric catalogue
  module in the backend, so the text and the SQL cannot drift apart).

### 3.A Financial

| Metric | Formula | Source of truth | Date attribution | Branch attribution | Known limitations |
|---|---|---|---|---|---|
| **Gross billed** | Σ `invoice_lines.gross_amount` over lines of **issued** invoices | `invoice_lines` joined to `invoices` | invoice `issued_at`, branch local date | `invoices.branch_id` | Includes membership-fee lines unless split by `line_type` (shown separately) |
| **Discounts** | Σ `invoice_lines.discount_amount` (issued) | `invoice_lines` | `issued_at` | invoice branch | Invoice-level `discount_total` is derived; line values are the source. Reason is per line |
| **Net billed (GST-inclusive)** | Σ `invoices.total` (issued) = gross − discounts | `invoices` | `issued_at` | invoice branch | Cancelled invoices excluded: **a later cancellation changes past periods** (decision D4); "cancelled in period" is shown separately by `cancelled_at` |
| **Tax (GST)** | Σ `invoices.tax_total` (issued); taxable = Σ `taxable_total` | `invoices` (values **snapshotted at issue**: `tax_rate_percent`, `seller_snapshot`) | `issued_at` | invoice branch | Prices are GST-inclusive; tax is extracted. Membership invoices have `tax_treatment = not_applied` (tax 0). **Reports read the snapshot and never recompute from today's branch GST settings**, which preserves the branch-specific registration model. Not a GST return |
| **Net billed ex-GST (headline revenue)** | Σ `invoices.taxable_total` (issued) | `invoices` | `issued_at` | invoice branch | See refunds below |
| **Refunds** | Σ `payments.amount` where `kind='refund'` | `payments` ledger | **`recorded_at`** (the day the money went out), not the invoice date | `payments.branch_id` | Refund rows carry no tax split (apportionment pro rata to the invoice's tax ratio is an approximation, decision D3) |
| **Collected revenue** | Σ payments(`kind='payment'`) − Σ refunds | `payments` | `recorded_at` | `payments.branch_id` | **Never derived from appointment values or invoice totals.** Partial payments are separate rows and are summed once. Payments for an invoice issued in another period are shown in the period received (cash view) |
| **Payment-method breakdown** | the same, grouped by `method` (cash, upi, card) | `payments` | `recorded_at` | payment branch | Equals the daily collection report summed over days (reconciliation test) |
| **Outstanding receivables** | per issued invoice: `total − Σ payments(kind='payment')`, summed where positive | `invoices`, `payments` | **as of a date** (a point-in-time figure); ageing buckets by `issued_at` | invoice branch | Needs `billing_settings.allow_outstanding_balance`; reproduces `_day_totals`. Overpayment cannot occur by construction |
| **Service-wise revenue** | Σ `invoice_lines.taxable_amount` (and net) where `line_type='service'`, grouped by `service_id` (and `variant_id`) | `invoice_lines` | `issued_at` | line branch | Uses the line description snapshot for names; later catalogue renames do not rewrite history. Discount shown separately |
| **Product (retail) revenue** | same for `line_type='product'` | `invoice_lines` | `issued_at` | line branch | Cost of goods not available (stock movements have no cost) |
| **Membership fees** | Σ invoice total where `kind='membership'` (issued) | `invoices` | `issued_at` | `invoices.branch_id` (issuing branch) | Lifetime card, no expiry, so no renewals and no deferral |
| **Expenses** | Σ `expenses.amount` with status **APPROVED or PAID** (SUBMITTED shown separately as "awaiting approval") | `expenses` | `expense_date` | `expenses.branch_id` | GST on expenses / input credit not modelled. Whether stock purchases are also entered as expenses is unknown (double-count risk, decision D10) |
| **Payroll cost (accrual)** | for runs with status FINALIZED / PARTIALLY_PAID / PAID in the period: cost = Σ over included lines of `gross_earnings − unpaid_deduction + Σ adjustments` (**the earlier shortcut `net_total + advance_recovery_total` was verified wrong because it omits post-finalization adjustments; see `PHASE10_DESIGN.md` §2.1**) | `payroll_runs` | run `period_start` month | `payroll_runs.branch_id` | Employer contributions, bonuses, incentives are not in the data. Advances are not an expense (they are recovered) |
| **Payroll paid / outstanding** | paid = Σ `payroll_payments.amount` by `payment_date`; outstanding = finalized net − paid (via `money_state`) | `payroll_payments`, `payroll_runs` | `payment_date` (cash view) | payment branch | Legacy runs flagged `paid_before_payment_records` are labelled exactly "Legacy settled" (no payment date invented; not a dated cash transaction; Q6 closed in `PHASE10_DESIGN.md`) |
| **Branch operating margin (management estimate)** | see section 4.3 | combination | mixed (stated) | per branch | **Not audited profit**; completeness panel is mandatory |

### 3.B Appointments

| Metric | Formula | Source | Date / branch | Limitations |
|---|---|---|---|---|
| Total appointments | count of appointments (any status) | `appointments` | `starts_at` branch-local date; `branch_id` | Includes future and PENDING |
| Completed | `status='COMPLETED'` | `appointments` | `starts_at` | `completed_at` is available if the owner prefers completion date |
| Cancelled | `status='CANCELLED'` | `appointments` | `starts_at` (and *cancelled-on* date from history) | **Who cancelled** (customer or salon) is only inferable from `appointment_status_history.changed_by` and `source` |
| No-shows | `status='NO_SHOW'` | `appointments` | `starts_at` | — |
| Rescheduled | count of **distinct appointments** with a history event `event_type='rescheduled'` in the period (events counted separately) | `appointment_status_history` | event `created_at` | One appointment can be rescheduled several times |
| Completion rate | COMPLETED ÷ (COMPLETED + CANCELLED + NO_SHOW) | `appointments` | `starts_at` | Open future appointments are excluded from the denominator; stale PENDING/CONFIRMED appointments in the past are reported as a data-quality line (decision D16) |
| Cancellation rate | CANCELLED ÷ same denominator | `appointments` | `starts_at` | same |
| No-show rate | NO_SHOW ÷ same denominator | `appointments` | `starts_at` | same |
| Peak booking periods | counts by weekday × hour of `starts_at` in branch time; also "booked-at" pattern by `created_at` | `appointments` | branch local time | Needs branch time zone; shows counts, not utilisation (utilisation needs staff schedules and is a later enhancement) |
| Source mix | by `source` (internal, customer, walk_in) | `appointments` | `starts_at` | — |

### 3.C Customers

| Metric | Formula | Source | Limitations |
|---|---|---|---|
| New customers | customers whose **first COMPLETED appointment (or first issued service invoice)** falls in the period | `appointments` / `invoices` | `customers.created_at` is when the record was made, not the first visit; walk-in duplicates inflate the count (identity merge exists in `customer_identity`, quality varies) |
| Returning customers | customers with a completed visit in the period **and** at least one earlier completed visit | `appointments` | — |
| Retention | of customers with a completed visit in period P, the share who have another within the retention window W (**W is an owner decision, D15**) | `appointments` | The latest periods are right-censored (not enough time has passed); shown as "incomplete" |
| Visit frequency | completed visits per active customer in the period; distribution (1, 2, 3+) and median days between visits | `appointments` | — |
| Average customer spend | Σ net billed ex-GST (service + product) ÷ distinct customers invoiced; also per visit (average bill) | `invoices` | Membership fees reported separately |
| Membership performance | cards issued / revoked in period (`membership_cards`), membership fee revenue, members vs non-members: average bill and visit frequency (`invoices.member_pricing_applied`) | `membership_cards`, `invoices` | **Member savings cannot be computed exactly**: the regular price is not stored on a member-priced line. Lifetime cards have no renewal or churn |

### 3.D Inventory

| Metric | Formula | Source | Limitations |
|---|---|---|---|
| **Stock quantity** | `stock_levels.quantity` per branch and product (base unit) | `stock_levels` | Authoritative; equals Σ movements (existing invariant) |
| **Stock value** | Σ quantity × unit cost, cost per decision D9 (recommended: **weighted average of costed goods-receipt lines**) | `stock_levels`, `goods_receipt_lines.unit_cost` | `unit_cost` is optional and movements have no cost, so value is **partial**: products without any cost are listed as "uncosted" with a count, never valued at zero silently |
| **Stock consumption** | −Σ quantity for `movement_type` in (`consumption`, `outward`) net of their `reversal`s; by product, branch, service (via `service_consumptions`), staff | `stock_movements`, `service_consumptions` | Policy values (consumption trigger, partial kits) are still undecided (P7), so only **confirmed** consumptions exist; services never confirmed show as a gap |
| **Wastage** | −Σ quantity for `wastage`, `damage` (net of reversals); value if costed | `stock_movements` | Reason text is free text; no categories |
| **Expiry losses** | −Σ quantity for `expiry_writeoff` (value if costed); "expired but not written off" = batches with `expiry_date` past and positive remaining | `stock_movements`, `stock_batches` | **Expiring soon** needs `expiry_alert_days` (NULL until the owner decides) |
| **Product movement** | movement totals by type per product (existing `movement_summary`), fast / slow movers by consumption + sale | `stock_movements` | Transfers shown separately and excluded from organization-wide consumption |
| **Reorder requirements** | products where `quantity ≤ branch_stock_settings.min_stock` (existing `is_low`), grouped by supplier | `stock_levels`, `branch_stock_settings`, `product_inventory_profiles.default_supplier_id` | **Only a minimum exists**: no par/target level or lead time, so *how much* to order is not computed (decision D20) |

Reversal handling is explicit: a `reversal` movement cancels the movement it points to (`reverses_movement_id`); reports
attribute the reversal to the **original** movement's type and the original's date.

### 3.E Staff performance

All staff metrics are **context for a manager**, not scores. No composite ranking is produced by default (decision D12).

| Metric | Formula | Source | Date / branch | Limitations |
|---|---|---|---|---|
| Appointments handled | COMPLETED appointments with `staff_id` = staff | `appointments` | `starts_at`; appointment branch | Appointment-level staff only; assistants are not recorded |
| Services completed | count of `invoice_lines` (`line_type='service'`) with `staff_id` | `invoice_lines` | `issued_at`; line branch | `staff_id` is **nullable**: unattributed lines are shown as "unassigned", never spread |
| Attributed revenue | Σ `invoice_lines.taxable_amount` (and net) of that staff's lines, **billed basis** | `invoice_lines` | `issued_at` | Billed, not collected: payments are per invoice. Shared services cannot be split. Whether staff may see this is decision D13 |
| Average service value | attributed revenue ÷ services completed | derived | same | Mix effects (service price differs); show alongside the service mix |
| Attendance | counts by status (PRESENT, LATE, HALF_DAY, ABSENT, ON_LEAVE, PENDING_REVIEW) and total punched hours | `attendance_records` | `attendance_date`; record branch | **Attendance *rate* needs the expected working days** from `staff_schedules`/overrides; where no schedule exists only counts are shown. Location is not collected (Phase 4 rule) |
| Leave | approved leave days (paid vs unpaid by `leave_types.is_paid`), by period | `leave_requests` | overlap with the period | — |
| Customer ratings | mean and count of `reviews.rating` by `staff_id` | `reviews` | `created_at` | Basis of inclusion is decision D14; **show n always; suppress the average below a minimum n** (default 5) |
| Reviews | rating distribution 1–5, counts by status | `reviews` | same | Staff see only PUBLISHED items; managers see more, so the **screens can legitimately show different counts** (labelled) |
| Complaints involving staff | count of complaints where `assigned_staff_id` = staff or the staff served the linked appointment | `complaints` | `submitted_at` | Sensitive; a complaint is an allegation, not a finding. Managers/owner only by default (D12) |
| Productivity trends | per month: services, attributed revenue per **attended day** and per **punched hour**, compared with the person's own previous periods | `invoice_lines`, `attendance_records` | month, branch-local | Meaningful only with complete attendance and attribution; shown with a data-completeness note; **not** an employment decision tool |

### 3.F Customer experience

| Metric | Formula | Source | Limitations |
|---|---|---|---|
| Average rating | mean `reviews.rating` (basis D14), by branch / service / staff / month | `reviews` | Self-selected sample; show n and response rate = reviews ÷ completed appointments |
| Review distribution | counts of 1–5 | `reviews` | — |
| Complaint volume | complaints submitted in the period, by branch, category, priority, source (`submitted_via`) | `complaints` | Counts only; complaint text is **never** in any report (Phase 9 privacy rule) |
| Complaint resolution time | `resolved_at − submitted_at`: median, 90th percentile, and open-age of unresolved | `complaints` | `resolved_at` is trigger-set at first RESOLVED; no SLA exists (P9-01), so no "breach" figure |
| Reopened complaints | count and share with `reopen_count > 0` | `complaints` | — |
| Branch satisfaction trend | monthly mean rating and complaint rate (complaints per 100 completed appointments) per branch | `reviews`, `complaints`, `appointments` | Small branches give noisy months; show n and use quarter view when n is small |

---

## 4. Financial accuracy (the critical part)

### 4.1 The separations the module must keep

| Concept | Definition | Never confused with |
|---|---|---|
| **Billed** | issued invoices, by `issued_at` | appointment values (an appointment has no price; only invoice lines do) |
| **Collected** | ledger payments minus ledger refunds, by `recorded_at` | billed |
| **Outstanding** | a point-in-time balance of issued invoices | a period flow |
| **Refunds** | ledger `refund` rows, by the date paid out | cancellations (an invoice can only be cancelled when its net received amount is zero) |
| **Discounts** | line-level, reason and approver kept | price differences between regular and member prices |
| **GST** | extracted at issue from the GST-inclusive price using the branch's registration and rate **at that time** | any recomputation from current settings |
| **Expenses** | approved/paid expense records | stock purchases (decision D10) and advances |
| **Payroll paid** | `payroll_payments` | payroll cost (accrual) and net payable |
| **Payroll outstanding** | finalized net − paid | draft runs |

### 4.2 Rules that prevent the usual errors

* Partial payments are separate ledger rows and are summed once; collected never exceeds what was paid; the sum over
  days of the daily collection report equals the period figure (test).
* Appointment status never enters a money figure. A completed appointment with no invoice is reported as a
  **"completed, not invoiced"** count (a leakage signal), not as revenue.
* Every money total is accompanied by its **basis label** (billed / collected / accrual / cash) and its **data
  completeness** line (for example "2 of 14 products have no cost").
* GST is reported from invoice snapshots. Branches whose registration or rate is missing are listed; no rate is guessed.
* Membership fees are separate from service revenue (different `kind`, no tax applied).
* A report that mixes bases (profit) says which basis each line uses.

### 4.3 Proposed profitability formula (management estimate, **not audited profit**)

Per branch, per period (accrual-style, in branch local dates):

```
Revenue (ex-GST)        = Σ taxable_total of issued invoices            [service + product + membership]
− Refunds (ex-GST est.) = Σ refunds paid in period × (invoice taxable ÷ invoice total)     [approximation, D3]
= Net revenue

− Direct stock cost     = Σ consumption + sale stock movements × weighted-average cost   [only costed items]
− Payroll cost          = Σ line-level (gross − unpaid deduction + adjustments) of FINALIZED+ runs of the period
− Operating expenses    = Σ APPROVED and PAID expenses by expense_date (excluding the category that records stock purchases, D10)
= Operating margin (management estimate)
```

Cash view alongside (not mixed into the margin): collected − refunds, expenses by payment, payroll by `payment_date`.

**Missing cost data that must be shown as a completeness panel next to the number:**

1. Cost of stock where `unit_cost` was never entered (and no cost on movements at all).
2. Employer-side payroll costs (contributions, bonuses, incentives) and any commission: no data.
3. Allocation of head-office/shared costs between branches: no data (expenses carry one branch).
4. GST payable/input credit, depreciation, loan interest, taxes, owner drawings: not modelled.
5. Payment-gateway/card fees: not recorded.
6. Membership fee revenue is recognized when issued (lifetime card, no deferral).
7. Draft/unfinalized payroll and unapproved expenses for the period (shown as "pending, not included").

The label on screen is **"Operating margin (management estimate)"**, with an explicit "Not audited; excludes …" line. The
words "profit" or "net profit" are not used without a qualifier.

---

## 5. Source-of-truth mapping (summary)

| Question | Truth | Never use |
|---|---|---|
| What was sold | `invoice_lines` | appointments, `appointment_services` |
| What was received/returned | `payments` ledger | invoice totals |
| What a branch charged tax at | `invoices` snapshot columns | `branch_tax_settings` today |
| Whether a visit happened | `appointments.status` (+ `completed_at`) | invoices alone (walk-ins can have no appointment; one appointment may not be invoiced) |
| Who did the work | `invoice_lines.staff_id` for revenue, `appointments.staff_id` for visits | `requested_staff_id` |
| Stock on hand | `stock_levels` | recomputing from partial movement lists |
| Stock used / lost | `stock_movements` by type, net of reversals | `service_consumptions` alone |
| Expense / payroll cost | `expenses` (APPROVED, PAID), finalized `payroll_runs` | the existing dashboard totals (D8, D9) |
| Customer experience | `reviews`, `complaints` | notifications, audit log |

---

## 6. Dashboard architecture

Every screen: date range (presets: today, 7/30/90 days, this/last month, this/last quarter, this year, custom), branch
filter limited to permitted branches, a comparison toggle (previous period), data-completeness banner, and an
"explain this number" panel. Every chart has an adjacent data table and works without colour alone.

**Owner (organization-wide)**

1. Overview: net billed ex-GST, collected, outstanding, expenses, payroll cost, operating margin (estimate), appointments
   completed, completion/cancellation/no-show rates, rating, open complaints, with previous-period change.
2. Branch comparison: one row per branch for the same metrics (table first, bar chart second).
3. Financial: billed vs collected, discounts, refunds, GST, payment-method mix, receivables ageing, service/product
   revenue, expenses by category, payroll accrual and paid, margin with completeness panel.
4. Customers: new vs returning, retention, visit frequency, average spend, membership performance.
5. Staff performance: per-staff table per branch (counts, attributed revenue, attendance, rating with n, complaints
   involved), trends, no ranking score.
6. Inventory: stock value (partial), consumption, wastage, expiry losses, reorder list, movers.
7. Customer satisfaction: rating trend, distribution, complaint volume, resolution time, reopen rate, by branch.

**Manager (assigned branches only):** the same sections restricted to their branches (one or several), without
organization totals; no individual salary lines (payroll appears as branch cost totals only).

**Staff (personal):** own appointments and completed services (counts, service mix), own attendance and leave balance and
history, own published reviews (no customer names) and rating with n, own complaints-involved count only if the owner
enables it (D12), own revenue only if the owner enables it (D13). Never payroll lines here (the existing payslip screen
stays the only salary view), never other staff, never customer lists.

**Accountant:** financial section only (billed, collected, receivables, GST, expenses, payroll cost totals, margin
completeness) and inventory valuation. **Front desk / receptionist:** no Phase 10 dashboards (their existing screens are
unchanged).

---

## 7. Technical architecture

### 7.1 Backend

New service package `app/services/reporting/` (new files only):

* `periods.py` — period/branch-timezone bucketing, comparison ranges (single place where "business date" is defined).
* `scope.py` — resolves the caller's permitted branches for a given permission; **intersects** with requested branches;
  never trusts a client-supplied branch.
* `catalogue.py` — the metric catalogue: id, label, formula text, source, date rule, branch rule, limitations (feeds the
  on-screen explanation, the CSV header comment, the PDF footer and the docs).
* `financial.py`, `appointments.py`, `customers.py`, `inventory.py`, `staff.py`, `experience.py`, `overview.py`,
  `insights.py`, `export.py`.

All aggregation is **SQL `GROUP BY`** through the request session (RLS applies). Money is summed in the database as
`numeric`; no Python float, no row-by-row loops over invoices. Results are Pydantic models with money as strings (the
existing convention). Every response includes `scope` (branches used), `period`, `basis` labels and `completeness`
messages.

### 7.2 API plan (all under `/api/v1/organizations/{organization_id}/reports`, all GET)

| Route | Permission (see section 9) |
|---|---|
| `/overview` | any report permission; sections included per permission |
| `/financial/summary`, `/financial/revenue-by-service`, `/financial/payments`, `/financial/receivables`, `/financial/tax`, `/financial/profitability` | `report.financial` (+ `expense.read` / `payroll.read` for the cost lines) at the branch |
| `/appointments/summary`, `/appointments/peak-times` | `report.operations` |
| `/customers/summary`, `/customers/retention`, `/customers/membership` | `report.operations` |
| `/inventory/summary`, `/inventory/consumption`, `/inventory/wastage`, `/inventory/reorder` | `inventory.report` (existing) |
| `/staff/performance`, `/staff/{staff_id}/performance`, `/staff/trends` | `report.staff` |
| `/me/performance` | `report.read_own` |
| `/experience/summary`, `/experience/complaints`, `/experience/trends` | `review.read` and `complaint.read` (existing) |
| `/insights` | `report.insights` |
| `/{report}/export.csv`, `/{report}/export.pdf` | the report's own permission **and** `report.export` |

Rate-limit export and heavy routes with the existing throttle. A hard maximum range (for example 24 months) and a page
limit on row-level breakdowns protect the database.

### 7.3 Database strategy

* **Live SQL first.** At current scale (a small chain; the largest tables are invoice lines, payments, appointments,
  stock movements) indexed group-by queries are adequate. No materialized views, summary tables or background jobs in
  Phase 10; add them only if measurements on realistic synthetic data show a problem.
* **One migration expected (0013, additive):** the new permissions and their role grants, the narrow staff-own helper
  functions (section 10), and the indexes the plans show to be missing. Nothing in 0001–0012 is changed. (Not created now.)
* **Indexes that already exist and are sufficient:** `payments (org, branch, recorded_at)`, `invoices (org, branch,
  issued_at)`, `invoices (org, customer, issued_at)`, `appointments (org, branch, starts_at)` and `(staff_id, starts_at)`,
  `expenses (org, branch, expense_date)`, `reviews (org, branch, created_at)` and `(org, staff_id)`, complaint indexes,
  `attendance_records (staff_id, attendance_date)`, `leave_requests (org, staff_id, start_date)`.
* **Candidate additions (to be proven with `EXPLAIN` first):** `invoice_lines (org, staff_id)` and `(org, branch,
  line_type, service_id)`; `appointments (org, branch, status, starts_at)`; `appointment_status_history (org, branch,
  event_type, created_at)`; `attendance_records (org, branch, attendance_date)`; `stock_movements (org, branch,
  movement_type, occurred_at)` (**not verified** whether one exists beyond the reference index).
* **RLS cost:** policies call `SECURITY DEFINER` functions per row. Large scans on `invoices`/`payments` may be slow;
  this is the main performance risk and is measured in stage 10.1 on a synthetic dataset before any design is frozen.
* **Time zone:** `(ts AT TIME ZONE branch.timezone)::date` per branch (the pattern `_day_totals` already uses).

### 7.4 Frontend

* New pages under `src/pages/reports/` (Overview, Financial, Appointments, Customers, Inventory insights, Staff, Experience,
  My performance, Insights), a `useRpt` typed i18n hook (`en.reports.ts`), `reportsService.ts`, `types/reports.ts`.
* Shared components: `PeriodPicker`, `BranchFilter`, `MetricCard` (value, change, basis label, info), `DataTable`
  (sortable, keyboard accessible), `CompletenessBanner`, `MetricInfo` (definition), `ExportButtons`.
* Navigation entry "Reports" shown by permission; staff see "My performance".
* Strings in `en.reports.ts` only (existing convention).

### 7.5 Charting: recommendation

| Option | For | Against |
|---|---|---|
| **Hand-written accessible SVG, table-first** | no dependency; full control of accessibility (title/desc, patterns, focus, keyboard, text alternative = the table); tiny bundle impact; fits the project's rule against unnecessary dependencies; our charts are simple (bars, lines, stacked bars, sparkline) | we maintain axis/scale code (about 300 lines, unit-testable) |
| Chart library (Recharts, visx, Chart.js) | quick; many chart types; animations/tooltips | adds 100–400 kB to an app that already has a ~0.8 MB single bundle and no code splitting; accessibility is weak by default (canvas, or SVG without text alternatives); React 19/TypeScript 7 compatibility has to be checked; a dependency to keep patched |

**Recommendation: accessible SVG/table-first.** Build four small components (`BarChart`, `LineChart`,
`StackedBar`, `Sparkline`) that always render a visible or screen-reader data table, use two redundant encodings
(position and label, not colour alone), respect `prefers-reduced-motion`, and are lazy-loaded (route-level
`React.lazy`) so the main bundle does not grow. Reconsider a library only if later requirements need interactive
brushing, maps or hundreds of points. Nothing is installed in discovery.

### 7.6 Export

* **CSV** (`csv` module, UTF-8 with BOM for Excel, same dataset function as the screen so numbers cannot differ). Text
  cells beginning with `= + - @` are prefixed to prevent spreadsheet formula injection (**verified: the existing
  `expenses_csv` does not; the owner approved a narrowly scoped fix in stage 10.7, Q2 closed in `PHASE10_DESIGN.md`**). A header comment block states report, period, branches, basis and
  generation time.
* **PDF** (`reportlab`, already present): a summary document per report (title, scope, period, tables, definitions
  footer). Charts are exported as tables in PDF in Phase 10 (no raster charts), which avoids an image dependency.
* **XLSX** (`openpyxl`, present) deferred (decision D22).
* **Permissions:** the export route requires the same permission as the screen plus `report.export`, uses the same
  scope function, runs under the same RLS session, and **never contains more columns than the screen** (shared column
  definitions). Individual salary is never exported by this module. Exports are audited (`report.exported`: who, report,
  period, branches, row count; no data).

### 7.7 Date range and time zone

Inputs are business dates (`from`, `to`, inclusive). Comparison range = same length immediately before. Weeks start on
Monday (decision D18 can change). Branch time zone drives bucketing; branches with no time zone are listed under
"excluded: time zone not set" and never guessed.

### 7.8 Caching

None initially. Reports are read from live tables so that they always match the ledger and RLS; a cache would have to
be per user and per permission set (RLS makes results user-specific) and would add staleness risk to financial numbers.
Revisit only if measured (>1 s at realistic data) and then prefer short-lived per-user server-side caching with the
permission set in the key, never a shared cache.

---

## 8. AI-assisted insights (optional foundation, deterministic)

* **Not AI in the machine-learning sense.** A small rule engine over the same metric functions: compare the current
  period with the previous period and with the trailing average; trigger only when **both** the relative change and a
  minimum sample size exceed thresholds. No external service, no model, no data leaves the system, no cost.
* **Every insight shows its evidence:** the metric, both values, the change, the sample size, the rule and threshold,
  and a link to the underlying report. Wording is neutral and factual ("Cancellations rose from 6% to 11% (n=84 vs 90)").
* **Rules (initial set):** revenue decline vs previous period and vs trailing 3 months; expense category increase;
  cancellation/no-show rate increase; average rating decline; complaint volume increase; wastage and expiry loss rise;
  a staff member's services-per-attended-day change.
* **Thresholds are owner-set** (`report.configure`); until the owner sets them the insight is **off** (consistent with
  the project rule that unknown policy values stay unknown, never defaulted). Suggested starting values are offered in
  the decision list, not applied.
* **Staff-related insights** are visible only to the Owner and the staff member's branch manager, describe patterns
  rather than conclusions, carry the data-completeness caveat, and are never rankings, scores or recommendations about
  employment, pay, discipline or dismissal. No autonomous action of any kind; insights are on-screen only (no
  notifications by default).
* Computed on demand (no storage) in the first version; "dismiss/acknowledge" can be added later with its own table.

---

## 9. Role and permission matrix (proposed)

Existing permissions are reused wherever they already mean the right thing; new ones are few and additive.

| Permission | New? | Scope | Owner | Manager | Accountant | Front desk / Receptionist | Staff | Customer |
|---|---|---|---|---|---|---|---|---|
| `report.financial` | existing | branch | ✔ | ✔ | ✔ | – | – | – |
| `expense.read`, `payroll.read` (cost lines of the financial/margin report) | existing | branch | ✔ | ✔ (branch) | ✔ | – | – | – |
| `inventory.report` | existing | branch | ✔ | ✔ | ✔ | – | – | – |
| `review.read` + `complaint.read` (experience analytics) | existing | branch | ✔ | ✔ | – | complaint.read only → no analytics | – | – |
| `report.operations` (appointments, customers) | **new** | branch | ✔ | ✔ | – | – | – | – |
| `report.staff` (other people's performance) | **new** | branch | ✔ | ✔ | – | – | – | – |
| `report.read_own` (own performance) | **new** | own staff row | ✔ | ✔ | – | – | ✔ | – |
| `report.export` | **new** | with the viewing permission | ✔ | ✔ | ✔ (financial/inventory only) | – | – | – |
| `report.insights` | **new** | branch | ✔ | ✔ | – | – | – | – |
| `report.configure` (insight thresholds, targets) | **new** | organization | ✔ | – | – | – | – | – |

Notes: the Manager bundle must include any permission the Staff bundle gains (`report.read_own`) so the existing
delegate anti-escalation guard keeps working (the Phase 9 lesson). The Owner holds everything by role design. Legacy
Accountant keeps financial reports only. Customers never see reports.

Existing exposure to keep in mind: **branch managers already hold `payroll.read`** (individual payroll lines in their
branch). Phase 10 does not widen that; it never shows an individual's salary in a performance report and never joins
payroll lines to staff performance output.

---

## 10. RLS and security design

* **Scope in two layers.** (1) The service computes the caller's permitted branch set for the metric's permission
  (`ctx.has_permission(perm, org, branch)`), intersects it with the requested branches (a `branch_id` parameter can only
  narrow), and returns 403 for a branch outside the set when explicitly requested; (2) forced RLS on every source table
  still filters rows. A bug in layer 1 cannot widen access because layer 2 does not trust it.
* **No service role, no RLS bypass.** Reports run as `salonos_app`. No `SECURITY DEFINER` aggregate for management
  reports.
* **Staff personal report via narrow `SECURITY DEFINER` functions** in `salonos_private` (fixed `search_path`, the
  established pattern): they return **only aggregates for the caller's own staff row** (`is_own_staff`), for the caller's
  own branches, with no customer names or ids, no payroll data, and no other staff. This is needed because staff lack
  `invoice.read`/`appointment.read` and must not gain them.
* **Sensitive data rules:** salary/payroll lines never appear in staff performance or exports; payroll appears only as
  branch totals to holders of `payroll.read`. Customer names/phones are not part of any aggregate report; any future
  named list (for example top spenders) is a separate decision (D25) and needs customer-read rights. Complaint and
  review **text** never appears in reports (counts and ratings only). Staff-level ratings are suppressed below a minimum
  sample size to protect reviewers and staff.
* **Exports** use the same scope function and column definitions as the screen, are audited, rate-limited, and cannot
  carry more than the screen.
* **Auditing:** `report.viewed` (existing precedent for the collection summary) for financial and staff reports,
  `report.exported` for every export; metadata holds the report id, period, branches and row count only.
* **Authz registry:** every route is added to `route_registry.json` (none public, none member-only); goldens regenerate
  with additions only; a test asserts that report routes require a permission.
* **Tests of the boundary:** restricted-role SQL tests prove a Manager of branch A gets zero rows and zero totals for
  branch B through every report function; a staff member's personal report equals their own data only; accountant cannot
  reach staff-performance or operations routes.

---

## 11. Performance considerations

* Group-by in SQL; no N+1; names fetched in batches (existing pattern).
* Measure RLS overhead early (stage 10.1) with a synthetic dataset (for example 5 branches, 3 years, ~200k invoice lines,
  ~50k appointments, ~500k stock movements).
* Maximum date range per request; pagination for any row-level breakdown; top-N for rankings.
* Heavy single queries for the overview are run as a small fixed number of statements, not per branch per metric.
* Frontend: lazy-load report routes and the chart components; keep the last result while reloading (`useKept`).
* No claim about performance is made now; the acceptance report will quote measured timings only.

---

## 12. Testing strategy

1. **Golden numeric fixtures:** a hand-built dataset (several branches, tax rates and an unregistered branch, partial
   payments, refunds, cancelled invoices, discounts, membership invoices, retail lines, unassigned lines) with expected
   results computed **by hand in the test file**, not by calling the code under test.
2. **Reconciliation tests:** period collected = Σ daily collection summaries; Σ branches = organization total; payment
   methods sum to collected; outstanding equals `_day_totals` logic; finance dashboard figures reproduce where
   definitions agree and the documented differences are asserted.
3. **Time-zone boundary tests:** an invoice at 23:30 and 00:30 branch time around a month end; a branch with no time
   zone is excluded and flagged.
4. **Property tests** (partial payment sequences never exceed paid; refunds never increase collected).
5. **Authorization tests:** route registry; role matrix per endpoint; Manager A vs branch B (list, summary, export);
   forged `branch_id`; staff personal report isolation; accountant restrictions; customer 403 everywhere; other
   organization 403.
6. **RLS tests as the restricted role** against the report functions and the staff-own helpers.
7. **Privacy tests:** no salary, customer name, complaint text or review text in any response or export; small-n
   suppression.
8. **Export tests:** CSV parity with the JSON dataset, formula-injection guard, PDF text readable with `pypdf`, audit row
   written, permission = screen permission.
9. **Migration test** for 0013 (additive, round-trip, grants), model/migration parity, `verify_rls.sql` unchanged
   expectations.
10. **Insight tests:** each rule fires and does not fire at known inputs; thresholds absent = no insight.
11. **Frontend:** component tests (metric card, table, chart text alternatives, period picker), page tests with
    permission-driven sections, accessibility assertions (roles, names, no colour-only meaning).
12. **Live suite** (real stack): an owner and a manager (branch-limited) see the right numbers on seeded data, a staff
    member sees only personal data, exports download and match.
13. **Performance check** on the synthetic dataset, timings recorded in the acceptance report.
14. Existing 1130 backend / 255 frontend / 94 live tests keep passing; none is weakened.

---

## 13. Dependencies and implementation stages

No new runtime dependency is required (`reportlab`, `openpyxl`, `csv`, SQLAlchemy are present). Nothing is installed.

| Stage | Content | Depends on |
|---|---|---|
| **10.0** | Owner decisions (section 16) answered or defaulted in writing; design document `PHASE10_DESIGN.md` | your approval |
| **10.1 Foundation** | `periods`, `scope`, `catalogue`; migration 0013 (permissions, staff-own helpers, indexes proven by `EXPLAIN`); registry entries; synthetic data generator for tests; RLS-overhead measurement | 10.0 |
| **10.2 Financial** | revenue, refunds, collected, outstanding, payments mix, GST, service revenue, expenses, payroll cost, margin with completeness; reconciliation tests | 10.1 |
| **10.3 Appointments and customers** | rates, peaks, new/returning/retention, spend, membership | 10.1 |
| **10.4 Inventory** | value (partial), consumption, wastage, expiry loss, movers, reorder | 10.1 |
| **10.5 Staff and experience** | staff performance, personal report, ratings, complaints, resolution time, trends | 10.1–10.3 |
| **10.6 Screens** | pages, components, accessible SVG charts, navigation, i18n | 10.2–10.5 |
| **10.7 Export** | CSV and PDF, audit, injection guard | 10.2–10.6 |
| **10.8 Insights** | rules, configuration, screen | 10.2–10.5 |
| **10.9 Hardening** | full checks, live suite, performance timings, docs, `PHASE_10_FINAL_ACCEPTANCE_REPORT.md` (then, at the end, `PHASE_9_10_FINAL_ACCEPTANCE_REPORT.md`) | all |

Each stage ends with its tests green. One dedicated Phase 10 commit only after your approval.

---

## 14. Documentation to be produced during implementation

`PHASE10_DESIGN.md`, a metric catalogue document generated from `catalogue.py`, updates to `DATABASE_SCHEMA.md`
(0013), `SECURITY_ARCHITECTURE.md`, `DATABASE_MIGRATIONS.md`, `TESTING.md`, `IMPLEMENTATION_ROADMAP.md`,
`OPEN_QUESTIONS.md` / `OWNER_DECISIONS.md`.

---

## 15. Risks and limitations

| # | Risk or limitation | Mitigation |
|---|---|---|
| 1 | Cost data is incomplete (stock cost optional, no employer payroll costs, no overhead allocation): "profit" could be read as audited | Name it "Operating margin (management estimate)", completeness panel, never the word "profit" alone |
| 2 | Refund semantics (no credit notes; refund treated as revenue reversal) | Owner confirmation (D3); rule printed on every report |
| 3 | A later invoice cancellation changes past totals | Restated by default, with a separate "cancelled in period" line (D4) |
| 4 | RLS with per-row function calls may make wide scans slow | Measure early; indexes; maximum ranges; summary tables only if proven necessary |
| 5 | Branch time zone is optional; unset branches are excluded | Show the exclusion; owner sets time zones |
| 6 | Staff attribution is nullable and single-staff per line | "Unassigned" bucket; no apportioning; revenue is billed, not collected |
| 7 | Staff performance numbers can be misused for pay or discipline | No composite score or ranking by default, context labels, n shown, small-n suppression, no autonomous actions, access limited to Owner/branch manager |
| 8 | Staff and managers see different review counts (RLS: staff see PUBLISHED only) | Labelled on screen |
| 9 | Attendance rate needs schedules; absence without a record is invisible | Counts only when no schedule; completeness note |
| 10 | Retention is right-censored; "new customer" depends on identity quality | Mark recent periods incomplete; use first completed visit; document duplicate risk |
| 11 | Stock policy values (P7) and expiry alert days are NULL | Reports show what exists and name the gap; no defaults invented |
| 12 | Existing finance dashboard counts submitted expenses and all payroll run statuses | Documented; not silently changed; profitability uses stricter rules (D8, D9) |
| 13 | Member savings cannot be computed (regular price not stored) | Not offered; average bill comparison instead |
| 14 | Heavy exports could leak more than the screen | Shared columns, same permission + `report.export`, audit, rate limit |
| 15 | New permissions touch the delegate guard | Manager bundle includes `report.read_own`; the Phase 9 regression test pattern is reused |
| 16 | Hosted database performance and RLS cost are unknown (0012 and later never ran hosted) | Local measurement only now; hosted verification belongs to the later integration step |

---

## 16. Owner decisions required (nothing below has been decided or implemented)

Existing open item: **P10-01** — KPI definitions/targets the owner actually uses in monthly review, and any statutory
reports needed (`OPEN_QUESTIONS.md`). The decisions below are the ones this discovery found necessary; each gives a
recommended default that implementation would use **only if you approve it**.

| ID | Question | Choices | Recommended default | Consequence |
|---|---|---|---|---|
| **D1** | Which KPIs and targets do you review monthly, and are any statutory/GST return reports needed? (P10-01) | (a) full catalogue now, no targets; (b) your own KPI list first | (a) catalogue without targets; targets later via `report.configure` | No targets means no "on/off target" colouring; GST return preparation stays out of scope |
| **D2** | Headline revenue basis | (a) net billed **ex-GST**; (b) GST-inclusive; (c) collected | (a) headline, with (b) and (c) always shown | Ex-GST is the economically correct revenue; inclusive figures match what customers paid |
| **D3** | What is a refund? | (a) a **reversal of revenue** (invoice value after refund = total − refunded; GST apportioned pro rata); (b) a cost/goodwill expense | (a) | Matches the system (no credit notes, existing outstanding formula). Under (b) revenue stays gross and refunds are costs. The GST on refunds is an estimate until refunds carry a tax split |
| **D4** | Cancelled invoices in past periods | (a) restate (excluded everywhere) plus "cancelled in period"; (b) freeze (count in issue period, deduct in cancellation period) | (a) | (a) is simpler and always consistent with the invoice list; past months can change after a cancellation |
| **D5** | Receivables ageing buckets | (a) 0–7 / 8–30 / 31–60 / 61+ days; (b) your own | (a) | Display only |
| **D6** | Profit/margin: show it, and in what form | (a) "Operating margin (management estimate)" with completeness panel; (b) revenue and cost lists only, no margin | (a) | (b) avoids any misreading but loses the headline; never labelled audited either way |
| **D7** | Branch-level overhead allocation (rent, shared costs) | (a) none (only costs recorded against the branch); (b) allocate by revenue share; (c) by headcount | (a) | Branch margins are overstated for branches that carry no overhead; org margin is unaffected |
| **D8** | Expenses counted in profitability | (a) APPROVED + PAID, submitted shown separately; (b) include SUBMITTED (as the dashboard does today) | (a) | Differs from the current finance dashboard total until that screen is relabelled (it is not changed without your approval) |
| **D9** | Payroll cost basis; and stock costing method | Payroll: (a) accrual from FINALIZED+ runs, cash view separately; (b) cash only. Stock: (a) weighted average of costed receipts; (b) latest cost; (c) FIFO batch cost | Payroll (a); stock (a) | Draft runs never counted. Uncosted products are listed, not valued at zero; FIFO is more exact but needs per-batch cost completeness |
| **D10** | Are stock purchases also entered as expenses? | (a) yes → designate an expense category to exclude from operating expenses; (b) no | Ask; default (b) with a visible warning if an inventory-type category exists | A wrong answer double-counts stock cost in the margin |
| **D11** | Staff revenue attribution | (a) line-level `staff_id`, billed ex-GST, unassigned shown; (b) allocate by appointment staff | (a) | Not collected revenue; no shared-service split; assistant work is invisible |
| **D12** | Staff performance presentation and who sees what | (a) no ranking/composite score; own-history comparison; Owner and branch manager only see others; complaints-involved visible to managers only; (b) leaderboard | (a) | (a) reduces misuse risk and morale harm; (b) is more motivating but is a de facto employment metric |
| **D13** | May staff see their own attributed revenue? | (a) no (counts, attendance, leave, published reviews only); (b) yes | (a), with an Owner toggle later | If revenue feeds incentives you may want (b); it is sensitive |
| **D14** | Which reviews count toward average ratings | (a) internal analytics: all non-withdrawn, non-REJECTED reviews (moderation affects display, not analysis); staff see PUBLISHED only; (b) PUBLISHED only for everyone | (a), labelled | Prevents hiding bad ratings from management; staff and managers see different numbers (labelled) |
| **D15** | Retention window and "new customer" rule | Window: 60 / 90 / 180 days; new = first completed visit | 90 days, first completed visit | Changes every retention figure; the latest periods are flagged incomplete |
| **D16** | Past appointments still PENDING/CONFIRMED | (a) data-quality line, excluded from rates; (b) count as no-show; (c) count as cancelled | (a) | (b)/(c) would invent outcomes |
| **D17** | Cancellation attribution | (a) total plus "by customer/by salon" only where history proves it; (b) total only | (a) | Some cancellations stay "unknown" |
| **D18** | Week start and time-zone policy | Monday vs Sunday; branches without a zone: exclude or assume IST | Monday; exclude and flag | Assuming a zone would invent data |
| **D19** | Attendance rate | (a) only where a schedule exists, counts otherwise; (b) assume a fixed week | (a) | Some staff show counts only |
| **D20** | Reorder quantity | (a) below-minimum list only; (b) provide par level and lead time per product to compute quantities | (a) | Order sizes stay a human decision until par levels exist |
| **D21** | "Expiring soon" window | set `expiry_alert_days` (existing open P7 item) | leave unset | Expired losses only until set |
| **D22** | Export formats and PII | (a) CSV + PDF, aggregate only, no customer names/phones; (b) add XLSX; (c) named customer exports | (a) | XLSX can follow; named exports need a separate privacy decision (D25) |
| **D23** | Minimum sample size before showing a staff rating average | 3 / 5 / 10 reviews | 5 | Below the minimum only the count and distribution are shown |
| **D24** | Insights: enable, thresholds, delivery | on/off; suggested starting thresholds: 15% change **and** minimum n=30 per period; on-screen only | off until you set thresholds | No insight appears until configured; no notifications |
| **D25** | Named customer lists (top spenders, lapsed customers) | none in Phase 10 / later, with customer-read permission and audit | none | Keeps customer privacy simple; marketing use cases wait |
| **D26** | Report view auditing | (a) audit financial and staff report views and all exports; (b) exports only | (a) | More audit rows; consistent with D-15 |
| **D27** | Complaint/review analytics visibility to front desk | none / counts only | none | Front desk keeps only the existing complaint screens |

---

## 17. What discovery did **not** verify

* Behaviour on a hosted database (never run there). Real RLS cost at scale.
* Whether `stock_movements` has a `(org, branch, movement_type, occurred_at)` index beyond the reference index.
* The exact composition of `payroll_runs.gross_total` versus `unpaid_deduction_total` (cost formula to be confirmed in
  `payroll_calc` in stage 10.2).
* (Since verified in Stage 10.0: `expenses_csv` does **not** neutralize spreadsheet formulas; the fix is approved, stage 10.7.)
  Whether an expense category exists for stock purchases (the default categories include "Product Purchases" and "Salon Supplies"; Q5 closed). (Also since verified: a service invoice cannot be issued for a branch with no GST rate; see `PHASE10_DESIGN.md` §2.2.)
* Real data volumes. The Phase 10 design uses assumptions stated in section 11 only for the synthetic test.

---

## 18. Status

Discovery complete; **awaiting your answers to section 16 (at least D1–D4, D6, D8–D9, D11–D14) and approval of the
stages in section 13.** Phase 10 has not been started; no application code, migration, test or configuration was
changed by this discovery.

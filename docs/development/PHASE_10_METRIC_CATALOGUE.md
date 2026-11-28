# Phase 10 metric catalogue

Generated from `backend/app/services/reporting/catalogue.py` (the metric definitions in the code) and from the report registry. Every report attaches the definitions of the metrics it shows, and the CSV header and PDF footer use the same text, so what you read here is what the screens and exports say. Money is Decimal (INR), never floating point.

78 metrics in 7 families.


## Financial

### Gross billed  (`gross_billed`)

* **Formula:** sum of invoice subtotal (= sum of line gross amounts) of issued invoices
* **Source of truth:** invoices (subtotal)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** GST-inclusive, before discounts. issued invoices; an invoice cancelled later is excluded from every period (reported separately).

### Discounts  (`discounts`)

* **Formula:** sum of invoice discount_total of issued invoices
* **Source of truth:** invoices (discount_total, from line discounts)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** Reasons and approvers are kept on the invoice lines.

### Billed incl. GST  (`billed_incl_gst`)

* **Formula:** sum of invoice total of issued invoices (gross billed - discounts)
* **Source of truth:** invoices (total)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** What customers were charged. issued invoices; an invoice cancelled later is excluded from every period (reported separately).

### Net billed ex-GST (headline revenue)  (`billed_ex_gst`)

* **Formula:** sum of invoice taxable_total of issued invoices
* **Source of truth:** invoices (taxable_total)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** Uses the tax snapshot stored on each invoice (rate and branch registration at issue); today's settings are never re-applied. A reporting figure, not a GST return.

### GST billed  (`gst`)

* **Formula:** sum of invoice tax_total of issued invoices
* **Source of truth:** invoices (tax_total)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** Extracted from GST-inclusive prices at issue. Membership invoices carry no GST. Not a GST return.

### Refunds paid  (`refunds`)

* **Formula:** sum of payment ledger rows of kind refund
* **Source of truth:** payments (kind = refund)
* **Date attribution:** day the refund was recorded, business date of the branch's own time zone
* **Branch attribution:** the payment's branch
* **Known limitations:** Cash view. A refund reverses revenue (owner decision); the invoice itself is not changed.

### Refund reversal ex-GST (estimate)  (`refunds_ex_gst_estimate`)

* **Formula:** for each refund row: round(refund x invoice taxable_total / invoice total, 2); summed
* **Source of truth:** payments joined to invoices
* **Date attribution:** day the refund was recorded, business date of the branch's own time zone
* **Branch attribution:** the payment's branch
* **Known limitations:** ESTIMATE: refunds carry no tax split, so GST is apportioned pro rata per refund row (up to 0.01 rounding per row). Refunds of invoices that were later cancelled are excluded (the invoice is already removed from billed).

### Net revenue ex-GST  (`net_revenue_ex_gst`)

* **Formula:** net billed ex-GST - refund reversal ex-GST (estimate)
* **Source of truth:** invoices, payments
* **Date attribution:** invoices by issue date, refunds by refund date, business date of the branch's own time zone
* **Branch attribution:** per branch
* **Known limitations:** Depends on the refund GST estimate.

### Collected revenue  (`collected`)

* **Formula:** payments received - refunds paid
* **Source of truth:** payments (ledger)
* **Date attribution:** day the payment was recorded, business date of the branch's own time zone
* **Branch attribution:** the payment's branch
* **Known limitations:** Never derived from appointment values or invoice totals. Partial payments are separate rows, each counted once. Includes payments for invoices issued in other periods.

### Payments received  (`payments_received`)

* **Formula:** sum of payment ledger rows of kind payment
* **Source of truth:** payments (kind = payment)
* **Date attribution:** day the payment was recorded, business date of the branch's own time zone
* **Branch attribution:** the payment's branch
* **Known limitations:** By method: cash, UPI, card.

### Outstanding receivables  (`outstanding`)

* **Formula:** per issued invoice: total - payments recorded up to the end of the period; summed where positive
* **Source of truth:** invoices, payments
* **Date attribution:** a point in time: the last day of the period
* **Branch attribution:** the invoice's branch
* **Known limitations:** Identical to the billing module's balance (refunds reverse revenue, so value after refund minus net collected equals total minus payments).

### Receivables ageing  (`ageing`)

* **Formula:** outstanding grouped by days since issue: 0-7, 8-30, 31-60, 61+
* **Source of truth:** invoices, payments
* **Date attribution:** days between the issue date and the last day of the period
* **Branch attribution:** the invoice's branch
* **Known limitations:** Display buckets fixed by the owner.

### Revenue by service  (`revenue_by_service`)

* **Formula:** sum of invoice line taxable_amount (and net_amount) of service lines, by service
* **Source of truth:** invoice_lines joined to invoices
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Names come from the service catalogue; lines keep their own description snapshot. Discounts shown separately.

### Retail product revenue  (`product_revenue`)

* **Formula:** sum of invoice line taxable_amount of product lines
* **Source of truth:** invoice_lines
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Cost of goods is only included in the margin where stock cost data exists.

### Membership fees  (`membership_fees`)

* **Formula:** sum of invoice total of membership invoices
* **Source of truth:** invoices (kind = membership)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the issuing branch
* **Known limitations:** Lifetime cards: recognised when issued; no renewals or deferral.

### Cancelled invoices  (`cancelled_invoices`)

* **Formula:** count and total of invoices cancelled in the period
* **Source of truth:** invoices (status = cancelled)
* **Date attribution:** cancellation date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** Reported by cancellation date; excluded from billed in every period.

### Operating expenses  (`expenses_operating`)

* **Formula:** sum of expenses with status APPROVED or PAID
* **Source of truth:** expenses
* **Date attribution:** expense date
* **Branch attribution:** the expense's branch
* **Known limitations:** SUBMITTED expenses are shown separately as awaiting approval. GST on expenses is not modelled.

### Expenses awaiting approval  (`expenses_pending`)

* **Formula:** sum of expenses with status SUBMITTED
* **Source of truth:** expenses
* **Date attribution:** expense date
* **Branch attribution:** the expense's branch
* **Known limitations:** Not part of operating costs.

### Payroll cost (accrual)  (`payroll_cost`)

* **Formula:** sum over included lines of finalized, partially paid or paid runs of gross_earnings - unpaid_deduction + adjustments
* **Source of truth:** payroll_lines, payroll_adjustments, payroll_runs
* **Date attribution:** month of the payroll run (adjustments belong to the run they correct)
* **Branch attribution:** the run's branch
* **Known limitations:** Advance recovery is not a cost. Employer-side contributions, bonuses and incentives are not in the data. Draft, reviewed, approved and rejected runs are not counted.

### Payroll paid (cash)  (`payroll_paid`)

* **Formula:** sum of dated payroll payments
* **Source of truth:** payroll_payments
* **Date attribution:** payment date
* **Branch attribution:** the payment's branch
* **Known limitations:** Legacy settled amounts are shown separately and undated.

### Payroll outstanding  (`payroll_outstanding`)

* **Formula:** payable - paid of the finalized runs of the period (payable includes adjustments)
* **Source of truth:** payroll_lines, payroll_adjustments, payroll_payments
* **Date attribution:** month of the payroll run
* **Branch attribution:** the run's branch
* **Known limitations:** Runs settled before payment records existed are Legacy settled.

### Legacy settled  (`payroll_legacy_settled`)

* **Formula:** net payable of runs flagged as paid before payment records existed
* **Source of truth:** payroll_runs, payroll_lines
* **Date attribution:** month of the payroll run
* **Branch attribution:** the run's branch
* **Known limitations:** No payment date is known or invented; not a dated cash transaction.

### Direct stock cost  (`stock_cost`)

* **Formula:** consumption and sale stock movements x weighted average cost of costed goods receipts
* **Source of truth:** stock_movements, goods_receipt_lines
* **Date attribution:** movement date (a reversal counts on its original's date), business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** Only costed products; uncosted usage is counted and flagged, never valued at zero silently.

### Operating margin (management estimate)  (`operating_margin`)

* **Formula:** net revenue ex-GST - direct stock cost - payroll cost - operating expenses
* **Source of truth:** see the metrics above
* **Date attribution:** mixed (each part keeps its own rule)
* **Branch attribution:** per branch; no head-office overhead is allocated
* **Known limitations:** NOT audited profit. Excludes uncosted stock, employer-side payroll costs, shared overhead, GST payable and input credit, gateway fees, unapproved expenses and unfinalized payroll.


## Appointments

### Appointments  (`appointments_total`)

* **Formula:** count of appointments of any status
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Includes future and unresolved appointments.

### Completed  (`appointments_completed`)

* **Formula:** count with status COMPLETED
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** -

### Cancelled  (`appointments_cancelled`)

* **Formula:** count with status CANCELLED
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** -

### No-shows  (`appointments_no_show`)

* **Formula:** count with status NO_SHOW
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** -

### Rescheduled  (`appointments_rescheduled`)

* **Formula:** distinct appointments with a rescheduled history event in the period
* **Source of truth:** appointment_status_history
* **Date attribution:** event date, business date of the branch's own time zone
* **Branch attribution:** the history row's branch
* **Known limitations:** One appointment may be rescheduled several times (events shown separately).

### Unresolved past appointments  (`appointments_open_past`)

* **Formula:** PENDING, CONFIRMED or IN_PROGRESS appointments whose start is before today
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Data-quality exceptions: excluded from the completion, cancellation and no-show rates.

### Completion rate  (`completion_rate`)

* **Formula:** completed / (completed + cancelled + no-show)
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Unresolved appointments are excluded from the denominator.

### Cancellation rate  (`cancellation_rate`)

* **Formula:** cancelled / (completed + cancelled + no-show)
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Same denominator as the completion rate.

### No-show rate  (`no_show_rate`)

* **Formula:** no-show / (completed + cancelled + no-show)
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Same denominator as the completion rate.

### Appointment sources  (`appointment_sources`)

* **Formula:** count by source (internal, customer, walk-in)
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** -

### Peak booking periods  (`peak_times`)

* **Formula:** count of appointments by weekday (Monday first) and hour of the start time
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Counts, not utilisation.

### Who cancelled  (`cancel_attribution`)

* **Formula:** cancellations grouped by the actor recorded in the status history
* **Source of truth:** appointment_status_history
* **Date attribution:** cancellation event
* **Branch attribution:** the appointment's branch
* **Known limitations:** Shown only where the history proves the actor; otherwise unknown.

### Completed, not invoiced  (`completed_not_invoiced`)

* **Formula:** completed appointments with no issued invoice
* **Source of truth:** appointments, invoices
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** A leakage signal, not revenue.


## Customers

### New customers  (`new_customers`)

* **Formula:** customers whose first completed visit falls in the period
* **Source of truth:** appointments (COMPLETED)
* **Date attribution:** visit start, business date of the branch's own time zone
* **Branch attribution:** visits in the permitted branches
* **Known limitations:** Based on the first completed visit seen in the data; duplicate customer records inflate the count.

### Returning customers  (`returning_customers`)

* **Formula:** customers with a completed visit in the period and an earlier completed visit
* **Source of truth:** appointments (COMPLETED)
* **Date attribution:** visit start, business date of the branch's own time zone
* **Branch attribution:** visits in the permitted branches
* **Known limitations:** -

### Retention (90 days)  (`retention_rate`)

* **Formula:** of customers whose first completed visit is in the period, the share with another completed visit within 90 days
* **Source of truth:** appointments (COMPLETED)
* **Date attribution:** visit start, business date of the branch's own time zone
* **Branch attribution:** visits in the permitted branches
* **Known limitations:** Periods less than 90 days old are incomplete (right-censored) and marked so.

### Visit frequency  (`visit_frequency`)

* **Formula:** completed visits per customer in the period; distribution 1, 2, 3+
* **Source of truth:** appointments (COMPLETED)
* **Date attribution:** visit start, business date of the branch's own time zone
* **Branch attribution:** visits in the permitted branches
* **Known limitations:** -

### Average spend per customer  (`avg_spend_per_customer`)

* **Formula:** net billed ex-GST of service and product lines / customers invoiced
* **Source of truth:** invoices, invoice_lines
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** Membership fees excluded.

### Average bill  (`avg_bill`)

* **Formula:** net billed ex-GST of service and product lines / invoices
* **Source of truth:** invoices, invoice_lines
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** -

### Membership cards  (`membership_cards`)

* **Formula:** cards issued and revoked in the period
* **Source of truth:** membership_cards
* **Date attribution:** issue / revoke date, business date of the branch's own time zone
* **Branch attribution:** the issuing branch
* **Known limitations:** Lifetime cards: no renewal or churn exists. Member savings cannot be computed (the regular price is not stored on a member-priced line).

### Members vs non-members  (`member_vs_non_member`)

* **Formula:** average bill and invoices for invoices with and without member pricing
* **Source of truth:** invoices (member_pricing_applied)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the invoice's branch
* **Known limitations:** -


## Inventory

### Stock value (partial)  (`stock_value`)

* **Formula:** stock on hand x weighted average cost per base unit of costed goods receipts
* **Source of truth:** stock_levels, goods_receipt_lines
* **Date attribution:** now
* **Branch attribution:** the stock level's branch
* **Known limitations:** Uncosted products are listed and never valued at zero silently. Cost is taken as the price per entered unit.

### Stock consumption  (`stock_consumption`)

* **Formula:** units consumed or issued (net of reversals)
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** Only confirmed consumptions exist.

### Wastage  (`wastage`)

* **Formula:** units written off as wastage (net of reversals)
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** -

### Damage  (`damage`)

* **Formula:** units written off as damaged (net of reversals)
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** -

### Expiry write-offs  (`expiry_writeoff`)

* **Formula:** units written off as expired (net of reversals)
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** No 'expiring soon' window is applied (not configured).

### Stock movement by type  (`movement_by_type`)

* **Formula:** net units by movement type per month
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** Transfers are shown separately.

### Product movers  (`product_movers`)

* **Formula:** units consumed or sold per product
* **Source of truth:** stock_movements
* **Date attribution:** movement date, business date of the branch's own time zone
* **Branch attribution:** the movement's branch
* **Known limitations:** -

### Below-minimum stock  (`below_minimum`)

* **Formula:** products whose quantity is at or below the branch minimum
* **Source of truth:** stock_levels, branch_stock_settings
* **Date attribution:** now
* **Branch attribution:** the stock level's branch
* **Known limitations:** No order quantities are calculated (no par levels or lead times exist).

### Expired, not written off  (`expired_not_written_off`)

* **Formula:** batches past their expiry date with stock still on hand
* **Source of truth:** stock_batches, stock_movements
* **Date attribution:** now
* **Branch attribution:** the batch's branch
* **Known limitations:** -


## Staff performance

### Appointments handled  (`staff_appointments`)

* **Formula:** completed appointments assigned to the staff member
* **Source of truth:** appointments
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** the appointment's branch
* **Known limitations:** Assistants are not recorded.

### Services completed  (`staff_services`)

* **Formula:** service invoice lines attributed to the staff member
* **Source of truth:** invoice_lines (staff_id)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Lines without a staff member are counted as unassigned.

### Attributed revenue (billed, ex-GST)  (`staff_revenue`)

* **Formula:** sum of taxable_amount of the staff member's service and product lines
* **Source of truth:** invoice_lines (staff_id)
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Billed, not collected. Never distributed across staff. Management only.

### Unassigned revenue  (`staff_unassigned_revenue`)

* **Formula:** sum of taxable_amount of lines with no staff member
* **Source of truth:** invoice_lines
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Kept separate; never allocated.

### Average service value  (`staff_avg_service_value`)

* **Formula:** attributed service revenue / services completed
* **Source of truth:** invoice_lines
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** the line's branch
* **Known limitations:** Depends on the service mix.

### Attendance  (`staff_attendance`)

* **Formula:** attendance records by status and punched hours
* **Source of truth:** attendance_records
* **Date attribution:** attendance date
* **Branch attribution:** the record's branch
* **Known limitations:** Location is not collected.

### Attendance rate  (`attendance_rate`)

* **Formula:** days present, late or half day / scheduled working days
* **Source of truth:** attendance_records, staff_schedules
* **Date attribution:** attendance date
* **Branch attribution:** the record's branch
* **Known limitations:** Calculated only where a schedule exists; otherwise counts are shown.

### Leave  (`staff_leave`)

* **Formula:** approved leave days in the period, paid and unpaid
* **Source of truth:** leave_requests, leave_types
* **Date attribution:** overlap of the leave dates with the period
* **Branch attribution:** the staff member's branches
* **Known limitations:** -

### Customer rating  (`staff_rating`)

* **Formula:** mean rating of non-withdrawn, non-rejected reviews about the staff member
* **Source of truth:** reviews
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** the review's branch
* **Known limitations:** Shown only from 5 reviews; the count and distribution are always shown. Management population: all non-withdrawn, non-rejected reviews (the staff member's own page shows published reviews only).

### Review distribution  (`staff_review_distribution`)

* **Formula:** count of reviews by rating 1 to 5
* **Source of truth:** reviews
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** the review's branch
* **Known limitations:** No review text is shown in a report.

### Complaints involving staff  (`staff_complaints`)

* **Formula:** complaints assigned to the staff member or about their appointment
* **Source of truth:** complaints
* **Date attribution:** submission date, business date of the branch's own time zone
* **Branch attribution:** the complaint's branch
* **Known limitations:** A complaint is an allegation, not a finding. Management only.

### Productivity trend  (`staff_trend`)

* **Formula:** services and attended days per month, services per attended day
* **Source of truth:** invoice_lines, attendance_records
* **Date attribution:** month, branch local
* **Branch attribution:** the line's branch
* **Known limitations:** Context for a manager; not an employment decision tool; no ranking or score.


## Customer experience

### Average rating  (`avg_rating`)

* **Formula:** mean rating of non-withdrawn, non-rejected reviews
* **Source of truth:** reviews
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** the review's branch
* **Known limitations:** Self-selected sample; the count is always shown.

### Review distribution  (`review_distribution`)

* **Formula:** count of reviews by rating 1 to 5
* **Source of truth:** reviews
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** the review's branch
* **Known limitations:** -

### Review rate  (`review_response_rate`)

* **Formula:** reviews / completed appointments
* **Source of truth:** reviews, appointments
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** the review's branch
* **Known limitations:** -

### Complaints submitted  (`complaint_volume`)

* **Formula:** count of complaints by branch, category, priority and channel
* **Source of truth:** complaints
* **Date attribution:** submission date, business date of the branch's own time zone
* **Branch attribution:** the complaint's branch
* **Known limitations:** Counts only; complaint text never appears in a report.

### Complaint resolution time  (`complaint_resolution`)

* **Formula:** median and 90th percentile of resolved_at - submitted_at; age of unresolved complaints
* **Source of truth:** complaints
* **Date attribution:** submission date, business date of the branch's own time zone
* **Branch attribution:** the complaint's branch
* **Known limitations:** No service-level target exists, so no breach figure is shown.

### Reopened complaints  (`complaint_reopen_rate`)

* **Formula:** complaints reopened at least once / complaints submitted
* **Source of truth:** complaints (reopen_count)
* **Date attribution:** submission date, business date of the branch's own time zone
* **Branch attribution:** the complaint's branch
* **Known limitations:** -

### Satisfaction trend  (`satisfaction_trend`)

* **Formula:** monthly mean rating and complaints per 100 completed appointments, per branch
* **Source of truth:** reviews, complaints, appointments
* **Date attribution:** month, business date of the branch's own time zone
* **Branch attribution:** per branch
* **Known limitations:** Small branches give noisy months; counts are shown.


## My performance (staff)

### My services  (`my_services`)

* **Formula:** service lines attributed to you (counts only, no amounts)
* **Source of truth:** own_service_counts()
* **Date attribution:** invoice issue date, business date of the branch's own time zone
* **Branch attribution:** your branches
* **Known limitations:** No revenue is shown to staff.

### My appointments  (`my_appointments`)

* **Formula:** your appointments by status
* **Source of truth:** appointments (your own)
* **Date attribution:** appointment start, business date of the branch's own time zone
* **Branch attribution:** your branches
* **Known limitations:** -

### My attendance  (`my_attendance`)

* **Formula:** your attendance records by status
* **Source of truth:** attendance_records (your own)
* **Date attribution:** attendance date
* **Branch attribution:** your branches
* **Known limitations:** -

### My leave  (`my_leave`)

* **Formula:** your approved leave days
* **Source of truth:** leave_requests (your own)
* **Date attribution:** overlap with the period
* **Branch attribution:** your branches
* **Known limitations:** -

### My reviews  (`my_reviews`)

* **Formula:** your published, non-withdrawn reviews (no customer names or text)
* **Source of truth:** reviews (published, about you)
* **Date attribution:** review date, business date of the branch's own time zone
* **Branch attribution:** your branches
* **Known limitations:** Population differs from the management view, which includes unpublished reviews.


## Reports and who may open them

| Report (URL key) | Needs (all of) | View audited |
|---|---|---|
| `financial-summary` | `report.financial` | yes |
| `financial-revenue-by-service` | `report.financial` | yes |
| `financial-payments` | `report.financial` | yes |
| `financial-receivables` | `report.financial` | yes |
| `financial-tax` | `report.financial` | yes |
| `financial-cancellations` | `report.financial` | yes |
| `financial-profitability` | `report.financial` | yes |
| `appointments-summary` | `report.operations` | no |
| `appointments-peak-times` | `report.operations` | no |
| `appointments-exceptions` | `report.operations` | no |
| `customers-summary` | `report.operations` | no |
| `customers-retention` | `report.operations` | no |
| `customers-membership` | `report.operations` | no |
| `inventory-summary` | `inventory.report` | no |
| `inventory-consumption` | `inventory.report` | no |
| `inventory-wastage` | `inventory.report` | no |
| `inventory-reorder` | `inventory.report` | no |
| `staff-performance` | `report.staff` | yes |
| `staff-trends` | `report.staff` | yes |
| `experience-summary` | `review.read`, `complaint.read` | no |
| `experience-complaints` | `review.read`, `complaint.read` | no |
| `experience-trends` | `review.read`, `complaint.read` | no |

Exports (`/reports/{report}/export.csv|pdf`) need the report's own permissions **and** `report.export`; every export is audited. Personal report: `report.read_own` (own data only). Insights: `report.insights` (view) and `report.configure` (Owner, thresholds).

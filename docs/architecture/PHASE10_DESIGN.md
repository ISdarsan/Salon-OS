# Phase 10 design — reports, business intelligence and staff performance (Stage 10.0)

Status: **implemented locally in Stages 10.1–10.9 (see `docs/development/PHASE_10_FINAL_ACCEPTANCE_REPORT.md`); open questions Q1–Q7 are CLOSED (owner-approved 2026-11-20, section 10).** Original status: Stage 10.0 only. No application code, migration or test exists yet. Basis:
`docs/development/PHASE_10_DISCOVERY.md` plus the owner's decisions D1–D27 and 12 safeguards (2026-11-20). Baseline: HEAD
`9af66e7` (Phase 9). Nothing was run against a hosted system.

## 1. Owner decisions as adopted

| ID | Adopted rule |
|---|---|
| D1 | Full KPI catalogue, no targets. No GST return preparation. |
| D2 | Headline revenue = **net billed ex-GST**. GST-inclusive billed and **collected** are always shown beside it. |
| D3 | A refund is a **reversal of revenue**. GST on a refund is apportioned pro rata and labelled **estimate**. Invoice value, payments, refunds and outstanding stay separate figures. |
| D4 | Cancelled invoices are excluded from billed reports for every period; a separate **cancellation report** is keyed on `cancelled_at`. |
| D5 | Ageing buckets **0–7, 8–30, 31–60, 61+** days (the overlapping "60+" in the discovery report is corrected there). |
| D6 | "Operating margin (management estimate)" with a **mandatory completeness panel**. Never "profit" or "net profit"; never "audited". |
| D7 | No overhead allocation between branches. |
| D8 | Operating costs include APPROVED and PAID expenses; SUBMITTED shown separately as pending. |
| D9 | Payroll accrual from FINALIZED, PARTIALLY_PAID, PAID runs only; actual payments shown separately as cash. Stock valued at the **weighted average cost of costed goods receipts**; uncosted products are listed, never valued at zero. |
| D10 | No separate stock-purchase expense assumed. A visible warning appears when stock-like expense categories carry amounts (see Q5). No silent double counting. |
| D11 | Staff revenue = `invoice_lines.staff_id`, billed ex-GST; unattributed lines in "Unassigned"; never distributed. |
| D12 | No leaderboard, ranking or composite score. Owner and branch Managers see staff performance within their scope. Complaints involving staff are management-only. |
| D13 | Staff cannot see their own attributed revenue. |
| D14 | Management analytics: all non-withdrawn, non-REJECTED reviews. Staff: only their own PUBLISHED reviews. The basis is labelled on every screen. |
| D15 | Retention window 90 days; new customer = first completed visit; recent periods are marked **incomplete** (right-censored). |
| D16 | Past PENDING/CONFIRMED appointments are data-quality exceptions, excluded from completed/cancelled/no-show rates. |
| D17 | Cancellation attribution only where the status history proves who cancelled; otherwise "unknown". |
| D18 | Monday week start. Branches without a time zone are **excluded and flagged**; never UTC or IST. |
| D19 | Attendance rate only where a schedule exists; otherwise counts only. |
| D20 | Reorder = below-minimum list only; no order quantities. |
| D21 | `expiry_alert_days` stays unset; no "expiring soon" window. |
| D22 | CSV and PDF only; aggregate data, no customer names or phones. |
| D23 | Staff rating average suppressed below **5** reviews (count and distribution still shown). |
| D24 | Insights disabled until the Owner sets thresholds; no notifications, no automated actions. |
| D25 | No named customer lists. |
| D26 | Audit financial and staff report views and every export. |
| D27 | Front desk and receptionist get no Phase 10 access. |

## 2. Verification before freezing the financial design (safeguard 1–3, 12)

### 2.1 Payroll cost — the discovery formula was **incomplete**

Read from the code (not assumed):

* `payroll_calc.calculate` (`payroll_calc.py:222–238`): `deduction = min(full + half, gross)`;
  `net_payable = gross − deduction − advance_recovery`.
* `payroll_service` run totals (`:746–749`): `gross_total`, `unpaid_deduction_total`, `advance_recovery_total`, `net_total`
  are sums over the run's **included** lines, set when the run is generated or recalculated.
* After finalization a signed **`payroll_adjustments`** row can be added to a line (`add_adjustment`, `:1110`; allowed only
  in FINALIZED / PARTIALLY_PAID / PAID). Payable is then `net_payable + Σ adjustments` (`_line_balance`, `:375–387`).
  **Run totals are not updated by adjustments.**
* `other_earnings` and `other_deductions` exist on `payroll_lines` but are always written as 0 (`:676–677`) and are not
  part of `net_payable`.
* An advance recovery is repayment of money already paid out, not a cost; advances are not expenses.

**Therefore** `run.net_total + run.advance_recovery_total` (the discovery formula) equals Σ(gross − deduction) of the
included lines **without adjustments**, and is wrong whenever an adjustment exists. The frozen formula is line-level:

```
payroll_cost(line) = gross_earnings − unpaid_deduction + Σ payroll_adjustments.amount(line)
payroll_cost(branch, month) = Σ over included lines of runs with status FINALIZED | PARTIALLY_PAID | PAID,
                              run.period_start in the month
```

Adjustments belong to the period of the payroll run they correct (Q1, closed). Draft, reviewed, approved and rejected runs are never
counted (shown as "pending, not included"). Net amount owed to staff (`net_payable + adjustments`) is a **payable**, a
different figure, used for outstanding and cash reconciliation.

**Proof obligations (tests, written before the code):** a hand-built run with a half day, an unpaid leave, an advance
recovery and a positive and a negative adjustment; assert (a) `net_payable + advance_recovery == gross − deduction` for
every line (this fails loudly if `other_*` ever become non-zero), (b) the cost formula equals the hand figure, (c) the
run-level `net_total + advance_recovery_total` differs from the cost exactly by Σ adjustments, (d) a DRAFT run adds 0.

**Cash view (separate):** Σ `payroll_payments.amount` by `payment_date`; outstanding via the existing `money_state`
(payable − paid). Legacy runs flagged `paid_before_payment_records` have no payment rows (a baseline settles them); they
are labelled exactly **"Legacy settled"**; no payment date is invented and they are not presented as dated cash transactions (Q6, closed).

### 2.2 Refund semantics — verified, with an algebraic identity

Facts from the code and migration 0005:

* The database refuses `payment > amount due` and `refund > amount received` (`payments` trigger, errors "payment
  exceeds the amount due" / "refund exceeds the amount received"), so `paid ≤ total` and `refunded ≤ paid` always hold.
* A refund is a ledger row (`kind='refund'`); the invoice is **not** changed (no credit note) and can be cancelled only when
  net received is zero.
* `balance_due = total − Σ payments(kind='payment')` (billing_service `:846`, `_day_totals`): refunds are not subtracted.
* A service invoice cannot be issued for a branch with no GST rate (`billing_service.py:476`), so every service invoice
  carries its own tax snapshot; membership invoices are `not_applied` (tax 0).

Under D3 define per invoice: `value_after_refunds = total − refunded`; `collected_net = paid − refunded`;
`outstanding = value_after_refunds − collected_net = total − paid`. This **equals the existing outstanding exactly**, so
D3 requires no change to billing and the new report must reproduce `collection_summary`.

Period reports (flows):

```
billed_incl_gst   = Σ invoices.total        (issued; issued_at in period, branch local date)
billed_ex_gst     = Σ invoices.taxable_total
gst_billed        = Σ invoices.tax_total
refunds_incl_gst  = Σ payments.amount, kind='refund', recorded_at in period
refunds_ex_gst(est) = Σ_per_refund_row  round_half_up( amount × taxable_total ÷ total )   -- estimate, label shown
net_revenue_ex_gst = billed_ex_gst − refunds_ex_gst(est)
collected         = Σ payments(kind='payment') − refunds_incl_gst   (recorded_at)
```

Per-row rounding means the estimate can differ by up to ±0.01 per refund from an invoice-level split; the estimate flag
and a rounding note stay on screen. Reconciliation tests (hand-calculated fixtures): for every day and for the period,
`received`, `refunded`, `net` by method equal `collection_summary`; Σ days = period; Σ branches = organization;
`outstanding` equals `_day_totals`; partial payment sequences are summed once; a full refund, a partial refund, a refund
on a partly paid invoice and a cancelled invoice (zero net) are fixtures.

### 2.3 CSV formula injection — **vulnerable today**

`expense_service.expenses_csv` writes user-entered text (`title`, `payee`, `reference_number`, category name) through
`csv.writer` with **no neutralization**; a title such as `=HYPERLINK(...)` would execute in a spreadsheet. (This is an
existing-code finding.) All new exports go through one helper, `csv_safe(value)`: any text cell whose first character,
after leading whitespace, is `=`, `+`, `-`, `@`, tab or carriage return is prefixed with a single quote; numbers and dates
are written from typed values (never text), so a legitimate negative amount is not corrupted. Tests cover each prefix,
leading whitespace and Unicode look-alikes of `@`.

**Approved fix of the existing `expenses_csv` (Q2, closed).** The vulnerability in the existing export is fixed in
Phase 10 as a **narrowly scoped security fix, not a redesign of the expense module**: only the text cells are passed
through the shared `csv_safe` helper. The export's permissions, filters, columns, column order and output structure are
unchanged; amounts and dates remain typed values, so a legitimate negative amount stays numeric. It is scheduled in
**Stage 10.7 (exports)**, with its regression tests part of that stage's gate (section 8).

### 2.4 Existing finance dashboard vs the new figures (safeguard 12)

The existing dashboard is **not changed**. Documented differences (to be shown in `DATABASE`/design docs and in the UI
as a note on the new screens):

| Figure | Existing dashboard | Phase 10 report |
|---|---|---|
| Expenses total | SUBMITTED + APPROVED + PAID | APPROVED + PAID; SUBMITTED separate (D8) |
| Payroll | Σ `payroll_runs.net_total` of **every** run of the month, any status, no adjustments | line-level cost of FINALIZED+ runs incl. adjustments (§2.1) |
| Payroll "net" semantics | net after advance recovery | cost before recovery (a recovery is not a cost); payable shown separately |
| Computation | loads rows into Python | SQL aggregation |

## 3. Metrics

Formulas, sources, date and branch rules and limitations are as in discovery §3, with these amendments from the
decisions and verification: ageing 0–7/8–30/31–60/61+; refunds and revenue per §2.2; payroll per §2.1; expense status
per D8; inventory costing per D9; D14 rating basis; D15–D19 as adopted; staff revenue never shown to staff (D13);
"completed, not invoiced" appointments reported as a leakage count. All metrics live in one catalogue module
(`catalogue.py`) that feeds the on-screen definitions, CSV header block, PDF footer and a generated metric document, so
text and SQL cannot drift.

Conventions: `Decimal`/`numeric` only (safeguard 8; a lint-style test rejects `float(` in the reporting package);
period = inclusive business dates in the **branch** time zone; unset time zone ⇒ branch excluded with a visible flag;
organization totals add per-branch local-date buckets; every money total carries its basis label and completeness line.

## 4. Permissions and migration 0013 (additive; not created yet)

> **Update (role consolidation, migration 0014):** report permissions are unchanged by 0013, but who holds them changes in two steps. Managers keep `report.financial`, `report.export`, `cash.reconcile` and `inventory.report` through the Manager bundle until an operator runs `manager-reports-apply` after every Manager has been granted `addon_financial_reports` at the branch; afterwards a Manager sees financial reports and exports only at branches where the add-on is held, and the margin report needs `report.financial` (add-on) plus the unchanged `expense.read` and `payroll.read`. Staff and the billing-desk add-on never carry a financial report permission. The Accountant keeps its legacy bundle (including `report.export`).


New permissions (migration inserts only): `report.operations`, `report.staff`, `report.read_own`, `report.export`,
`report.insights`, `report.configure`. Existing ones are reused: `report.financial`, `inventory.report`, `expense.read`,
`payroll.read`, `review.read`, `complaint.read`.

| Permission | Owner | Manager | Accountant | Staff | Front desk / Receptionist | Customer |
|---|---|---|---|---|---|---|
| `report.operations`, `report.staff`, `report.insights` | ✔ | ✔ | – | – | – | – |
| `report.read_own` | ✔ | ✔ (where required by the delegate guard) | – | ✔ | – | – |
| `report.export` | ✔ | ✔ | ✔ (financial and inventory reports only) | – | – | – |
| `report.configure` | ✔ | – | – | – | – | – |

`report.read_own` is restricted to the authenticated user's **own** data for every holder, including Owner and Manager (Q7, closed).

**Staff do not receive `invoice.read`, `appointment.read`, `attendance.read` or any money permission (safeguard 4).**

0013 also contains: (a) one narrow `SECURITY DEFINER` function (below); (b) a table `report_insight_settings`
(`organization_id`, `rule_key`, `enabled`, `change_percent`, `min_sample`, `updated_by`, timestamps; composite tenant key,
RLS enabled and forced, select for `report.insights`, write for `report.configure` only; a CHECK that an enabled rule has
both thresholds, so unset means disabled, D24); (c) indexes **only** where `EXPLAIN` on the synthetic dataset in 10.1
shows a need. Downgrade drops these cleanly; no data loss risk beyond the settings table (refuses if rows exist, as in
0012). Round trip upgrade → downgrade → re-upgrade is tested; 0001–0012 are untouched (`git diff HEAD --
backend/alembic/versions` must list only 0013).

### Staff-own function (safeguards 4–6)

`salonos_private.own_service_counts(p_org uuid, p_from date, p_to date)` — `SECURITY DEFINER`, `SET search_path = ''`,
owner = the migration role, `REVOKE ALL FROM PUBLIC`, `GRANT EXECUTE` to `salonos_app` only. It resolves the caller from
the transaction-local `app.auth_user_id` through the existing own-staff helpers, takes **no staff id parameter**, and
returns only `(branch_id, service_id, month, line_count)` for invoice lines whose `staff_id` is that caller's staff row,
restricted to branches where the caller holds `report.read_own`. It returns **no amounts, no invoice or customer
identifiers, no payroll data**. Anything else the personal screen needs already passes under existing RLS with no
elevation: own appointments (`is_own_staff` policy), own attendance and leave, own PUBLISHED reviews (Phase 9 D7).
Restricted-role tests prove another staff member's, another branch's and another organization's rows are unreachable and
that the function exposes no column beyond those four.

## 5. Security design (safeguards 4–7, 9)

* **Scope:** `scope.py` computes the branch set for the report's permission(s) (`ctx.has_permission(perm, org, branch)`),
  intersects the requested branch IDs with it (a client ID can only narrow; an explicitly requested forbidden branch is
  403), and every query still runs as `salonos_app` under forced RLS. Management reports use **no** `SECURITY DEFINER`.
* **Composite financial report:** the margin needs `report.financial` for revenue, `expense.read` for expenses and
  `payroll.read` for payroll cost at the branch; a missing part is omitted and the margin is not shown (never a partial
  margin presented as whole).
* **No individual salary** in any staff performance report or export; payroll appears only as branch totals to holders of
  `payroll.read`.
* **Exports:** one dataset function per report feeds the screen, CSV and PDF with the same column list; export routes
  require the report permission **and** `report.export`, use the same scope and RLS session, and are rate-limited with
  the existing throttle. Row-count and filter parity tests compare each export to the JSON dataset.
* **Audit:** `report.viewed` for financial and staff reports and `report.exported` for every export (ids, report key,
  period, branches, row count; no values or names).
* **Privacy:** no customer names/phones/ids in any aggregate; no complaint or review text; staff rating averages
  suppressed below 5 reviews; complaints involving staff are returned only to holders of `report.staff`.
* **Authz registry:** each new route is added by hand to `route_registry.json` (append only; none public, none
  member-only); `UPDATE_AUTHZ_MATRIX=1` regenerates only the bundle and matrix goldens.

## 6. API (all `GET`, `/api/v1/organizations/{organization_id}/reports/…`)

`overview` · `financial/summary`, `financial/revenue-by-service`, `financial/payments`, `financial/receivables`,
`financial/tax`, `financial/cancellations`, `financial/profitability` · `appointments/summary`,
`appointments/peak-times`, `appointments/exceptions` · `customers/summary`, `customers/retention`, `customers/membership`
· `inventory/summary`, `inventory/consumption`, `inventory/wastage`, `inventory/reorder` · `staff/performance`,
`staff/{staff_id}/performance`, `staff/trends` · `me/performance` · `experience/summary`, `experience/complaints`,
`experience/trends` · `insights`, `insights/settings` (`PUT` for the Owner) · `{report}/export.csv`,
`{report}/export.pdf`. Common parameters: `from`, `to` (inclusive business dates, maximum range 24 months),
`branch_id` (repeatable, narrow-only), `compare` (previous period). Responses always carry `scope`, `period`, `basis`,
`completeness`, `excluded_branches` (with the reason, e.g. "time zone not set") and `definitions` keys.

## 7. Frontend, charts, PDF

* Pages under `src/pages/reports/`; `useRpt` typed i18n hook and `en.reports.ts`; `reportsService.ts`; `types/reports.ts`;
  navigation by permission (Staff: "My performance"). Route components lazy-loaded.
* **Accessible SVG charts with data tables, no new dependency (safeguard 10):** `BarChart`, `LineChart`, `StackedBar`,
  `Sparkline`; each renders a real table (visible or screen-reader), has `role="img"` with title and description, does not
  rely on colour alone, and respects `prefers-reduced-motion`.
* **PDF:** `reportlab` tables with a definitions footer; no raster charts. **CSV:** §2.3 helper, UTF-8 with BOM, header
  comment block (report, scope, period, basis, generation time).

## 8. Tests that each stage must add (and pass before the next stage)

* 10.1: period/time-zone unit tests (23:30/00:30 around a month end, unset zone excluded, Monday weeks); scope
  intersection tests; catalogue completeness (every metric has formula/source/date/branch/limitations); migration
  round trip and parity; registry additions; **RLS overhead measurement** on synthetic data (timings recorded, no promise).
* 10.2: hand-calculated financial fixtures and all reconciliation tests in §2.2; payroll proof tests in §2.1; CSV helper
  tests; expense status rules (D8); margin completeness; dashboard-difference assertions.
* 10.3–10.5: hand-calculated fixtures per metric family; permission matrix per route; Manager A vs branch B through every
  route (list, summary, export, forged `branch_id`); staff-own function tests; privacy tests (no names, text, salary,
  revenue to staff); small-n suppression.
* 10.6: component and page tests with accessibility assertions.
* 10.7 (exports; gate includes the `expenses_csv` fix): `csv_safe` regression tests for the prefixes `=`, `+`, `-`, `@`,
  leading whitespace, tab and carriage return, applied to **both** the new exports and the existing `expenses_csv`; a test
  that a legitimate numeric negative amount stays numeric; a test that `expenses_csv` keeps its permission, filters,
  columns and output structure; export parity with the screen dataset and audit rows.
* 10.8–10.9: insight rules with and without thresholds; live suite (owner, manager, staff, accountant, front desk refused); full `check-all.ps1` with
  `REQUIRE_DB_TESTS=1`. All existing 1130 / 255 / 94 tests continue to pass and none is weakened.

## 9. Stage gates

10.0 (this document; Q1–Q7 closed) → 10.1 foundation → 10.2 financial → 10.3 appointments and customers → 10.4
inventory → 10.5 staff and experience → 10.6 screens → 10.7 exports (includes the approved `expenses_csv` security
fix) → 10.8 insights → 10.9 hardening and
`PHASE_10_FINAL_ACCEPTANCE_REPORT.md`. Each stage ends with its tests green; I stop for review if an unresolved business
rule or security issue appears. No commit, push, deployment or hosted migration without your separate approval.

## 10. Decisions Q1–Q7 — CLOSED

All seven were answered and approved by the owner on 2026-11-20. None remains open.

| # | Decision (closed) | Where it applies |
|---|---|---|
| Q1 | A payroll adjustment belongs to the **period of the payroll run** it corrects; adjustment totals are shown on their own line. | §2.1, stage 10.2 |
| Q2 | The narrowly scoped fix of the existing `expenses_csv` formula-injection vulnerability is **approved**, using the shared `csv_safe` helper, with regression tests. A security fix, not a redesign. | §2.3, **stage 10.7** |
| Q3 | The existing finance dashboard is **left unchanged**; the differences are documented (§2.4) and shown as a note on the new screens. | §2.4, stage 10.6 |
| Q4 | Per-refund-row GST rounding is acceptable when clearly labelled an **estimate** (up to ±0.01 per refund). | §2.2, stage 10.2 |
| Q5 | Warn when APPROVED or PAID amounts exist in "Product Purchases" or "Salon Supplies" in the period. These expenses are **never silently excluded or reclassified**. | D10, stage 10.2 |
| Q6 | Legacy payroll runs (`paid_before_payment_records`) are labelled exactly **"Legacy settled"**. No payment date is invented and they are not included as dated cash transactions. | §2.1 cash view, stage 10.2 |
| Q7 | Owner and Manager may hold `report.read_own` where the delegate guard requires it; the permission stays restricted to the authenticated user's own data. | §4, stage 10.1 |

## 11. Risks (carried from discovery, updated)

RLS overhead at scale is unmeasured (measured first in 10.1); cost data remains partial so the margin is an estimate;
refund GST is an estimate; staff attribution is nullable; staff and managers legitimately see different review counts
(labelled); hosted behaviour is untested (0012/0013 never run hosted).

## 12. Implementation notes (what changed between the design and the code)
* **One extra route** `GET /reports/scope/{report_key}` lists the branches a report can cover for the caller, so the screens show only permitted branches (it re-checks the report's permissions).
* **UTC range before the row policy.** Report queries add `col >= :t1 AND col < :t2` on the indexed timestamp column (a UTC range that surely contains the local-date window in any time zone) before the exact local-date predicate. This is a pure query change, no migration, and cut one measured aggregation from 1.4 s to 68 ms.
* **No index was added** in 0013: the existing indexes were sufficient on the synthetic dataset; the remaining cost is the per-row row policy (documented as a follow-up that needs the owner's approval because it would rewrite reviewed policies).
* **Refunds of later-cancelled invoices** are in the cash figures but are not deducted from revenue a second time (the invoice is already excluded from billed); a completeness note says so.
* **Operating margin** is shown only for branches where the caller holds `report.financial`, `expense.read` and `payroll.read`; direct stock cost is included only where the caller also holds `inventory.report`, and the panel says when it is not.
* **Insight settings** are stored in `report_insight_settings`; evaluation is on demand and stores nothing.

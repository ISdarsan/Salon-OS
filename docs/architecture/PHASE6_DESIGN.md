# Phase 6 Design — Billing, Invoices, Payments & Membership (M05)

Status: **implemented and tested locally** (migration `0005_billing_payments`). Not committed, not pushed, not applied to any hosted database. Not approved or frozen.
Companions: [BILLING_API](../development/BILLING_API.md) · [INVOICE_REFERENCE](../development/INVOICE_REFERENCE.md) · [PHASE6_TESTING](../development/PHASE6_TESTING.md) · earlier: [PHASE5_DESIGN](PHASE5_DESIGN.md), [SECURITY_ARCHITECTURE](SECURITY_ARCHITECTURE.md).

## 1. Business facts used (confirmed) and what was not decided

| Confirmed by the owner | Implementation |
|---|---|
| Receptionist bills and collects payment; accountant sees assigned branches only; managers/owners per existing permissions | Permissions as data (below); accountant grants are branch-scoped memberships, enforced by RLS |
| Membership card ₹100, lifetime, linked to a customer | `billing_settings.membership_fee` default `100.00` (a setting, owner can change); `membership_cards` has **no expiry column** |
| Regular and member prices | Taken from the Phase 3 variants/branch overrides |
| Cash, UPI, card, split payments | `payments` ledger, any mix per invoice |
| Receptionist may discount and approve refunds; no limits invented; reason, staff, amount, time recorded | Rights granted to the receptionist; limits are **settings, unset** |
| Menu prices are GST-inclusive; one GST registration per branch; no manual GST entry | `branch_tax_settings` per branch; tax is **extracted** from the amount, never typed |

Not decided (the product refuses to guess; each is an open question, P6-10…): GST rate and registration numbers, what "NA" in the member-price column means, how "onwards" prices are finalised, discount/refund limits and escalation, tips/service charge, packages/wallets/loyalty, credit (unpaid balance) policy, invoice numbering format, whether a membership fee carries GST.

## 2. Money and tax

* Every amount is `numeric(12,2)` in PostgreSQL and `Decimal` in Python (half-up to paise); the browser sends/receives decimal **strings** and sums with integer paise. No floats anywhere.
* GST-inclusive: for each line, `net = gross − discount`, `taxable = round(net × 100 / (100 + rate))`, `tax = net − taxable`, so `taxable + tax = net` exactly. The rate is **frozen on the invoice and each line** at issue time, so a later rate change never rewrites history.
* **No rate → no invoice.** If the branch has no configured rate, preview reports `tax_not_configured` and issuing is refused with a clear message (`invoice_blocked`). A rate of `0` is accepted only when the owner enters it deliberately.
* The tax is not split into CGST/SGST/IGST: the owner has not confirmed the intra/inter-state treatment (open question).

## 3. Pricing rules (`services/billing_math.py`, pure and unit-tested)

For each line the server decides the price; the browser only sends choices.

| Situation | Result |
|---|---|
| Non-member, price published | regular price |
| Member, member price published | member price (basis `member`) |
| Member, menu says **NA** or member price missing | **blocked** (`member_price_unresolved`) until the receptionist explicitly confirms charging the regular price (recorded in `pricing_note`) or types an amount |
| "Onwards" price | **blocked** until a final amount and a note are typed (basis `manual`) |
| No published price | **blocked** until an amount and note are typed; never defaults to 0 |
| Changing an already published price | needs `invoice.price_override` (not given to the receptionist) |
| Service unavailable at the branch (override) or inactive | blocked |

Branch overrides (`branch_variant_overrides`) take precedence over the organization price. Membership status is read from the customer's active card at issue time; old invoices keep the basis they were issued with, whatever happens to the card later.

## 4. Data model (migration 0005, 8 tables, 48 total)

| Table | Purpose / key rules |
|---|---|
| `billing_settings` | org row: membership fee (default 100.00), `membership_branch_scope` and `membership_fee_tax` (both NULL = undecided; issuing cards is blocked), `allow_outstanding_balance` (default **false**), `discount_limit_percent`, `refund_limit_amount` (both NULL = no limit) |
| `branch_tax_settings` | per branch: legal name, address, GSTIN (15-char format check), `tax_rate_percent` (NULL = not configured) |
| `invoice_counters` | per-branch counter, reachable **only** through `next_invoice_number()` (no table privilege, deny-all policy) |
| `invoices` | immutable after issue. Snapshots of seller and customer, frozen rate, totals with CHECKs (`subtotal − discount = total`, `taxable + tax = total`), `idempotency_key` + `request_hash`, partial unique index: one issued invoice per appointment |
| `invoice_lines` | append-only; per-line gross/discount/net/taxable/tax, discount reason + staff + time, price basis, pricing note, provider (stylist), service start/end |
| `payments` | **the ledger**: `payment` and `refund` rows, method, amount, reference, reason (required for refunds), who and when, idempotency key per row |
| `invoice_lines` product rows | `line_type = product`, price basis `sale`, optional `product_id` (retail, active; checked through the `sellable_product` definer function) | the Phase 7 inventory hook |
| `membership_cards` | one **active** card per customer (partial unique index); revoke keeps history |
| `cash_reconciliations` | append-only counted cash vs expected cash for a branch day; latest wins |

Integrity enforced by the database itself (so a missed application check cannot corrupt money):

* `guard_invoice_update`: an issued invoice can only become `cancelled`, only when its net received amount is zero, and nothing else may change; cancelled is final (even for the table owner).
* `guard_payment_insert` (row-locking): payments never exceed the invoice total, refunds never exceed what was received, only issued invoices accept payments. Concurrent requests serialize on the invoice row.
* `guard_invoice_line_insert`: lines can only be added in the transaction that issues the invoice.
* Deferred constraint trigger: the invoice header must equal the sum of its lines, and a membership invoice has exactly one line.
* Invoice numbers: `{branch code}-{6-digit counter}` from a row-locked counter: unique, sequential, gap-free for issued invoices (a rolled-back or blocked attempt consumes nothing). The format is a placeholder the owner has not confirmed.
* No `DELETE` and no `TRUNCATE` privilege on any billing table; `payments`, `invoice_lines` and `cash_reconciliations` have no `UPDATE` privilege at all.

## 5. Workflows

* **New bill** (`POST /branches/{b}/invoices`): customer (existing, or walk-in details which create a plain customer record in the same transaction), optional appointment (only `IN_PROGRESS`/`COMPLETED`; its services, stylist and times prefill the lines), lines, payments, all in one atomic request with an `Idempotency-Key`. A *preview* endpoint returns the same pricing with blocking issues and changes nothing.
* **Payment**: payments must add up to the total unless the owner has enabled outstanding balances; then a part-paid invoice stays open and further payments (`POST /invoices/{id}/payments`) are accepted up to the amount due.
* **Refund**: reason required; recorded as a ledger row (the original payment is never edited); limited to what was received; optional configurable limit escalates to `refund.override`.
* **Cancel**: only an invoice with net received zero (refund first); reason required; cancelling a membership invoice revokes its card.
* **Membership**: `POST /branches/{b}/memberships` collects the full fee, creates a membership invoice and the card atomically. The unique active-card index plus idempotency stop a second card or a second fee, including under concurrency.
* **Collections**: per-branch day totals by method (received, refunded, net), discounts, GST included, membership fees, unpaid amounts; a cash count records counted vs expected (the business day is the branch's own time zone; with none set the API says so instead of guessing).
* **PDF**: generated on demand from the immutable invoice (reprint = same invoice, an audit event each time). See INVOICE_REFERENCE.

## 6. Permissions (15 new, all data)

`invoice.read, invoice.create, invoice.cancel, invoice.price_override, payment.record, discount.apply, discount.override, refund.approve, refund.override, membership.read, membership.issue, membership.manage, cash.reconcile, report.financial, billing.configure`.

| Role | Granted |
|---|---|
| owner | all 15 |
| branch manager | all except `billing.configure` |
| receptionist | `invoice.read, invoice.create, payment.record, discount.apply, refund.approve, membership.read, membership.issue` |
| accountant | `invoice.read, cash.reconcile, report.financial` (assigned branches only) |
| staff, customer | none |

Left off the receptionist on purpose because the owner has not said so: cancelling invoices, overriding published prices, going over a limit, GST configuration, the daily collection report and the cash count. They are one data change away if the owner wants them.

## 7. Security fix: appointment history insert policy

The Phase 4 policy let anyone who could see an appointment write a history row for it. Migration 0005 replaces it (the old migration file is untouched; the downgrade restores the old policy): a history row must be written by the actor (`changed_by`), and only by someone entitled to that kind of change: front-desk permissions, the assigned stylist (progress), or the booking's own customer for `created`, `change_requested` and a status change to `CANCELLED`. Regression tests cover forged confirmations, outsiders, the other branch, accountants and the Phase 4/5 customer flows.

## 8. Audit

`invoice.created` (number, total, lines, discounts with reasons, manual-price notes), `payment.recorded`, `refund.recorded` (reason), `invoice.cancelled` (reason), `membership.issued`, `membership.revoked`, `invoice.pdf_generated`, `cash.reconciled`, `billing.settings_changed` and `billing.tax_settings_changed` (before/after). Each carries actor, branch and time. Card numbers are refused at the API (Luhn check on references) and never stored or audited.

## 9. Phase 7 hook (inventory), planned not built

An issued `service` invoice line carries `service_id`, `variant_id`, `staff_id`, branch and time. Phase 7 will consume the approved service–product mapping from those lines (and from `appointment_services` for services billed later) and must treat `invoices.status = 'issued'` as the trigger and `cancelled` as a reversal. Nothing of the inventory module exists in this phase.

## 10. Known limitations

1. Browser tests exist now (Playwright, headless Chromium, `npm run test:e2e`) but run against a **stubbed API and a fake sign-in service**: they prove the browser workflow and the exact requests sent, not the backend. There is **no full-stack browser test** (browser + real backend + database), no real-device or screen-reader check and no other browsers. Backend behaviour is covered by pytest with a real PostgreSQL.
2. Hosted Supabase untouched; no hosted migration.
3. ~~Rupee sign printed as "Rs."~~ Fixed in the review: the PDF embeds DejaVu Sans (bundled, redistributable) and prints ₹. Rendered pages were inspected visually (service, membership with and without GST, cancelled, missing GST number, a 40-line bill over 4 pages).
4. A membership is bought in its own step (own invoice and receipt), not as a line inside a service bill.
5. **Where a membership card is valid is NOT decided** (owner setting `membership_branch_scope`; cards cannot be issued until set). The earlier assumption that cards are valid at every branch was withdrawn in the review (T-55).
5a. **GST on the membership fee is NOT decided** (owner setting `membership_fee_tax`; cards cannot be issued until set) (T-60).
5b. **The invoice layout is the owner-confirmed job card** (C-16, T-57): all required fields are in the PDF; the logo is withheld; the health questions are not built (C-17). GST is Option A: the menu price is final and includes GST (C-14, P6-19 answered).
6. One GST rate per branch (no per-service rates, no CGST/SGST split, no HSN/SAC codes, no e-invoicing).
7. Product sales, client feedback and source are built (typed name/price, no price list, no discount or commission, no stock effect until Phase 7). The two health questions on the paper form are **not** built (C-17, P6-20).
8. No tips, service charge, packages, wallets, loyalty points, or customer-facing invoices in the portal.
9. Reports are the daily collection summary only; Phase 10 owns wider reporting. No opening cash float or expenses in the cash count.
10. Malayalam strings for Phase 6 are not translated (English fallback).

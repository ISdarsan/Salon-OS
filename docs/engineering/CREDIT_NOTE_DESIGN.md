# Credit notes: design only (not implemented, not enabled)

**Status: design for owner review. No code, table or endpoint exists. Issuance must stay unavailable until the owner decisions
at the end are answered**, because a credit note is a tax document: its content and numbering are governed by GST rules that
this project must not guess (`OPEN_QUESTIONS.md` P6-03, P6-07: GST rate and registration are still unset).

## What exists today
* Invoices are immutable once issued (`invoices`, `invoice_lines`, frozen `seller_snapshot`, `customer_snapshot`, `tax_rate_percent`,
  `tax_total`, per-branch counter numbering). Prices are GST-inclusive; tax is extracted, never added on top.
* Corrections today: **cancel** (only after every payment is refunded first) and **refunds**, recorded in the payment ledger
  with a reason, a limit check and an approver above the limit; concurrent refunds cannot exceed what was received.
* Missing: a document that corrects an issued invoice's *value or tax* without cancelling it (partial return, price
  correction, goodwill discount after issue). Today those can only be a refund (money) with no tax document.

## Required lifecycle (proposal)
`draft` → `issued` (immutable, numbered) → optionally `cancelled` only by a later documented correction, never edited.
A credit note references exactly one original invoice and cites its number and date.

## Data (proposed fields)
| Field | Rule |
|---|---|
| id, organization_id, branch_id | tenant keys; composite foreign keys to the original invoice, same branch and organization |
| credit_note_number | its own per-branch series (format is an owner decision); unique; assigned at issue inside the transaction |
| original_invoice_id | required; original must be `issued`, not cancelled |
| reason_code, reason_note | mandatory; fixed list is an owner decision |
| lines | each references an original `invoice_line`; quantity and value may not exceed what remains uncredited (sum over all credit notes for that line) |
| taxable_total, tax_total, total | computed by the same deterministic billing math from the original line's **frozen rate**; never recomputed from current settings |
| seller_snapshot / customer_snapshot | copied from the original invoice |
| issued_by, issued_at, approved_by | approval rule above a configurable limit, mirroring refunds |
| idempotency_key, request_hash | same pattern as invoices and refunds |

## Constraints and integrations
* Sum of credit notes per invoice line never exceeds that line; enforced by a constraint trigger, not only in code.
* Append-only: no update or delete; a mistaken note is corrected by another document, as with invoices.
* **Refund link:** money returned for a credit note is a normal refund in the payment ledger, linked to the credit note, so
  collection summaries reconcile: invoice total − credit notes = net sales; payments − refunds = net collected.
* **Inventory:** a credit note for returned retail goods does **not** restock automatically; restocking stays an explicit,
  authorized stock entry (consistent with "nothing deducts or restores silently").
* **Reports:** revenue, GST and margin reports must subtract credit notes in the period issued; each affected report needs a
  reconciliation test against raw tables before enablement.
* **PDF:** its own template, naming the original invoice; marked clearly as a credit note.
* **Audit:** `credit_note.issued` with actor, approver, invoice, totals.
* **Permissions:** a new `credit_note.issue` right (and `credit_note.approve` above the limit); not granted to the receptionist by default.
* **RLS:** same pattern as invoices: select at the branch, insert by permission, no update or delete.

## Owner decisions required before any issuance (do not assume)
1. GST registration status per branch and the rate(s) (also unblocks invoicing itself).
2. Whether credit notes are used at all, or refunds plus cancellation remain the only correction path.
3. Numbering format and series reset rules; reason list; the time limit after the invoice date.
4. Approval limit and who approves; whether the receptionist may issue below the limit.
5. Whether a credit note may correct the tax rate itself (an accountant/legal question).
6. Treatment of membership fees (taxable or not: P6-16) in credit notes.

## Test plan once unblocked
Totals and rounding parity with invoice math; over-credit refused (single, cumulative, concurrent); frozen-rate use after the
branch rate changes; cancelled and foreign-branch originals refused; permission and tenant isolation goldens; append-only
and tenant composite foreign keys at the database; reports reconciliation; PDF text.

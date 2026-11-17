# Invoice / job-card reference (authoritative)

**Status: CONFIRMED by the owner (2026-11-17), verified against the image file (2026-11-17, second check).**

**Reference image (exact path): `assets/WhatsApp Image 2026-11-16 at 10.05.46 AM.jpeg`** (107,273 bytes, SHA-256 `2A036E5C…33E7B2`, file time 16-11-2026 16:38:01). It shows the hand-filled **Job Card**, serial **5902**, dated **14-11-26**, one customer, two services.

**Is it a new document?** No. The recursive search of `assets/` found no new content. The file is the *same file* that previously lived at `assets/manual-ledgers/WhatsApp Image 2026-11-16 at 10.05.46 AM.jpeg`: same name, same size and same timestamps; it has been **moved** up one folder (the copy in `manual-ledgers/` is gone). It is the same Job Card (5902, 14-11-26) as before, one of two photographs of that card; the other, `assets/manual-ledgers/WhatsApp Image 2026-11-16 at 10.05.45 AM (1).jpeg`, is the same card from a slightly different angle with identical fields. No other invoice, bill or receipt exists anywhere under `assets/`.

> The photograph contains a real customer's name and phone number. They are **not** copied into this repository: tests, samples and documents use synthetic data only.

## Comparison with the generated PDF (second check)

Every printed label and column of the photograph, in the order printed, against the current PDF:

| # | Photograph (printed text) | PDF | Result |
|---|---|---|---|
| 1 | Brand mark "naturals – India's No.1 hair and beauty salon" | Branch's own legal name / branch (no logo) | Withheld on purpose (T-57) |
| 2 | Title "JOB CARD" | "JOB CARD / INVOICE" | Wording differs on purpose (it is also a GST invoice) |
| 3 | Serial No. (5902 pre-printed above the label, left) | **Serial No.** first row of the left label column | **Corrected in this check**: it had been placed top-right; moved to match the card |
| 4 | Date (top right) | **Date** (top right) | Match |
| 5 | Client Information | **Client Information** | Match |
| 6 | Full Name | **Full Name** | Match |
| 7 | Customer Status | **Customer Status** (Member / Regular) | Match |
| 8 | Contact Details | **Contact Details** | Match |
| 9 | Service Requested | **Service Requested** | Match |
| 10 | Technician Assigned | **Technician Assigned** | Match |
| 11 | Column "SI No." | **Sl. No** | Match (the card prints "SI No."; the PDF's "Sl." is the same abbreviation, wrapped over two lines like the card's) |
| 12 | Column Service | **Service** | Match |
| 13 | Column Provider | **Provider** | Match |
| 14 | Columns ST, ET | **ST, ET** | Match |
| 15 | *(no column)* | **Amount** | **Added on purpose** between ET and Cash: an invoice must show each price; the card has no amount column |
| 16 | Columns Cash, Gpay, Card | **Cash, GPay, Card** | Match. Spelling: the card prints "Gpay", the owner's list says "GPay"; the PDF follows the owner's list |
| 17 | Column Sale | **Sale** | Match |
| 18 | Service Total | **Service Total** | Match |
| 19 | Sales total (lower-case "total" on the card) | **Sales Total** | Match (capitalisation follows the owner's list) |
| 20 | Client Feedback | **Client Feedback** | Match |
| 21 | Client Source | **Client Source** | Match |
| 22 | Product Purchased | **Product Purchased** | Match |
| 23 | Skin Sensitivity Rashes ? | not present | Withheld on purpose (sensitive; C-17, P6-20) |
| 24 | Recent surgeries or medical conditions ? | not present | Withheld on purpose (sensitive; C-17, P6-20) |

**Order:** the card's order is Serial No., Client Information, Full Name, Customer Status, Contact Details, Service Requested, Technician Assigned, table, Service Total, Sales total, Client Feedback, Client Source, Product Purchased. The PDF has the same order; a regression test now asserts it. The only things between the table and Client Feedback are the GST breakdown (taxable value, GST included) and the balance due, which a GST invoice needs and the card lacks.

**Handwritten entries on the photograph, and what they tell us (nothing was invented from them):**
* The payment method is written *by hand next to the Service Total* ("gpay") rather than in the Cash/Gpay/Card columns, which are empty on the card. The PDF therefore prints the amounts received per method in the table's *Received* row, under those columns, and the method breakdown stays in the payment ledger.
* A provider name followed by ditto marks for the following rows; start times only (ST filled, ET blank). The PDF prints provider and ST/ET per line when they are recorded.
* "Scalp ✓" and "GR:" in the right margin: handwritten, meaning unknown, not a printed field. Not reproduced (P6-12).

**Missing or incorrectly named fields after this check:** none. One positional correction (Serial No.) was made. The remaining differences are the deliberate ones in rows 1, 2, 15, 23 and 24.

## Field by field

| On the photograph | In the SalonOS PDF / invoice | Status |
|---|---|---|
| Serial No. (pre-printed, red) | **Serial No.** = invoice number `{branch code}-{6-digit counter}`, first row of the label column as on the card | Done |
| Date | **Date** in the branch time zone | Done |
| Full Name | **Full Name** (customer, or the walk-in name) | Done |
| Customer Status | **Customer Status**: Member / Regular | Done |
| Contact Details | **Contact Details** (phone) | Done |
| Service Requested | **Service Requested** (first three services, "and N more") | Done |
| Technician Assigned | **Technician Assigned** (distinct providers on the bill) | Done |
| Table: Sl. No | **Sl. No** | Done |
| Table: Service | **Service** (product rows are prefixed "Product:") | Done |
| Table: Provider | **Provider** (the stylist) | Done |
| Table: ST / ET | **ST / ET** (start and end time, branch time) | Done |
| Table: Cash, GPay, Card | **Cash, GPay, Card** columns. Payments belong to the whole bill (they can be split), so the amounts received per method are printed in the table's *Received* row under those columns (and *Refunded* if any). "GPay" is the form's word for UPI (key `upi`). | Done |
| Table: Sale | **Sale** column: the amount of each product sold | Done |
| (none: the paper table has no amount column) | **Amount** column added: the service price after discount (needed on an invoice) | Added |
| Service Total | **Service Total** (services after discounts) | Done |
| Sales Total | **Sales Total** (products) | Done |
| Client Feedback | **Client Feedback** (optional free text, max 1,000 characters) | Done |
| Client Source | **Client Source** (optional, max 120 characters) | Done |
| Product Purchased | **Product Purchased** (names and quantities of the product rows) | Done |
| "GR:" and ticks/initials handwritten in the margin | Unknown meaning, handwritten, not a printed field. Not reproduced | Open (P6-12) |
| Brand mark "naturals – India's No.1 hair and beauty salon" | **Left out** until branding permission is confirmed (decision T-57). Header shows the branch's own legal name | Withheld |
| **Skin Sensitivity Rashes ?** and **Recent surgeries or medical conditions ?** | **Not added** (see below) | Separate feature |

Added because the invoice is GST-inclusive (owner decision, no values invented): seller block (legal name, branch, address, the branch's **GST registration number or the words "GST registration: not configured"**), the taxable value and GST amount that are *inside* the total, the discount line with its reason and staff member, balance due, a "CANCELLED" marking, and the sentence "prices include GST (GST is not added on top)".

## How the figures reconcile

* `Service Total` = sum of service lines after discounts; `Sales Total` = sum of product lines; `Total = Service Total + Sales Total` and equals the invoice total the server stored. The PDF prints the server's `service_total`, `sales_total`, `taxable_total`, `tax_total` and payments; it calculates nothing itself. A regression test checks that every figure on the page appears in the stored invoice.
* **GST: Option A (confirmed).** The menu price is the final customer-payable price and already includes GST. Example: a ₹1,000 item costs the customer ₹1,000; GST is *inside* it (at a test rate of 12%: taxable value 892.86 + GST 107.14 = 1,000.00). GST is never added on top, and a payment of ₹1,120 for that item is refused. The rate and the branch registration number stay configurable per branch; none is assumed (an unconfigured branch cannot issue invoices).

## Product sales

A product sale is a line on the same invoice (`line_type = product`, price basis `sale`). Products have no price list yet (that belongs with inventory in Phase 7), so the receptionist types the product name, quantity and the price charged (already GST-inclusive). A line may link a **retail** product from the catalogue (`product_id`; checked to be an active retail product, without giving the receptionist access to the product catalogue); that link is the hook Phase 7 will use to reduce stock. A bill may be product-only. Product lines carry no discount and no stylist in this version.

## Sensitive fields: deliberately not built

*Skin sensitivity / rashes* and *recent surgeries or medical conditions* are **health information**. They are **not** added to invoices or to any ordinary record, and the API rejects such fields. They need their own owner-approved feature before anything is stored: written consent, who may see them (restricted permission, not every receptionist), retention, deletion on request, an audit trail, and a privacy notice. Open question **P6-20** asks the owner for those decisions. Until then staff can keep recording this on paper.

## Rendering checks

Rendered pages were inspected visually (service bill with discount reason, price note and product sale; membership with and without GST; cancelled invoice with no GST number; a 40-line worst case with long names over several pages). Fonts are embedded (DejaVu Sans, real ₹ sign). See [PHASE6_TESTING.md](PHASE6_TESTING.md).

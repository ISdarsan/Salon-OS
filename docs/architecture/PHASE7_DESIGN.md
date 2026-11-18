# Phase 7 Design — Consumable & Retail Inventory (M06)

Status: implemented locally, awaiting owner review. **Not approved, not committed, not pushed.** Companions: [INVENTORY_IMPORT_GUIDE](../development/INVENTORY_IMPORT_GUIDE.md) (workbook analysis + import) · [PHASE7_TESTING](../development/PHASE7_TESTING.md) · [DATABASE_SCHEMA §6f](DATABASE_SCHEMA.md) · [SECURITY_ARCHITECTURE](SECURITY_ARCHITECTURE.md). Migration `0006_inventory` (additive; 0001–0005 untouched).

## 1. What is decided, and what is not

| Confirmed / established | Implementation |
|---|---|
| Organization = tenant, branch = authorization boundary; owner sees consolidated + per-branch, managers their branches | every table carries `organization_id` (+ `branch_id` where it is branch data); branch-scoped RLS; consolidated reads are narrowed by RLS to what the caller may see |
| Inventory is an append-only ledger; base units g / ml / piece / kit; explicit conversions; negative stock allowed but flagged; aggregate per product per branch | `stock_movements` (no UPDATE/DELETE, guard trigger), `stock_levels` (trigger-maintained), `unit_conversions`; negatives flagged, never blocked |
| Phase 3 mapping (fixed / length / kit / group / range / actual / branch override / effective dates), approved lines only, immutable | reused unchanged through `mapping_resolution`; length-dependence = variant-specific lines |
| Human oversight: no AI/CV changes inventory | every stock change is a person's request with an audit event; nothing automatic except the owner-configured retail posting rule |

**Not decided (P7-01…P7-11): the product stays neutral.** Every policy value is NULL until the owner sets it (`inventory_settings`): usage trigger, retail posting rule, overuse tolerance, expiry alert days, whether kits may be partial. Unset means: the queue uses the **recommended default** (usage confirmed after the appointment is completed) and says so; retail sales take **no** stock automatically; any excess over a standard is flagged (no tolerance assumed); expiry is flagged only for expired batches; kits are whole.

## 2. Data model (migration 0006, 18 tables)

* **Reused, not duplicated:** the Phase 3 `products` table (kind consumable/retail, base unit, SKU, barcode, pack size, status). `product_inventory_profiles` (1:1) adds category, expiry tracking, default supplier and an optional **retail price (NULL = none; never defaulted to 0)**.
* `unit_conversions` — the only seeded rows: physical definitions (kg = 1000 g, l = 1000 ml, identity for g/ml/piece/kit).
* `inventory_settings`, `suppliers` (unique name per org, status), `branch_stock_settings` (branch availability + optional minimum stock).
* `stock_batches` (batch code and/or expiry date per branch+product; composite FK keeps a movement's batch on the same branch and product).
* `stock_movements` — **the ledger.** Signed quantity in the product's base unit plus the entered quantity/unit (audit of conversions), type (`opening`, `inward`, `outward`, `consumption`, `wastage`, `damage`, `expiry_writeoff`, `adjustment`, `transfer_out`, `transfer_in`, `sale`, `reversal`), reason, reference (type + id of the originating record), actor, `occurred_at`, idempotency key + line number (unique), request hash, `reverses_movement_id` (one reversal per movement). CHECKs: sign by type, non-zero, reason required for outward/wastage/damage/expiry/adjustment/reversal, unit set, reversal ⇔ link. A trigger checks the unit equals the product's base unit and that a reversal exactly cancels its original.
* `stock_levels` — `(branch, product) → quantity`. **No INSERT/UPDATE for the application role**: an AFTER INSERT trigger on the ledger upserts it. The upsert takes the row lock, so concurrent movements serialise and the level always equals the ledger sum (tested with parallel requests).
* Purchasing: `purchase_orders` (draft / ordered / cancelled), `purchase_order_lines`, `goods_receipts` (optional order link, supplier invoice reference, received date, receiver), `goods_receipt_lines` (entered qty/unit, base qty, **unit cost only if supplied**, batch, link to its ledger row; immutable).
* Transfers: `stock_transfers` (requested → dispatched → received, or cancelled; source ≠ destination), `stock_transfer_lines` (requested / dispatched / received quantities, the source batch identity copied so the destination can create the matching batch).
* `service_consumptions` + `service_consumption_lines` (confirmation by a person; target = appointment service **or** invoice line; partial unique indexes allow one *confirmed* record per target; a guard trigger checks the target belongs to the same org/branch/service), `invoice_stock_postings` (one per retail invoice line, `UNIQUE(invoice_line_id)`).
* `inventory_import_batches` (preview batches; see the import guide).
* Definer functions (narrow, `search_path=''`, permission-checked): `retail_products_for_sale`, `sellable_product`(Phase 6), `product_stock_info`, `inventory_profile_names`, `transfer_branches`.

## 3. Rules of the ledger

1. **Append-only.** A mistake is a new `reversal` (exact opposite, same batch) or an `adjustment`. The database refuses UPDATE/DELETE even for the table owner.
2. **Idempotent.** Every stock-changing request needs an `Idempotency-Key`; a retry returns the original (`200` + `Idempotent-Replay`), a different body with the same key is `409`. Derived keys (`transfer-out:{line}`, `sale:{invoice line}`, `import-{batch}`) make internal retries safe.
3. **Locked.** The aggregate upsert serialises concurrent movements; transfer, usage and posting rows are locked `FOR UPDATE` before their state changes.
4. **Units.** A quantity is entered in a unit that fits the product (g/kg, ml/l, piece, kit), converted exactly, never rounded silently (> 3 decimals refused), pieces whole, kits whole until the owner allows partial (P7-06).
5. **Stock only rises** through a confirmed goods receipt, a confirmed transfer receipt, an opening entry (manual or approved import) or an explicit adjustment. Creating or placing an order changes nothing; no payment or expense is created (Phase 8).

## 4. Workflows

* **Receiving.** `POST /branches/{b}/goods-receipts`: against a *placed* order (every line names an order line; partial receipts allowed; over-receipt allowed but shown as `over`) or direct (no order). A product that tracks expiry needs a batch expiry date. Order fulfilment (`none/partial/complete/over`) is computed from non-reversed receipt lines.
* **Transfers.** Request (source branch) → **dispatch** (ledger `transfer_out` at the source; stock is *in transit*, not available at the destination) → **receive** at the destination for the quantities that arrived (`transfer_in`). A shortfall is flagged (`has_discrepancy`) and stays visible; resolving it is a manual adjustment (policy P7-05). Cancel only before dispatch. The sending manager can name destination branches through `transfer_branches` without being able to read them.
* **Service consumption.** `GET /consumption/preview` resolves the **approved** mapping for the service, variant, branch and service date and lists each component with its mode (fixed / range / actual), the standard text, and for a group the acceptable products with the branch's stock. `POST /consumption` records what a person confirms: fixed components default to the mapping quantity (an entered amount is recorded as an actual and compared with the standard), range and DEPENDS components **require** the entered amount and unit, a group requires the product actually used, a component can be skipped only with a reason. A service with no usable approved line records nothing (`no_approved_mapping`). Overuse beyond the standard (plus the owner's tolerance, if set) is flagged in the response and the history, not blocked. One confirmation per appointment service / invoice line (and the same visit cannot be counted again through its invoice or its appointment); a retry is a replay; a mistake is undone by **reversing the whole confirmation** (compensating ledger rows) after which it can be confirmed again. The confirming person is recorded, with the stylist and the policy in force.
* **The trigger (P7-01) is configuration, not deduction.** It only decides which services appear in the "waiting for confirmation" queue (`appointment_completed` | `invoice_issued` | `manual_only`; recommended default `appointment_completed` while unset). Neither invoicing nor confirming an appointment changes stock (tested).
* **Retail sales.** A Phase 6 product line may carry an optional `product_id` (an active **retail** product). When the sale is posted, the line takes `quantity × pack` from stock (piece/kit: the quantity; g/ml: needs the product's pack size, otherwise the line is reported `pack_size_missing`, never guessed). *When* it is posted follows `retail_stock_posting`: `on_invoice`, `on_full_payment`, `manual` or unset (no automation; an authorized person posts explicitly with `POST /invoices/{id}/stock-posting`). The hooks run inside billing after the invoice/payment is saved; a problem is audited (`stock.sale_posting_failed`) and **never blocks the sale**. Postings are keyed per invoice line, so retries, repeated payments and concurrent posts deduct once. Cancelling an invoice (which already requires a zero net payment) reverses its postings. Historical invoices are never altered.
* **Expiry.** Batches carry an optional expiry date; expired stock with a positive remainder is flagged (never assumed usable), "expiring soon" appears only when the owner sets an alert period, and an expired batch is written off by an explicit `expiry_writeoff` entry against that batch. Using the earliest expiry first is a documented recommendation, not enforced.
* **Import.** See the import guide.

## 5. Permissions (12 new, data in `role_permissions`)

`inventory.read`, `inventory.product.manage` (org: product facts; branch: availability/minimum), `inventory.supplier.manage`, `inventory.purchase.create`, `inventory.receive`, `inventory.adjust` (opening, outward, wastage, damage, expiry write-off, adjustments), `inventory.consume`, `inventory.transfer`, `inventory.import.preview`, `inventory.import.approve`, `inventory.report`, `inventory.configure`.

| Role | Grants (team decision T-65, revisable: roles are data) |
|---|---|
| owner | all 12 |
| branch_manager | all except `configure`, `supplier.manage`, `import.approve` (their own branch) |
| accountant | `read`, `report` (assigned branches, read-only) |
| receptionist, staff, customer | none (the biller gets retail stock posting through billing rights only) |

Who records usage in practice is open (P7-01); a stylist cannot confirm usage until the owner grants `inventory.consume` to that role.

## 6. Security

RLS enabled and forced on all 18 tables, branch-scoped policies, no DELETE/TRUNCATE; the ledger, receipt lines and consumption lines have no UPDATE; `stock_levels` and `unit_conversions` cannot be written by the application role. Insert policies tie the movement type to the right: inward → receive, opening/outward/wastage/damage/expiry/adjustment → adjust (opening also import-approve), consumption → consume, transfers → transfer, sale → invoice.create, reversal → adjust/consume/invoice rights. A forged actor or another branch is refused by the database. Error bodies leak no database details. Every endpoint is tested per role, branch and tenant.

## 7. UI (15 routes under `/inventory`)

Overview · Products & stock (catalogue) · Product detail + history · Branch stock · Stock inward · Stock outward · Adjustments · Service usage · Suppliers · Purchase orders · Transfers · Expiry · Stock import · Reports · Settings. Shared line editor (units follow the product), idempotency keys reused only while the request is unchanged, explicit empty/loading/error states, responsive tables, English only (Malayalam falls back).

## 8. Phase 7 hook consumed from Phase 6
`invoice_lines.product_id` (retail), `invoice_stock_postings`, cancel → reverse; the POS lists retail products through `GET /branches/{b}/retail-products` (never fabricating a price).

## 9. Known limitations
1. Aggregate stock per product per branch; opened-container tracking is not built (P7-07; the batch table and ledger leave room).
2. No FEFO enforcement, reorder drafts, stock-take (count sheets) or variance workflow; manual adjustments cover counts.
3. Purchase order lines are immutable after creation (cancel and re-create); no approval flow (P7-04); no costing or valuation reports.
4. Transfer shortfalls are flagged, not auto-resolved (P7-05).
5. Reversal prompts use the browser prompt box; no full-stack browser test (browser tests stub the API).
6. The POS offers a retail-product picker (optional): a picked product fills its name and a *configured* price and links the sale to stock; a typed product is not linked and is reported `unlinked`.
7. Malayalam strings are not translated; no print/export of reports.
8. The real stock workbooks were analysed, not imported; no stock value is seeded.

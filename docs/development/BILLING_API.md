# Billing API (Phase 6)

All paths are under `/api/v1/organizations/{organization_id}`. Money is a **decimal string** (`"1500.00"`). Requests reject unknown fields. Errors use the standard shape `{"error": {"code", "message", "request_id", ...}}`; billing refusals add `issues: [{code, message, line_index}]`. Interactive docs: `/docs` on a running backend.

## Idempotency (all money-moving POSTs)
`Idempotency-Key: <8-64 chars of A-Z a-z 0-9 . _ : ->` is **required** on issue invoice, add payments, refund and issue membership. A retry with the same key and the same body returns the original result (`200` + `Idempotent-Replay: true`, instead of `201`); the same key with a different body is `409 idempotency_key_reused`. The frontend keeps one key per unchanged bill, so a retry after a timeout cannot charge twice.

## Settings
| Method & path | Permission | Notes |
|---|---|---|
| `GET /billing/settings` | any billing right | membership fee (`membership_fee_is_default`), `membership_branch_scope` and `membership_fee_tax` (**null = the owner has not decided; issuing cards is blocked**), `allow_outstanding_balance`, limits |
| `PUT /billing/settings` | `billing.configure` (org-wide) | `membership_fee`, `membership_branch_scope` (`all_branches` \| `issuing_branch`), `membership_fee_tax` (`taxable` \| `not_applied`; neither can be cleared once set), `allow_outstanding_balance`, `discount_limit_percent`/`clear_discount_limit`, `refund_limit_amount`/`clear_refund_limit`; audited before/after |
| `GET/PUT /branches/{b}/billing/tax-settings` | read: `invoice.create`; write: `billing.configure` | `legal_name`, `address`, `gst_registration_number` (15 chars), `tax_rate_percent`; `configured` is false until a rate exists |

## Point of sale
| Method & path | Permission (at the branch) | Notes |
|---|---|---|
| `GET /branches/{b}/billing/catalogue?customer_id=` | `invoice.create` | active services with branch overrides applied, member flag (`is_member` is true only if the card is valid at this branch; `card_not_valid_here` says when it is not), per-variant price status |
| `POST /branches/{b}/invoices/preview` | `invoice.create` | prices a request, returns totals and `issues`, `can_issue`; saves nothing |
| `POST /branches/{b}/invoices` | `invoice.create` (+ `payment.record` if payments, `discount.apply` if discounts) | body: `customer_id` or `walk_in{full_name, phone}`, optional `appointment_id` (lines then default to the appointment's services), `lines[]`, `sales[]` (product sales: `{description, quantity, unit_price, product_id?}`, GST-inclusive price; a bill may be product-only), `payments[]`, `note`, `client_feedback` (≤1,000 chars), `client_source` (≤120). Unknown fields, including any health field, are rejected with 422. Line: `variant_id, quantity, staff_id, unit_price+price_note, accept_regular_price, discount_amount|discount_percent + discount_reason`. `422 invoice_blocked` with `issues` when it cannot be issued; `403` for discount/price rights or limits; `422 payment_invalid` when payments do not add up |

Blocking issue codes: `product_not_sellable` (linked product is not an active retail product), `tax_not_configured`, `gst_registration_missing` (rate above 0 but no registration number), `membership_scope_not_configured` and `membership_fee_tax_not_configured` (membership issuance only), `member_price_unresolved`, `starting_price_needs_amount`, `price_not_published`, `not_available_at_branch`, `service_not_billable`, `service_not_found`, `staff_not_found`, `no_lines`, `discount_too_large`, `appointment_not_billable`, `appointment_already_invoiced`, `customer_mismatch`, `variant_required`; permission codes (`403`): `discount_not_permitted`, `price_override_not_permitted`, `discount_limit_exceeded`.

## Invoices
| Method & path | Permission | Notes |
|---|---|---|
| `GET /invoices?branch_id&customer_id&status&q&issued_from&issued_to&limit&offset` | `invoice.read` | summaries only (no ledger); rows are narrowed to the caller's branches by RLS |
| `GET /customers/{id}/invoices` | `invoice.read` | customer invoice history |
| `GET /invoices/{id}` | `invoice.read` at the invoice's branch | lines, tax, payment/refund ledger, snapshots; other branch = `404` |
| `GET /invoices/{id}/pdf` | `invoice.read` | `application/pdf`, `Cache-Control: no-store`; audited |
| `POST /invoices/{id}/payments` | `payment.record` | `{payments:[{method, amount, reference}]}`, up to the amount due |
| `POST /invoices/{id}/refunds` | `refund.approve` | `{method, amount, reason, reference}`; at most what was received; `403` above the configured limit without `refund.override` |
| `POST /invoices/{id}/cancel` | `invoice.cancel` | `{reason}`; `409` unless the net received amount is zero |

Payment status: `unpaid`, `partial`, `paid`, `partially_refunded`, `refunded`. `balance_due` = total − payments received (a refund returns money and does not re-open the invoice).

## Membership
| Method & path | Permission | Notes |
|---|---|---|
| `GET /customers/{id}/membership` | `membership.read`, `invoice.create` or `membership.issue` | `{is_member, card}` |
| `POST /branches/{b}/memberships` | `membership.issue` | `{customer_id, payments[]}`: fee collected in full; `409 membership_exists` if already a member; `422 invoice_blocked` until the owner has set the membership scope and fee tax (and, if taxable, the branch GST rate and registration number). The invoice carries `tax_treatment` (`inclusive` or `not_applied`) |
| `POST /memberships/{card_id}/revoke` | `membership.manage` | `{reason}` |

## Collections
| Method & path | Permission | Notes |
|---|---|---|
| `GET /branches/{b}/billing/summary?date=YYYY-MM-DD` | `report.financial` | day in the **branch** time zone; `422` with `reason: branch_timezone_missing` if unset |
| `POST /branches/{b}/billing/reconciliations` | `cash.reconcile` | `{business_date, counted_cash, note}`; expected cash is computed by the server; future days refused |

## Invoice read model (job-card totals)
`GET /invoices/{id}` returns `service_total` (services after discounts), `sales_total` (products), `total` (= their sum, GST included, never added on top), `taxable_total` / `tax_total` (the GST that is inside `total`), `client_feedback`, `client_source`, and lines with `line_type` (`service` | `membership` | `product`) and `price_basis` (`regular` | `member` | `manual` | `fee` | `sale`). The PDF prints exactly these figures.

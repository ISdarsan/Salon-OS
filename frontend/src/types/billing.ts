/** Billing API shapes. Money is always a decimal STRING ("1500.00"); it is never parsed into a float for arithmetic. */

export type Method = 'cash' | 'upi' | 'card'
export type PaymentStatus = 'unpaid' | 'partial' | 'paid' | 'partially_refunded' | 'refunded'

export interface PaymentInput {
  method: Method
  amount: string
  reference?: string
}

export interface LineInput {
  variant_id: string
  quantity: number
  staff_id?: string | null
  unit_price?: string
  price_note?: string
  accept_regular_price?: boolean
  discount_amount?: string
  discount_percent?: string
  discount_reason?: string
}

export interface SaleInput {
  description: string
  quantity: number
  unit_price: string
  product_id?: string | null
}

export interface InvoiceInput {
  customer_id?: string
  walk_in?: { full_name: string; phone?: string | null }
  appointment_id?: string
  lines: LineInput[]
  sales?: SaleInput[]
  payments: PaymentInput[]
  note?: string | null
  client_feedback?: string | null
  client_source?: string | null
}

export interface PreviewIssue {
  code: string
  message: string
  line_index: number | null
}

export interface PreviewSale {
  index: number
  description: string
  quantity: number
  unit_price: string | null
  net_amount: string | null
  tax_amount: string | null
}

export interface PreviewLine {
  index: number
  variant_id: string
  description: string
  quantity: number
  price_basis: string | null
  unit_price: string | null
  gross_amount: string | null
  discount_amount: string | null
  net_amount: string | null
  tax_amount: string | null
  status: 'ok' | 'needs_choice' | 'needs_amount' | 'unavailable'
  code: string | null
  message: string | null
  regular_price: string | null
}

export interface InvoicePreview {
  customer_id: string | null
  is_member: boolean
  tax_rate_percent: string | null
  lines: PreviewLine[]
  sales: PreviewSale[]
  subtotal: string | null
  discount_total: string | null
  total: string | null
  tax_total: string | null
  issues: PreviewIssue[]
  can_issue: boolean
  allow_outstanding_balance: boolean
}

export interface PosVariant {
  variant_id: string
  label: string | null
  regular_price: string | null
  member_price: string | null
  member_available: boolean
  is_starting_price: boolean
  price_status: string
  price_code: string | null
  price_message: string | null
  unit_price: string | null
}

export interface PosService {
  service_id: string
  name: string
  category: string | null
  audience: string
  variants: PosVariant[]
}

export interface PosCatalogue {
  is_member: boolean
  card_not_valid_here: boolean
  tax_configured: boolean
  services: PosService[]
}

export interface InvoiceSummary {
  id: string
  branch_id: string
  invoice_number: string
  kind: 'service' | 'membership'
  status: 'issued' | 'cancelled'
  customer_id: string
  customer_name: string
  issued_at: string
  total: string
  amount_paid: string
  amount_refunded: string
  balance_due: string
  payment_status: PaymentStatus
  member_pricing_applied: boolean
}

export interface InvoiceLine {
  id: string
  description: string
  quantity: number
  price_basis: string
  unit_price: string
  gross_amount: string
  discount_amount: string
  net_amount: string
  tax_amount: string
  discount_reason: string | null
  discount_by_name: string | null
  discount_at: string | null
  pricing_note: string | null
  staff_name: string | null
}

export interface Payment {
  id: string
  kind: 'payment' | 'refund'
  method: Method
  amount: string
  reference: string | null
  reason: string | null
  recorded_by_name: string | null
  recorded_at: string
}

export interface Invoice extends InvoiceSummary {
  appointment_id: string | null
  subtotal: string
  discount_total: string
  taxable_total: string
  tax_total: string
  tax_rate_percent: string
  tax_treatment: 'inclusive' | 'not_applied'
  service_total: string
  sales_total: string
  client_feedback: string | null
  client_source: string | null
  seller: Record<string, string | null>
  customer: Record<string, string | null>
  note: string | null
  issued_by_name: string | null
  cancelled_at: string | null
  cancel_reason: string | null
  lines: InvoiceLine[]
  payments: Payment[]
}

export interface MembershipCard {
  id: string
  customer_id: string
  invoice_number: string | null
  status: 'active' | 'revoked'
  issued_at: string
  issued_by_name: string | null
  lifetime: boolean
}

export interface MembershipStatus {
  customer_id: string
  is_member: boolean
  card: MembershipCard | null
}

export interface BillingSettings {
  membership_fee: string
  membership_fee_is_default: boolean
  /** null = the owner has not decided; issuing cards is blocked until both are set. */
  membership_branch_scope: 'all_branches' | 'issuing_branch' | null
  membership_fee_tax: 'taxable' | 'not_applied' | null
  allow_outstanding_balance: boolean
  discount_limit_percent: string | null
  refund_limit_amount: string | null
}

export interface TaxSettings {
  branch_id: string
  legal_name: string | null
  address: string | null
  gst_registration_number: string | null
  tax_rate_percent: string | null
  configured: boolean
}

export interface MethodTotals {
  method: Method
  received: string
  refunded: string
  net: string
}

export interface Reconciliation {
  id: string
  business_date: string
  expected_cash: string
  counted_cash: string
  variance: string
  note: string | null
  recorded_at: string
}

export interface CollectionSummary {
  business_date: string
  timezone: string
  invoices_issued: number
  membership_invoices: number
  invoices_cancelled: number
  invoiced_total: string
  discount_total: string
  tax_total: string
  membership_fees: string
  outstanding_from_day: string
  methods: MethodTotals[]
  received_total: string
  refunded_total: string
  net_total: string
  reconciliation: Reconciliation | null
}

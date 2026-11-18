/** Shapes returned by the inventory API (kept in step with backend/app/schemas/inventory.py). Quantities are decimal strings. */

export type BaseUnit = 'g' | 'ml' | 'piece' | 'kit'
export type EntryUnit = 'g' | 'kg' | 'ml' | 'l' | 'piece' | 'kit'
export type DirectType = 'opening' | 'outward' | 'wastage' | 'damage' | 'expiry_writeoff' | 'adjustment'
export type Trigger = 'appointment_completed' | 'invoice_issued' | 'manual_only'
export type PostingRule = 'manual' | 'on_invoice' | 'on_full_payment'

export interface InventorySettings {
  consumption_trigger: Trigger | null
  effective_consumption_trigger: Trigger
  consumption_trigger_is_default: boolean
  retail_stock_posting: PostingRule | null
  overuse_tolerance_percent: string | null
  expiry_alert_days: number | null
  kits_may_be_partial: boolean | null
}

export interface Level {
  branch_id: string | null
  product_id: string
  product_name: string
  brand: string | null
  kind: 'consumable' | 'retail'
  base_unit: BaseUnit
  category: string | null
  quantity: string
  min_stock: string | null
  is_available: boolean
  is_negative: boolean
  is_low: boolean
  tracks_expiry: boolean
  expired_quantity: string
}

export interface Batch {
  id: string
  branch_id: string
  product_id: string
  product_name: string
  batch_code: string | null
  expiry_date: string | null
  remaining: string
  base_unit: BaseUnit
  status: 'no_expiry' | 'ok' | 'expiring_soon' | 'expired'
  days_to_expiry: number | null
}

export interface Movement {
  id: string
  branch_id: string
  product_id: string
  batch_id: string | null
  movement_type: string
  quantity: string
  unit: BaseUnit
  entered_quantity: string
  entered_unit: EntryUnit
  reason: string | null
  reference_type: string | null
  reference_id: string | null
  reverses_movement_id: string | null
  actor_name: string | null
  occurred_at: string
  product_name: string | null
  reversed: boolean
}

export interface Profile {
  product_id: string
  category: string | null
  tracks_expiry: boolean
  default_supplier_id: string | null
  retail_price: string | null
  notes: string | null
}

export interface ProductStock {
  product_id: string
  name: string
  brand: string | null
  kind: string
  base_unit: BaseUnit
  status: string
  sku: string | null
  barcode: string | null
  profile: Profile | null
  levels: Level[]
  batches: Batch[]
}

export interface DashboardBranch {
  branch_id: string
  branch_name: string
  products_with_stock: number
  low_stock: number
  negative_stock: number
  expired_batches: number
  total_products_tracked: number
}

export interface Dashboard {
  branch_id: string | null
  products_tracked: number
  products_with_stock: number
  low_stock: Level[]
  negative_stock: Level[]
  expired_batches: Batch[]
  expiring_soon: Batch[]
  recent_movements: Movement[]
  consumption_last_30_days: {
    product_id: string
    product_name: string
    quantity: string
    unit: string
    movements: number
  }[]
  receipts_last_30_days: { receipts: number; lines: number }
  pending_retail_postings: number
  branches: DashboardBranch[]
  low_stock_threshold_note: string
}

export interface Supplier {
  id: string
  name: string
  contact_name: string | null
  phone: string | null
  email: string | null
  address: string | null
  notes: string | null
  status: 'active' | 'inactive'
}

export interface LineInput {
  product_id: string
  quantity: string
  unit: EntryUnit
  batch?: { batch_code?: string; expiry_date?: string }
  batch_id?: string
  unit_cost?: string
}

export interface StockEntryInput {
  movement_type: DirectType
  direction?: 'increase' | 'decrease'
  reason?: string
  occurred_on?: string
  lines: {
    product_id: string
    quantity: string
    unit: EntryUnit
    batch_id?: string
    batch?: { batch_code?: string; expiry_date?: string }
  }[]
}

export interface PoLine {
  id: string
  product_id: string
  product_name: string
  ordered_quantity: string
  unit: string
  base_quantity: string
  base_unit: string
  unit_cost: string | null
  received_base_quantity: string
  outstanding_base_quantity: string
}

export interface PurchaseOrder {
  id: string
  branch_id: string
  supplier_id: string
  supplier_name: string | null
  reference: string | null
  status: 'draft' | 'ordered' | 'cancelled'
  fulfilment: 'none' | 'partial' | 'complete' | 'over'
  ordered_on: string | null
  expected_on: string | null
  notes: string | null
  created_at: string
  cancel_reason: string | null
  lines: PoLine[]
}

export interface Receipt {
  id: string
  branch_id: string
  purchase_order_id: string | null
  reference: string | null
  received_on: string
  created_at: string
  lines: { id: string; product_name: string; quantity: string; unit: string; base_quantity: string }[]
}

export interface TransferLine {
  id: string
  product_id: string
  product_name: string
  base_unit: BaseUnit
  quantity: string
  dispatched_quantity: string | null
  received_quantity: string | null
  shortfall: string | null
  in_transit: string
}

export interface Transfer {
  id: string
  from_branch_id: string
  to_branch_id: string
  from_branch_name: string | null
  to_branch_name: string | null
  status: 'requested' | 'dispatched' | 'received' | 'cancelled'
  notes: string | null
  requested_at: string
  has_discrepancy: boolean
  lines: TransferLine[]
}

export interface PendingItem {
  appointment_service_id: string | null
  invoice_line_id: string | null
  service_name: string
  variant_label: string | null
  service_date: string
  staff_name: string | null
  reference: string
  has_approved_mapping: boolean
}

export interface Component {
  mapping_id: string
  component_name: string
  quantity_mode: 'fixed' | 'range' | 'actual'
  quantity: string | null
  quantity_min: string | null
  quantity_max: string | null
  unit: string | null
  needs_entry: boolean
  source_text: string | null
  options: { product_id: string; name: string; brand: string | null; base_unit: BaseUnit; stock: string }[]
}

export interface ConsumptionPreview {
  service_name: string
  variant_label: string | null
  service_date: string
  already_confirmed: boolean
  components: Component[]
  message: string | null
}

export interface Consumption {
  id: string
  service_name: string
  status: 'confirmed' | 'reversed'
  confirmed_by_name: string | null
  confirmed_at: string
  warnings: string[]
  lines: { id: string; product_name: string; quantity: string; unit: string; quantity_source: string }[]
}

export interface ConsumptionEntryInput {
  mapping_id: string
  product_id?: string
  quantity?: string
  unit?: EntryUnit
  skip?: boolean
  note?: string
}

export interface ImportInspect {
  filename: string
  sha256: string
  units_note: string
  sheets: {
    name: string
    rows: number
    column_letters: string[]
    sample: { row: number; cells: (string | null)[] }[]
  }[]
}

export interface ImportMapping {
  sheet?: string
  header_row: number
  name_column: string
  quantity_column: string
  unit_column?: string
  assume_product_base_unit: boolean
}

export interface ImportBatch {
  id: string
  branch_id: string
  source_filename: string
  sheet_name: string | null
  status: 'previewed' | 'approved' | 'rejected'
  summary: {
    clean: number
    excluded: number
    section_labels: number
    blank_rows: number
    excluded_by_reason: Record<string, number>
    same_file_already_approved: boolean
  }
  as_of_date: string | null
}

export interface ImportPreview {
  batch: ImportBatch
  clean_rows: {
    row: number
    name: string
    product_name: string
    quantity: string
    unit: string
    base_quantity: string
    base_unit: string
  }[]
  excluded_rows: { row: number; name: string; quantity_raw: string | null; reasons: string[]; notes: string[] }[]
}

export interface RetailProduct {
  id: string
  name: string
  brand: string | null
  base_unit: BaseUnit
  retail_price: string | null
}

export interface MovementReportRow {
  branch_id: string
  product_id: string
  product_name: string
  unit: string
  movement_type: string
  quantity: string
  movements: number
}

export interface BranchRef {
  id: string
  name: string
  branch_code: string
}

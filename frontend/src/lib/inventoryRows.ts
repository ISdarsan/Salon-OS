import type { EntryUnit } from '@/types/inventory'
import { isPositiveQuantity } from '@/lib/units'

export interface Row {
  key: string
  productId: string
  quantity: string
  unit: EntryUnit | ''
  batchCode: string
  expiry: string
  cost: string
}

let counter = 0
export const newRow = (): Row => ({
  key: `row-${(counter += 1)}`,
  productId: '',
  quantity: '',
  unit: '',
  batchCode: '',
  expiry: '',
  cost: '',
})

export interface BuiltLine {
  product_id: string
  quantity: string
  unit: EntryUnit
  batch?: { batch_code?: string; expiry_date?: string }
  unit_cost?: string
}

/** Valid rows as API lines, or null while any row is incomplete. Never guesses a unit or a quantity. */
export function buildLines(rows: Row[], withBatch: boolean, withCost: boolean): BuiltLine[] | null {
  if (rows.length === 0) return null
  const out: BuiltLine[] = []
  for (const row of rows) {
    if (!row.productId || !row.unit || !isPositiveQuantity(row.quantity)) return null
    const line: BuiltLine = { product_id: row.productId, quantity: row.quantity.trim(), unit: row.unit }
    if (withBatch && (row.batchCode.trim() || row.expiry)) {
      line.batch = {
        ...(row.batchCode.trim() ? { batch_code: row.batchCode.trim() } : {}),
        ...(row.expiry ? { expiry_date: row.expiry } : {}),
      }
    }
    if (withCost && row.cost.trim()) line.unit_cost = row.cost.trim()
    out.push(line)
  }
  return out
}

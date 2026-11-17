import { fromPaise, toPaise } from '@/lib/decimal'
import type { Method, PaymentInput } from '@/types/billing'

export interface PaymentRow {
  id: string
  method: Method
  amount: string
  reference: string
}

export const METHODS: Method[] = ['cash', 'upi', 'card']
let counter = 0
export const newRow = (method: Method = 'cash', amount = ''): PaymentRow => ({
  id: `row-${(counter += 1)}`,
  method,
  amount,
  reference: '',
})

/** Rows with a positive amount, in the shape the API expects. */
export function toPayments(rows: readonly PaymentRow[]): PaymentInput[] {
  return rows
    .filter((row) => (toPaise(row.amount) ?? 0) > 0)
    .map((row) => ({
      method: row.method,
      amount: fromPaise(toPaise(row.amount) ?? 0),
      ...(row.reference.trim() ? { reference: row.reference.trim() } : {}),
    }))
}

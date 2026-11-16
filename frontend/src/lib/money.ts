/**
 * Money and quantity presentation. Amounts are decimal STRINGS from the API (never floats); they are only
 * converted to numbers to be formatted for display.
 */
import type { Service, ServiceVariant, Unit } from '@/types/api'

export function toNumber(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === '') return null
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

/** "₹1,500" or "₹1,500 – ₹2,500"; null when no live variant has a price yet. */
export function priceRange(
  variants: readonly Pick<ServiceVariant, 'regular_price' | 'status'>[],
  format: (amount: number) => string,
): string | null {
  const prices = variants
    .filter((variant) => variant.status !== 'archived')
    .map((variant) => toNumber(variant.regular_price))
    .filter((price): price is number => price !== null)
  if (prices.length === 0) return null
  const low = Math.min(...prices)
  const high = Math.max(...prices)
  return low === high ? format(low) : `${format(low)} – ${format(high)}`
}

/** A decimal string without trailing zeros: "20.000" -> "20", "12.500" -> "12.5". */
export function trimDecimal(value: string | null | undefined): string {
  const parsed = toNumber(value)
  return parsed === null ? '' : String(parsed)
}

export function formatQuantity(
  mode: string,
  quantity: string | null,
  low: string | null,
  high: string | null,
  unit: Unit | null,
): { kind: 'fixed' | 'range' | 'actual' | 'excluded'; text: string } {
  const suffix = unit ? ` ${unit}` : ''
  if (mode === 'fixed') return { kind: 'fixed', text: `${trimDecimal(quantity)}${suffix}` }
  if (mode === 'range') return { kind: 'range', text: `${trimDecimal(low)}–${trimDecimal(high)}${suffix}` }
  if (mode === 'actual') return { kind: 'actual', text: '' }
  return { kind: 'excluded', text: '' }
}

export function isIncomplete(service: Pick<Service, 'missing_price' | 'missing_duration'>): boolean {
  return service.missing_price || service.missing_duration
}

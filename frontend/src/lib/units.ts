import type { BaseUnit, EntryUnit } from '@/types/inventory'

/** Units a person may type for a product, by the product's base unit. Nothing converts across g / ml / piece / kit. */
export const UNIT_CHOICES: Record<BaseUnit, EntryUnit[]> = {
  g: ['g', 'kg'],
  ml: ['ml', 'l'],
  piece: ['piece'],
  kit: ['kit'],
}

/** "1000.000" -> "1000", "12.500" -> "12.5" (display only; the server keeps three decimals). */
export function qty(value: string | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
}

export function isPositiveQuantity(value: string): boolean {
  return /^\d+(\.\d{1,3})?$/.test(value.trim()) && Number(value) > 0
}

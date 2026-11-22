import { rupees } from '@/lib/decimal'
import type { ReportKind } from '@/types/reports'

const DASH = '—'

/** A value as the screen shows it. Money keeps its exact decimal text; nothing is rounded by floating point. */
export function formatValue(value: string | null | undefined, kind: ReportKind, language: string): string {
  if (value === null || value === undefined || value === '') return DASH
  switch (kind) {
    case 'money':
      return rupees(value, language)
    case 'count': {
      const n = Number(value)
      return Number.isFinite(n) ? new Intl.NumberFormat(language === 'ml' ? 'ml-IN' : 'en-IN').format(n) : value
    }
    case 'percent':
      return `${value}%`
    default:
      return value
  }
}

/** Geometry only (chart sizes): the value drawn, never the value displayed. */
export function geometry(value: string | null | undefined): number {
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}

export const NUMERIC_KINDS: readonly ReportKind[] = ['money', 'count', 'percent', 'number', 'days']

/** "12.5" -> "+12.5%"; text and an arrow, so the direction never depends on colour. */
export function formatChange(change: string | null): { text: string; arrow: string } | null {
  if (change === null) return null
  const n = Number(change)
  if (!Number.isFinite(n)) return null
  if (n === 0) return { text: '0%', arrow: '→' }
  return { text: `${n > 0 ? '+' : ''}${change}%`, arrow: n > 0 ? '↑' : '↓' }
}

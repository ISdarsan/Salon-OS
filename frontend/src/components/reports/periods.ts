import type { ReportPeriod } from '@/types/reports'

const MAX_DAYS = 731

/** Local calendar date as YYYY-MM-DD (the business date; the server reads it in each branch's own time zone). */
export function isoDate(d: Date): string {
  const month = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${month}-${day}`
}

export type Preset =
  'today' | 'last7' | 'last30' | 'last90' | 'thisMonth' | 'lastMonth' | 'thisQuarter' | 'thisYear' | 'custom'

export function presetRange(preset: Exclude<Preset, 'custom'>, now = new Date()): { from: string; to: string } {
  const y = now.getFullYear()
  const m = now.getMonth()
  const daysBack = (n: number) => new Date(y, m, now.getDate() - n)
  switch (preset) {
    case 'today':
      return { from: isoDate(now), to: isoDate(now) }
    case 'last7':
      return { from: isoDate(daysBack(6)), to: isoDate(now) }
    case 'last30':
      return { from: isoDate(daysBack(29)), to: isoDate(now) }
    case 'last90':
      return { from: isoDate(daysBack(89)), to: isoDate(now) }
    case 'thisMonth':
      return { from: isoDate(new Date(y, m, 1)), to: isoDate(now) }
    case 'lastMonth':
      return { from: isoDate(new Date(y, m - 1, 1)), to: isoDate(new Date(y, m, 0)) }
    case 'thisQuarter':
      return { from: isoDate(new Date(y, Math.floor(m / 3) * 3, 1)), to: isoDate(now) }
    case 'thisYear':
      return { from: isoDate(new Date(y, 0, 1)), to: isoDate(now) }
  }
}

export function defaultPeriod(): ReportPeriod {
  return { ...presetRange('thisMonth'), compare: false }
}

/** Period validation shared with the tests: the server enforces the same limits (at most 24 months). */
export function periodProblem(from: string, to: string): 'order' | 'long' | null {
  if (!from || !to) return null
  const days = (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1
  if (days < 1) return 'order'
  if (days > MAX_DAYS) return 'long'
  return null
}

/**
 * Exact money helpers. Amounts travel as decimal strings; for sums and comparisons they are converted to whole
 * paise (integers), never to floating-point rupees.
 */

const PATTERN = /^\d+(\.\d{1,2})?$/

/** "1500.5" -> 150050; null when the text is not a valid non-negative amount with at most two decimals. */
export function toPaise(value: string | null | undefined): number | null {
  const text = (value ?? '').trim()
  if (!PATTERN.test(text)) return null
  const [whole = '0', fraction = ''] = text.split('.')
  return Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
}

/** 150050 -> "1500.50" */
export function fromPaise(paise: number): string {
  const sign = paise < 0 ? '-' : ''
  const abs = Math.abs(Math.round(paise))
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, '0')}`
}

export function sumPaise(values: readonly (string | null | undefined)[]): number {
  return values.reduce<number>((total, value) => total + (toPaise(value) ?? 0), 0)
}

/** Display an amount string as rupees, e.g. "1500.00" -> "₹1,500.00". */
export function rupees(value: string | null | undefined, language: string): string {
  const paise = toPaise(value?.replace(/^-/, ''))
  if (paise === null) return '—'
  const negative = (value ?? '').startsWith('-')
  const formatted = new Intl.NumberFormat(language === 'ml' ? 'ml-IN' : 'en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
  }).format(paise / 100)
  return negative ? `-${formatted}` : formatted
}

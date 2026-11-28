import { useEffect, useRef, useState } from 'react'
import { formatValue } from '@/components/reports/format'
import type { ReportKind } from '@/types/reports'

const prefersReducedMotion = () =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : true

/** Decimal places in a value string ("1500.00" -> 2). The animation keeps the same precision as the real figure. */
const decimals = (text: string) => (text.split('.')[1] ?? '').length

const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3)

/**
 * A figure that glides to its new value when it changes. The FIRST value is shown as it is (no count-up from zero, so
 * a number is never briefly invented), and the last frame is always the exact server text, so animation can never
 * leave a rounding error on screen. Reduced-motion users, and non-numeric values, simply see the change.
 */
export function AnimatedValue({
  value,
  kind,
  language,
  className,
}: {
  value: string | null | undefined
  kind: ReportKind
  language: string
  className?: string
}) {
  const [shown, setShown] = useState<string | null | undefined>(value)
  const previous = useRef<string | null | undefined>(value)

  useEffect(() => {
    const from = previous.current
    previous.current = value
    const fromN = from == null || from === '' ? NaN : Number(from)
    const toN = value == null || value === '' ? NaN : Number(value)
    if (!Number.isFinite(fromN) || !Number.isFinite(toN) || fromN === toN || prefersReducedMotion()) {
      setShown(value)
      return
    }
    const places = Math.max(decimals(String(value)), kind === 'money' ? 2 : 0)
    const started = performance.now()
    const duration = 650
    let frame = 0
    const tick = (now: number) => {
      const progress = Math.min(1, (now - started) / duration)
      if (progress >= 1) {
        setShown(value)
        return
      }
      setShown((fromN + (toN - fromN) * easeOutCubic(progress)).toFixed(places))
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [value, kind])

  return <span className={className}>{formatValue(shown, kind, language)}</span>
}

import { useId, type ReactNode } from 'react'
import { formatValue, geometry } from './format'
import { useRpt } from './useRpt'
import type { ReportColumn, ReportTable } from '@/types/reports'

/**
 * Small, dependency-free SVG charts. They are static (no animation, so `prefers-reduced-motion` is respected by
 * construction), never rely on colour alone (each series has its own fill pattern, dash style and marker, values are
 * written as text), carry a <title>/<desc> with the numbers, and are always rendered together with a data table.
 */
const W = 640
const H = 280
const M = { l: 60, r: 16, t: 24, b: 64 }
const PLOT_W = W - M.l - M.r
const PLOT_H = H - M.t - M.b
const DASH = ['', '7 4', '2 4']
const SHAPES = ['circle', 'square', 'triangle'] as const
const MAX_VALUE_LABELS = 10

interface Series {
  key: string
  label: string
  column: ReportColumn
  values: number[]
  texts: string[]
}

function extract(table: ReportTable, language: string): { labels: string[]; series: Series[] } {
  const labels = table.rows.map((r) => (table.x ? (r[table.x] ?? '') : ''))
  const series = table.series
    .map((key) => table.columns.find((c) => c.key === key))
    .filter((c): c is ReportColumn => c !== undefined)
    .map((column) => ({
      key: column.key,
      label: column.label,
      column,
      values: table.rows.map((r) => geometry(r[column.key])),
      texts: table.rows.map((r) => formatValue(r[column.key], column.kind, language)),
    }))
  return { labels, series }
}

function scale(values: number[], stacked = false, stackTotals: number[] = []) {
  const max = Math.max(0, ...(stacked ? stackTotals : values))
  const min = Math.min(0, ...values)
  const top = max === min ? max + 1 : max
  const y = (v: number) => M.t + PLOT_H - ((v - min) / (top - min)) * PLOT_H
  const ticks = [0, 1, 2, 3, 4].map((i) => min + ((top - min) * i) / 4)
  return { y, ticks, zero: y(0) }
}

const compact = (n: number) =>
  new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 }).format(n)
const short = (s: string) => (s.length > 14 ? `${s.slice(0, 13)}…` : s)

function Patterns({ id }: { id: string }) {
  return (
    <defs>
      <pattern id={`${id}-p0`} width="6" height="6" patternUnits="userSpaceOnUse">
        <rect width="6" height="6" fill="currentColor" opacity="0.85" />
      </pattern>
      <pattern id={`${id}-p1`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="6" height="6" fill="white" />
        <line x1="0" y1="0" x2="0" y2="6" stroke="currentColor" strokeWidth="3" />
      </pattern>
      <pattern id={`${id}-p2`} width="6" height="6" patternUnits="userSpaceOnUse">
        <rect width="6" height="6" fill="white" />
        <circle cx="3" cy="3" r="1.6" fill="currentColor" />
      </pattern>
    </defs>
  )
}

function Axes({
  ticks,
  y,
  labels,
  count,
}: {
  ticks: number[]
  y: (v: number) => number
  labels: string[]
  count: number
}) {
  const step = PLOT_W / Math.max(count, 1)
  return (
    <g aria-hidden="true" fontSize="10" fill="currentColor">
      {ticks.map((tick, i) => (
        <g key={i}>
          <line x1={M.l} x2={W - M.r} y1={y(tick)} y2={y(tick)} stroke="currentColor" strokeOpacity="0.15" />
          <text x={M.l - 6} y={y(tick) + 3} textAnchor="end">
            {compact(tick)}
          </text>
        </g>
      ))}
      {labels.map((label, i) => (
        <text
          key={i}
          x={M.l + step * i + step / 2}
          y={H - M.b + 14}
          textAnchor={count > 6 ? 'end' : 'middle'}
          transform={count > 6 ? `rotate(-35 ${M.l + step * i + step / 2} ${H - M.b + 14})` : undefined}
        >
          {short(label)}
        </text>
      ))}
    </g>
  )
}

function Frame({
  id,
  title,
  description,
  children,
}: {
  id: string
  title: string
  description: string
  children: ReactNode
}) {
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-labelledby={`${id}-t ${id}-d`}
      className="h-auto w-full max-w-2xl text-primary"
    >
      <title id={`${id}-t`}>{title}</title>
      <desc id={`${id}-d`}>{description}</desc>
      <Patterns id={id} />
      {children}
    </svg>
  )
}

function describe(kind: string, title: string, labels: string[], series: Series[]): string {
  const parts = labels
    .slice(0, 12)
    .map((label, i) => `${label}: ${series.map((s) => `${s.label} ${s.texts[i]}`).join(', ')}`)
  return `${kind} of ${title}. ${parts.join('; ')}${labels.length > 12 ? '; …' : ''}`
}

export function Legend({ series, id }: { series: Series[]; id: string }) {
  const { t } = useRpt()
  return (
    <ul className="flex flex-wrap gap-4 text-xs" aria-label={t('reports.common.series')}>
      {series.map((s, i) => (
        <li key={s.key} className="flex items-center gap-1.5 text-primary">
          <svg width="22" height="12" aria-hidden="true">
            <Patterns id={`${id}-l${i}`} />
            <rect width="22" height="12" fill={`url(#${id}-l${i}-p${i % 3})`} stroke="currentColor" />
          </svg>
          <span className="text-foreground">{s.label}</span>
        </li>
      ))}
    </ul>
  )
}

export function BarChart({ table, language }: { table: ReportTable; language: string }) {
  const id = useId().replace(/:/g, '')
  const { labels, series } = extract(table, language)
  if (labels.length === 0 || series.length === 0) return null
  const { y, ticks, zero } = scale(series.flatMap((s) => s.values))
  const step = PLOT_W / labels.length
  const barW = (step * 0.7) / series.length
  return (
    <div className="space-y-2">
      <Frame id={id} title={table.title} description={describe('Bar chart', table.title, labels, series)}>
        <Axes ticks={ticks} y={y} labels={labels} count={labels.length} />
        {series.map((s, si) =>
          s.values.map((v, i) => {
            const x = M.l + step * i + step * 0.15 + barW * si
            const top = Math.min(y(v), zero)
            return (
              <g key={`${s.key}-${i}`}>
                <rect
                  x={x}
                  y={top}
                  width={barW}
                  height={Math.max(Math.abs(y(v) - zero), 1)}
                  fill={`url(#${id}-p${si % 3})`}
                  stroke="currentColor"
                />
                {labels.length <= MAX_VALUE_LABELS ? (
                  <text
                    x={x + barW / 2}
                    y={top - 3}
                    fontSize="9"
                    textAnchor="middle"
                    fill="currentColor"
                    aria-hidden="true"
                  >
                    {s.texts[i]}
                  </text>
                ) : null}
              </g>
            )
          }),
        )}
      </Frame>
      <Legend series={series} id={id} />
    </div>
  )
}

export function StackedBar({ table, language }: { table: ReportTable; language: string }) {
  const id = useId().replace(/:/g, '')
  const { labels, series } = extract(table, language)
  if (labels.length === 0 || series.length === 0) return null
  const totals = labels.map((_, i) => series.reduce((sum, s) => sum + Math.max(s.values[i] ?? 0, 0), 0))
  const { y, ticks } = scale(
    series.flatMap((s) => s.values),
    true,
    totals,
  )
  const step = PLOT_W / labels.length
  const barW = step * 0.6
  return (
    <div className="space-y-2">
      <Frame id={id} title={table.title} description={describe('Stacked bar chart', table.title, labels, series)}>
        <Axes ticks={ticks} y={y} labels={labels} count={labels.length} />
        {labels.map((_, i) => {
          let base = 0
          return (
            <g key={i}>
              {series.map((s, si) => {
                const v = Math.max(s.values[i] ?? 0, 0)
                const rect = (
                  <rect
                    key={s.key}
                    x={M.l + step * i + (step - barW) / 2}
                    y={y(base + v)}
                    width={barW}
                    height={Math.max(y(base) - y(base + v), v > 0 ? 1 : 0)}
                    fill={`url(#${id}-p${si % 3})`}
                    stroke="currentColor"
                  />
                )
                base += v
                return rect
              })}
            </g>
          )
        })}
      </Frame>
      <Legend series={series} id={id} />
    </div>
  )
}

function Marker({ shape, x, y }: { shape: (typeof SHAPES)[number]; x: number; y: number }) {
  if (shape === 'circle') return <circle cx={x} cy={y} r="4" fill="white" stroke="currentColor" strokeWidth="2" />
  if (shape === 'square')
    return <rect x={x - 4} y={y - 4} width="8" height="8" fill="white" stroke="currentColor" strokeWidth="2" />
  return (
    <polygon
      points={`${x},${y - 5} ${x - 5},${y + 4} ${x + 5},${y + 4}`}
      fill="white"
      stroke="currentColor"
      strokeWidth="2"
    />
  )
}

export function LineChart({ table, language }: { table: ReportTable; language: string }) {
  const id = useId().replace(/:/g, '')
  const { labels, series } = extract(table, language)
  if (labels.length === 0 || series.length === 0) return null
  const { y, ticks } = scale(series.flatMap((s) => s.values))
  const step = PLOT_W / labels.length
  const px = (i: number) => M.l + step * i + step / 2
  return (
    <div className="space-y-2">
      <Frame id={id} title={table.title} description={describe('Line chart', table.title, labels, series)}>
        <Axes ticks={ticks} y={y} labels={labels} count={labels.length} />
        {series.map((s, si) => (
          <g key={s.key}>
            <polyline
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeDasharray={DASH[si % 3]}
              points={s.values.map((v, i) => `${px(i)},${y(v)}`).join(' ')}
            />
            {s.values.map((v, i) => (
              <g key={i}>
                <Marker shape={SHAPES[si % 3] ?? 'circle'} x={px(i)} y={y(v)} />
                {labels.length <= MAX_VALUE_LABELS ? (
                  <text x={px(i)} y={y(v) - 8} fontSize="9" textAnchor="middle" fill="currentColor" aria-hidden="true">
                    {s.texts[i]}
                  </text>
                ) : null}
              </g>
            ))}
          </g>
        ))}
      </Frame>
      <Legend series={series} id={id} />
    </div>
  )
}

/** A tiny trend line with a text equivalent; used beside a headline figure. */
export function Sparkline({ values, label }: { values: number[]; label: string }) {
  const id = useId().replace(/:/g, '')
  if (values.length < 2) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max === min ? 1 : max - min
  const points = values
    .map((v, i) => `${(i / (values.length - 1)) * 118 + 1},${26 - ((v - min) / span) * 24}`)
    .join(' ')
  const text = `${label}: ${values.join(', ')}`
  return (
    <svg viewBox="0 0 120 28" width="120" height="28" role="img" aria-labelledby={`${id}-t`} className="text-primary">
      <title id={`${id}-t`}>{text}</title>
      <polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={points} />
    </svg>
  )
}

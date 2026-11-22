import { useTranslation } from 'react-i18next'
import { geometry } from '@/components/reports/format'
import { AnimatedValue } from '@/components/ui/animated-value'
import { metricOf, type TrendPoint } from '@/features/dashboard/useDashboardData'
import { rupees } from '@/lib/decimal'
import { cn } from '@/lib/utils'
import type { ReportResult } from '@/types/reports'

function shortDay(key: string, language: string): string {
  const [y, m, d] = key.split('-').map(Number)
  return new Intl.DateTimeFormat(language === 'ml' ? 'ml-IN' : 'en-IN', { day: 'numeric', month: 'short' }).format(
    new Date(y!, m! - 1, d!),
  )
}

/** Collected versus outstanding as one bar; the exact amounts are written beside it. */
export function CollectionMeter({ result }: { result: ReportResult }) {
  const { t, i18n } = useTranslation()
  const language = i18n.language
  const collected = metricOf(result, 'collected')
  const outstanding = metricOf(result, 'outstanding')
  const c = collected?.value == null ? null : geometry(collected.value)
  const o = outstanding?.value == null ? null : geometry(outstanding.value)
  const total = (c ?? 0) + (o ?? 0)
  return (
    <div className="space-y-3">
      <div
        className={cn('flex h-3 overflow-hidden rounded-full', total > 0 ? 'bg-muted' : 'hatch border border-dashed')}
        role="img"
        aria-label={`${t('dashboard.sig.collectedShare')}: ${collected?.value ?? '—'}; ${t('dashboard.sig.outstandingShare')}: ${outstanding?.value ?? '—'}`}
      >
        {total > 0 ? (
          <>
            <div className="meter-fill bg-primary" style={{ width: `${((c ?? 0) / total) * 100}%` }} />
            <div
              className="meter-fill bg-[var(--copper)]"
              style={{ width: `${((o ?? 0) / total) * 100}%`, animationDelay: '260ms' }}
            />
          </>
        ) : null}
      </div>
      <dl className="grid grid-cols-2 gap-3">
        <div className="space-y-0.5">
          <dt className="flex items-center gap-2 text-xs text-muted-foreground">
            <span aria-hidden="true" className="size-2 rounded-sm bg-primary" />
            {t('dashboard.sig.collectedShare')}
          </dt>
          <dd className="text-lg font-semibold tabular-nums">
            <AnimatedValue value={collected?.value} kind="money" language={language} />
          </dd>
        </div>
        <div className="space-y-0.5">
          <dt className="flex items-center gap-2 text-xs text-muted-foreground">
            <span aria-hidden="true" className="size-2 rounded-sm bg-[var(--copper)]" />
            {t('dashboard.sig.outstandingShare')}
          </dt>
          <dd className="text-lg font-semibold tabular-nums">
            <AnimatedValue value={outstanding?.value} kind="money" language={language} />
          </dd>
        </div>
      </dl>
    </div>
  )
}

/**
 * Six weeks of net revenue, drawn only when there is a history worth drawing. With fewer than two billed weeks it
 * becomes a plain statement and the latest figure, so a sparse salon never sees a near-empty chart. A week with no
 * figure is a hatched gap; a true zero is a flat line. They never look the same.
 */
export function RevenueTrend({ points }: { points: TrendPoint[] }) {
  const { t, i18n } = useTranslation()
  const language = i18n.language
  const known = points.filter((p): p is TrendPoint & { value: number } => p.value !== null)
  const billed = known.filter((p) => p.value > 0)
  const latestBilled = [...billed].reverse()[0]

  if (known.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('dashboard.sig.trendNone')}</p>
  }

  if (billed.length < 2) {
    return (
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl bg-sunken p-4">
        <div className="min-w-0 flex-1 basis-48 space-y-1">
          <p className="text-sm text-muted-foreground">{t('dashboard.sig.trendBuilding')}</p>
        </div>
        {latestBilled ? (
          <div className="text-right">
            <p className="text-xs text-muted-foreground">
              {t('dashboard.sig.trendLatest')} · {shortDay(latestBilled.from, language)} –{' '}
              {shortDay(latestBilled.to, language)}
            </p>
            <AnimatedValue
              value={latestBilled.exact}
              kind="money"
              language={language}
              className="text-xl font-semibold tabular-nums"
            />
          </div>
        ) : null}
      </div>
    )
  }

  const W = 320
  const H = 80
  const pad = { l: 4, r: 4, t: 8, b: 6 }
  const max = Math.max(1, ...known.map((p) => p.value))
  const x = (i: number) => pad.l + (i * (W - pad.l - pad.r)) / Math.max(1, points.length - 1)
  const y = (v: number) => pad.t + (1 - v / max) * (H - pad.t - pad.b)
  const runs: { i: number; v: number }[][] = []
  points.forEach((p, i) => {
    if (p.value === null) {
      runs.push([])
      return
    }
    if (runs.length === 0) runs.push([])
    runs[runs.length - 1]!.push({ i, v: p.value })
  })
  const line = (run: { i: number; v: number }[]) =>
    run.map((q, k) => `${k === 0 ? 'M' : 'L'}${x(q.i)},${y(q.v)}`).join(' ')
  const area = (run: { i: number; v: number }[]) =>
    `${line(run)} L${x(run[run.length - 1]!.i)},${H - pad.b} L${x(run[0]!.i)},${H - pad.b} Z`
  const last = known[known.length - 1]!
  const first = points[0]!

  return (
    <figure className="space-y-2">
      <div className="flex items-end justify-between gap-4">
        <div>
          <p className="text-xs text-muted-foreground">{t('dashboard.sig.trendLatest')}</p>
          <AnimatedValue
            value={last.exact}
            kind="money"
            language={language}
            className="text-xl font-semibold tabular-nums"
          />
        </div>
        <figcaption className="text-xs text-muted-foreground">{t('dashboard.trendTitle')}</figcaption>
      </div>
      <svg
        role="img"
        aria-label={t('dashboard.trendSummary', { count: points.length, max: rupees(String(max), language) })}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        className="reveal-x h-20 w-full overflow-visible"
      >
        <defs>
          <linearGradient id="trend-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--chart-1)" stopOpacity="0.26" />
            <stop offset="100%" stopColor="var(--chart-1)" stopOpacity="0" />
          </linearGradient>
          <pattern id="trend-gap" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="5" stroke="var(--muted-foreground)" strokeOpacity="0.45" strokeWidth="1" />
          </pattern>
        </defs>
        <line
          x1={pad.l}
          x2={W - pad.r}
          y1={H - pad.b}
          y2={H - pad.b}
          stroke="var(--border)"
          strokeWidth="1"
          vectorEffect="non-scaling-stroke"
        />
        {points.map((p, i) =>
          p.value === null ? (
            <rect
              key={p.to}
              x={x(i) - 8}
              y={pad.t + 10}
              width="16"
              height={H - pad.b - pad.t - 10}
              fill="url(#trend-gap)"
              rx="2"
            >
              <title>{`${shortDay(p.from, language)} – ${shortDay(p.to, language)}: ${t('dashboard.sig.noFigureWeek')}`}</title>
            </rect>
          ) : null,
        )}
        {runs
          .filter((r) => r.length > 1)
          .map((r, i) => (
            <path key={i} d={area(r)} fill="url(#trend-fill)" />
          ))}
        {runs
          .filter((r) => r.length > 0)
          .map((r, i) => (
            <path
              key={i}
              d={line(r)}
              fill="none"
              stroke="var(--chart-1)"
              strokeWidth="2.25"
              strokeLinecap="round"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
            />
          ))}
        {known.map((p) => {
          const i = points.indexOf(p)
          const isLast = p === last
          return (
            <circle
              key={p.to}
              cx={x(i)}
              cy={y(p.value)}
              r={isLast ? 4.5 : 3}
              fill={isLast ? 'var(--copper)' : 'var(--card)'}
              stroke="var(--chart-1)"
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            >
              <title>{`${shortDay(p.from, language)} – ${shortDay(p.to, language)}: ${rupees(p.exact, language)}`}</title>
            </circle>
          )
        })}
      </svg>
      <div className="flex justify-between text-xs text-muted-foreground tabular-nums" aria-hidden="true">
        <span>{shortDay(first.from, language)}</span>
        <span>{shortDay(points[points.length - 1]!.to, language)}</span>
      </div>
      <table className="sr-only">
        <caption>{t('dashboard.trendTitle')}</caption>
        <tbody>
          {points.map((p) => (
            <tr key={p.to}>
              <th scope="row">{`${shortDay(p.from, language)} – ${shortDay(p.to, language)}`}</th>
              <td>{p.exact === null ? t('dashboard.sig.noFigureWeek') : rupees(p.exact, language)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

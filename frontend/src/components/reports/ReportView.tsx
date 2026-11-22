import { BarChart3 } from 'lucide-react'
import { DataBoundary } from '@/components/DataBoundary'
import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { reportsApi } from '@/services/reportsService'
import type { ReportKey, ReportPeriod, ReportResult } from '@/types/reports'
import { ChartFigure } from './ChartFigure'
import { CompletenessBanner } from './CompletenessBanner'
import { MetricCard } from './MetricCard'
import { MetricInfo } from './MetricInfo'
import { ExportButtons } from './ReportParts'
import { useRpt } from './useRpt'

/** Renders any report envelope: headline figures, completeness, charts with their tables, definitions. */
export function ReportView({
  result,
  exportKey,
  period,
  branchId,
}: {
  result: ReportResult
  exportKey?: ReportKey
  period?: ReportPeriod
  branchId?: string
}) {
  const { t } = useRpt()
  const definitions = new Map(result.definitions.map((d) => [d.key, d]))
  const branches = result.branches.map((b) => b.name).join(', ')
  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">{result.title}</h2>
        <p className="text-sm text-muted-foreground">
          {t('reports.common.basis')}: {result.basis}
        </p>
        <p className="text-sm text-muted-foreground">
          {result.period.start} → {result.period.end}
          {result.period.compare_start
            ? ` (${t('reports.common.compare')}: ${result.period.compare_start} → ${result.period.compare_end ?? ''})`
            : ''}
        </p>
        {branches ? <p className="text-sm">{t('reports.common.scopeIntro', { branches })}</p> : null}
      </div>
      {result.metrics.length > 0 ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {result.metrics.map((m, i) => (
            <MetricCard
              key={`${m.key}-${i}`}
              metric={m}
              {...(definitions.get(m.key) ? { definition: definitions.get(m.key)! } : {})}
            />
          ))}
        </div>
      ) : null}
      <CompletenessBanner items={result.completeness} excluded={result.excluded_branches} />
      {result.tables.map((table) => (
        <ChartFigure key={table.key} table={table} />
      ))}
      {exportKey && period ? <ExportButtons reportKey={exportKey} period={period} branchId={branchId ?? ''} /> : null}
      <section className="space-y-2" aria-label={t('reports.common.definitions')}>
        <h3 className="text-base font-semibold">{t('reports.common.definitions')}</h3>
        <ul className="space-y-2">
          {result.definitions.map((d) => (
            <li key={d.key} className="rounded-lg border p-2">
              <div className="text-sm font-medium">{d.label}</div>
              <MetricInfo definition={d} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

/** Loads one report for a period and branch and shows it with all four states (loading, error, empty, data). */
export function ReportSection({
  reportKey,
  period,
  branchId,
}: {
  reportKey: ReportKey
  period: ReportPeriod
  branchId: string
}) {
  const { t } = useRpt()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const resource = useResource(
    (signal) => reportsApi.report(org, reportKey, period, branchId || undefined, signal),
    [org, reportKey, period.from, period.to, period.compare, branchId],
    !!org && !!period.from && !!period.to,
  )
  return (
    <DataBoundary
      resource={resource}
      isEmpty={(r) => r.metrics.length === 0 && r.tables.every((tb) => tb.rows.length === 0)}
      emptyIcon={BarChart3}
      emptyTitle={t('reports.common.noData')}
      loadFailed={t('reports.common.loadFailed')}
    >
      {(result) => <ReportView result={result} exportKey={reportKey} period={period} branchId={branchId} />}
    </DataBoundary>
  )
}

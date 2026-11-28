import { BarChart3 } from 'lucide-react'
import { DataBoundary } from '@/components/DataBoundary'
import { MetricCard } from '@/components/reports/MetricCard'
import { useRpt } from '@/components/reports/useRpt'
import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { reportsApi } from '@/services/reportsService'
import type { ReportKey, ReportPeriod } from '@/types/reports'

/** The first few figures of one report for a period, with honest loading, error and empty states. */
export function Headline({ reportKey, period }: { reportKey: ReportKey; period: ReportPeriod }) {
  const { t } = useRpt()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const resource = useResource(
    (signal) => reportsApi.report(org, reportKey, period, undefined, signal),
    [org, reportKey, period.from, period.to],
    !!org,
  )
  return (
    <DataBoundary
      resource={resource}
      isEmpty={(r) => r.metrics.length === 0}
      emptyIcon={BarChart3}
      emptyTitle={t('reports.common.noData')}
      loadFailed={t('reports.common.loadFailed')}
    >
      {(result) => (
        <div className="grid gap-3 sm:grid-cols-2">
          {result.metrics.slice(0, 4).map((m) => (
            <MetricCard key={m.key} metric={m} />
          ))}
        </div>
      )}
    </DataBoundary>
  )
}

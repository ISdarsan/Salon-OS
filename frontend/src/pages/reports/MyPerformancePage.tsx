import { BarChart3 } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader } from '@/components/inventory/ui'
import { PeriodPicker } from '@/components/reports/PeriodPicker'
import { defaultPeriod } from '@/components/reports/periods'
import { ReportView } from '@/components/reports/ReportView'
import { useRpt } from '@/components/reports/useRpt'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { ApiError } from '@/services/apiClient'
import { reportsApi } from '@/services/reportsService'
import type { ReportPeriod } from '@/types/reports'

/** The caller's own activity. The server returns counts only: no revenue, customers, other staff or pay. */
export function MyPerformancePage() {
  const { t } = useRpt()
  useDocumentTitle('reports.nav.mine')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const [period, setPeriod] = useState<ReportPeriod>(defaultPeriod)
  const resource = useResource(
    (signal) => reportsApi.mine(org, period, signal),
    [org, period.from, period.to, period.compare],
    !!org && !!period.from && !!period.to,
  )
  const noRecord = resource.error instanceof ApiError && resource.error.status === 404
  return (
    <section className="space-y-5">
      <PageHeader title={t('reports.pages.mine.title')} description={t('reports.pages.mine.description')} />
      <PeriodPicker value={period} onChange={setPeriod} />
      {noRecord ? (
        <p role="status" className="rounded-2xl border bg-card p-5 text-muted-foreground shadow-card">
          {t('reports.pages.mine.noStaffRecord')}
        </p>
      ) : (
        <DataBoundary
          resource={resource}
          isEmpty={() => false}
          emptyIcon={BarChart3}
          emptyTitle={t('reports.common.noData')}
          loadFailed={t('reports.common.loadFailed')}
        >
          {(result) => <ReportView result={result} />}
        </DataBoundary>
      )}
    </section>
  )
}

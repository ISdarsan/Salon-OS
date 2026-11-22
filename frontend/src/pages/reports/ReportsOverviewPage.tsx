import { BarChart3 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader } from '@/components/inventory/ui'
import { MetricCard } from '@/components/reports/MetricCard'
import { PeriodPicker } from '@/components/reports/PeriodPicker'
import { defaultPeriod } from '@/components/reports/periods'
import { useRpt, type RptKey } from '@/components/reports/useRpt'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { paths } from '@/routes/paths'
import { reportsApi } from '@/services/reportsService'
import type { ReportKey, ReportPeriod } from '@/types/reports'

interface Family {
  id: string
  label: RptKey
  to: string
  allowed: (can: (permission: string) => boolean) => boolean
  headline?: ReportKey
}

const FAMILIES: readonly Family[] = [
  {
    id: 'financial',
    label: 'reports.nav.financial',
    to: paths.reportsFinancial,
    allowed: (c) => c(Perm.REPORT_FINANCIAL),
    headline: 'financial-summary',
  },
  {
    id: 'appointments',
    label: 'reports.nav.appointments',
    to: paths.reportsAppointments,
    allowed: (c) => c(Perm.REPORT_OPERATIONS),
    headline: 'appointments-summary',
  },
  {
    id: 'customers',
    label: 'reports.nav.customers',
    to: paths.reportsCustomers,
    allowed: (c) => c(Perm.REPORT_OPERATIONS),
  },
  {
    id: 'inventory',
    label: 'reports.nav.inventory',
    to: paths.reportsInventory,
    allowed: (c) => c(Perm.INVENTORY_REPORT),
    headline: 'inventory-summary',
  },
  { id: 'staff', label: 'reports.nav.staff', to: paths.reportsStaff, allowed: (c) => c(Perm.REPORT_STAFF) },
  {
    id: 'experience',
    label: 'reports.nav.experience',
    to: paths.reportsExperience,
    allowed: (c) => c(Perm.REVIEW_READ) && c(Perm.COMPLAINT_READ),
    headline: 'experience-summary',
  },
  { id: 'mine', label: 'reports.nav.mine', to: paths.reportsMine, allowed: (c) => c(Perm.REPORT_READ_OWN) },
  { id: 'insights', label: 'reports.nav.insights', to: paths.reportsInsights, allowed: (c) => c(Perm.REPORT_INSIGHTS) },
]

function Headline({ reportKey, period }: { reportKey: ReportKey; period: ReportPeriod }) {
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

/** The reports this person may open, with the headline figures of the main ones. Nothing here is hard-coded data. */
export function ReportsOverviewPage() {
  const { t } = useRpt()
  useDocumentTitle('reports.nav.overview')
  const { canAnywhere } = usePermissions()
  const [period, setPeriod] = useState<ReportPeriod>(defaultPeriod)
  const families = FAMILIES.filter((f) => f.allowed(canAnywhere))
  return (
    <section className="space-y-5">
      <PageHeader title={t('reports.overview.title')} description={t('reports.overview.description')} />
      {families.length === 0 ? (
        <p role="status" className="text-muted-foreground">
          {t('reports.overview.noAccess')}
        </p>
      ) : (
        <>
          <PeriodPicker value={period} onChange={setPeriod} />
          <div className="space-y-6">
            {families.map((f) => (
              <section key={f.id} aria-labelledby={`fam-${f.id}`} className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 id={`fam-${f.id}`} className="text-lg font-semibold">
                    {t(f.label)}
                  </h2>
                  <Link className="text-sm underline-offset-2 hover:underline" to={f.to}>
                    {t('reports.overview.open')}: {t(f.label)}
                  </Link>
                </div>
                {f.headline ? <Headline reportKey={f.headline} period={period} /> : null}
              </section>
            ))}
          </div>
        </>
      )}
    </section>
  )
}

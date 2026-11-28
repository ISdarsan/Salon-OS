import {
  ArrowUpRight,
  BarChart3,
  CalendarCheck,
  Boxes,
  HeartHandshake,
  IndianRupee,
  UsersRound,
  Users,
  type LucideIcon,
} from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/inventory/ui'
import { PeriodPicker } from '@/components/reports/PeriodPicker'
import { defaultPeriod } from '@/components/reports/periods'
import { FAMILIES } from '@/components/reports/families'
import { Headline } from '@/components/reports/Headline'
import { useRpt } from '@/components/reports/useRpt'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import type { ReportPeriod } from '@/types/reports'

const ICONS: Record<string, LucideIcon> = {
  financial: IndianRupee,
  appointments: CalendarCheck,
  customers: Users,
  inventory: Boxes,
  staff: UsersRound,
  experience: HeartHandshake,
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
          <div className="grid items-start gap-4 xl:grid-cols-2">
            {families.map((f, index) => {
              const Icon = ICONS[f.id] ?? BarChart3
              return (
                <section
                  key={f.id}
                  aria-labelledby={`fam-${f.id}`}
                  className="reveal space-y-3 rounded-2xl border bg-card p-5 shadow-card"
                  style={{ ['--i' as string]: Math.min(index, 8) }}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 id={`fam-${f.id}`} className="flex items-center gap-2.5 text-lg font-semibold">
                      <span className="grid size-9 place-items-center rounded-xl bg-primary/12 text-primary">
                        <Icon className="size-4.5" aria-hidden="true" />
                      </span>
                      {t(f.label)}
                    </h2>
                    <Link
                      className="press inline-flex items-center gap-1 rounded-lg px-2 py-1 text-sm font-medium text-primary underline-offset-2 hover:bg-primary/8 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      to={f.to}
                    >
                      {t('reports.overview.open')}: {t(f.label)}
                      <ArrowUpRight className="size-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                  {f.headline ? <Headline reportKey={f.headline} period={period} /> : null}
                </section>
              )
            })}
          </div>
        </>
      )}
    </section>
  )
}

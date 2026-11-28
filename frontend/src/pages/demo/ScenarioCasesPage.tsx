import { ArrowUpRight, Workflow } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { Badge } from '@/components/ui/badge'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { casesApi } from '@/services/demoService'

export const casePath = (id: string) => `/cases/${id}`
export const SCENARIOS = ['S1', 'S2', 'S3', 'S4', 'S5'] as const

export function CaseStateBadge({ status }: { status: string }) {
  const { t } = useTranslation()
  return (
    <Badge variant={status === 'ready' ? 'default' : status === 'failed' ? 'outline' : 'secondary'}>
      {t(`demo.cases.state.${status}`, { defaultValue: status })}
    </Badge>
  )
}

/** The cases the system noticed on its own, newest first. */
export function ScenarioCasesPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('demo.nav.cases')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const [scenario, setScenario] = useState('')
  const cases = useResource(
    (signal) =>
      casesApi.list(
        org,
        {
          ...(selectedBranchId ? { branchId: selectedBranchId } : {}),
          ...(scenario ? { scenario } : {}),
        },
        signal,
      ),
    [org, selectedBranchId, scenario],
    !!org,
  )
  return (
    <section className="space-y-5">
      <PageHeader title={t('demo.cases.title')} description={t('demo.cases.description')} />
      <div className="reveal relative overflow-hidden rounded-3xl border bg-card px-5 py-4 shadow-card md:px-6">
        <div aria-hidden="true" className="absolute top-0 right-0 h-24 w-40 rounded-bl-[100px] bg-[var(--copper)]/7" />
        <div className="relative flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-medium tracking-[0.16em] text-muted-foreground uppercase">Salon operations</p>
            <p className="mt-1 max-w-xl text-sm text-muted-foreground">{t('demo.cases.description')}</p>
          </div>
          <div className="w-full max-w-xs">
            <SelectField label={t('demo.cases.filter')} value={scenario} onChange={(e) => setScenario(e.target.value)}>
              <option value="">{t('demo.cases.all')}</option>
              {SCENARIOS.map((s) => (
                <option key={s} value={s}>
                  {t(`demo.cases.names.${s}`)}
                </option>
              ))}
            </SelectField>
          </div>
        </div>
      </div>
      <DataBoundary
        resource={cases}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={Workflow}
        emptyTitle={t('demo.cases.empty')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(rows) => (
          <ul className="grid gap-3 lg:grid-cols-2">
            {rows.map((c) => (
              <li
                key={c.id}
                className="reveal lift group relative min-w-0 overflow-hidden rounded-2xl border bg-card p-5 shadow-card"
                style={{ ['--i' as string]: rows.indexOf(c) % 6 }}
              >
                <div aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-[var(--copper)]/60" />
                <div className="flex h-full min-w-0 flex-col justify-between gap-5">
                  <div className="min-w-0">
                    <div className="mb-3 flex items-center justify-between gap-3">
                      <span className="text-xs font-semibold tracking-[0.12em] text-[var(--copper)] uppercase">
                        {c.scenario}
                      </span>
                      <CaseStateBadge status={c.status} />
                    </div>
                    <p className="hero-title text-xl leading-tight">{c.title}</p>
                    <p className="mt-2 text-sm text-muted-foreground">
                      {t(`demo.cases.names.${c.scenario}`, { defaultValue: c.scenario })}
                    </p>
                  </div>
                  <div className="flex items-end justify-between gap-3 border-t pt-3">
                    <p className="text-xs text-muted-foreground">
                      {t('demo.cases.detected')} {new Date(c.detected_at).toLocaleString(i18n.language)}
                    </p>
                    <Link
                      className="press inline-flex min-h-10 items-center gap-1.5 rounded-lg border bg-background px-3 text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      to={casePath(c.id)}
                    >
                      {t('demo.cases.open')}
                      <ArrowUpRight className="size-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
    </section>
  )
}

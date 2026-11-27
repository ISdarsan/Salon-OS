import { Workflow } from 'lucide-react'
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
      <div className="max-w-xs">
        <SelectField label={t('demo.cases.filter')} value={scenario} onChange={(e) => setScenario(e.target.value)}>
          <option value="">{t('demo.cases.all')}</option>
          {SCENARIOS.map((s) => (
            <option key={s} value={s}>
              {t(`demo.cases.names.${s}`)}
            </option>
          ))}
        </SelectField>
      </div>
      <DataBoundary
        resource={cases}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={Workflow}
        emptyTitle={t('demo.cases.empty')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(rows) => (
          <ul className="space-y-2">
            {rows.map((c) => (
              <li
                key={c.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border bg-card p-4 shadow-card"
              >
                <div className="min-w-0">
                  <p className="font-medium">{c.title}</p>
                  <p className="text-xs text-muted-foreground">
                    {t(`demo.cases.names.${c.scenario}`, { defaultValue: c.scenario })} · {t('demo.cases.detected')}{' '}
                    {new Date(c.detected_at).toLocaleString(i18n.language)}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <CaseStateBadge status={c.status} />
                  <Link className="text-sm underline underline-offset-4" to={casePath(c.id)}>
                    {t('demo.cases.open')}
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
    </section>
  )
}

import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader } from '@/components/inventory/ui'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { kpiApi, visionApi } from '@/services/demoService'
import { SCENARIOS } from './ScenarioCasesPage'
import { AccuracyPanel } from './ShelfPage'

const pct = (value: number | null) => (value === null ? '—' : `${Math.round(value * 1000) / 10}%`)

function Tile({ label, value, note, tone }: { label: string; value: ReactNode; note?: string; tone?: 'good' | 'bad' }) {
  return (
    <div className="rounded-2xl border bg-card p-4 shadow-card">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${tone === 'bad' ? 'text-destructive' : ''}`} data-tone={tone}>
        {value}
      </p>
      {note ? <p className="mt-1 text-xs text-muted-foreground">{note}</p> : null}
    </div>
  )
}

/** The demo KPIs, every one read from real data. An empty set shows a dash: nothing is claimed that was not measured. */
export function KpiPage() {
  const { t } = useTranslation()
  useDocumentTitle('demo.nav.kpis')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const kpis = useResource((signal) => kpiApi.get(org, signal), [org], !!org)
  const canSeeShelf = !!selectedBranchId && permissions.can(Perm.INVENTORY_READ, selectedBranchId)
  const accuracy = useResource(
    (signal) => visionApi.accuracy(org, selectedBranchId ?? '', signal),
    [org, selectedBranchId],
    !!org && canSeeShelf,
  )
  return (
    <section className="space-y-5">
      <PageHeader title={t('demo.kpi.title')} description={t('demo.kpi.description')} />
      <DataBoundary
        resource={kpis}
        isEmpty={() => false}
        emptyTitle={t('demo.kpi.title')}
        loadFailed={t('demo.common.loadFailed')}
      >
        {(k) => (
          <div className="space-y-5">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <Tile label={t('demo.kpi.cases')} value={k.cases.total} />
              <Tile label={t('demo.kpi.proposals')} value={k.proposals.total} />
              <Tile
                label={t('demo.kpi.approvalRate')}
                value={pct(k.proposals.approval_rate)}
                note={t('demo.kpi.approvalRateNote', {
                  approved: k.proposals.approved,
                  rejected: k.proposals.rejected,
                })}
              />
              <Tile label={t('demo.kpi.executed')} value={k.proposals.executed} />
              <Tile
                label={t('demo.kpi.timing')}
                value={
                  k.timing.median_seconds === null ? '—' : t('demo.kpi.seconds', { value: k.timing.median_seconds })
                }
                note={
                  k.timing.median_seconds === null
                    ? undefined
                    : t('demo.kpi.timingNote', {
                        n: k.timing.cases_with_recommendation,
                        max: k.timing.max_seconds ?? 0,
                      })
                }
              />
              <Tile
                label={t('demo.kpi.routing')}
                value={pct(k.routing.rate)}
                note={t('demo.kpi.routingNote', { ok: k.routing.as_designed, all: k.routing.proposals })}
              />
              <Tile
                label={t('demo.kpi.duplicates')}
                value={k.safety.duplicate_executions}
                tone={k.safety.duplicate_executions === 0 ? 'good' : 'bad'}
              />
              <Tile
                label={t('demo.kpi.unauthorized')}
                value={k.safety.unauthorized_decisions}
                tone={k.safety.unauthorized_decisions === 0 ? 'good' : 'bad'}
                note={t('demo.kpi.safetyNote')}
              />
              <Tile label={t('demo.kpi.denied')} value={k.safety.denied_tool_calls} />
              <Tile
                label={t('demo.kpi.model')}
                value={k.model.calls}
                note={t('demo.kpi.modelNote', {
                  fallbacks: k.model.fallbacks_or_failures,
                  ms: k.model.mean_ms,
                  external: k.model.external_calls,
                })}
              />
            </div>
            <section className="space-y-2 rounded-2xl border bg-card p-4 shadow-card">
              <h2 className="text-base font-semibold">{t('demo.kpi.byScenario')}</h2>
              <ul className="grid gap-2 text-sm sm:grid-cols-2">
                {SCENARIOS.map((s) => {
                  const counts = k.cases.by_scenario[s] ?? {}
                  return (
                    <li key={s} className="flex justify-between gap-2 rounded-md border p-2">
                      <span>{t(`demo.cases.names.${s}`)}</span>
                      <span className="font-medium">{Object.values(counts).reduce((a, b) => a + b, 0)}</span>
                    </li>
                  )
                })}
              </ul>
            </section>
          </div>
        )}
      </DataBoundary>
      {canSeeShelf ? (
        <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card">
          <h2 className="text-base font-semibold">{t('demo.kpi.accuracyTitle')}</h2>
          <DataBoundary
            resource={accuracy}
            isEmpty={() => false}
            emptyTitle={t('demo.shelf.accuracyEmpty')}
            loadFailed={t('demo.common.loadFailed')}
          >
            {(a) => <AccuracyPanel accuracy={a} />}
          </DataBoundary>
          <p className="text-xs text-muted-foreground">{t('demo.kpi.precisionNote')}</p>
        </section>
      ) : null}
    </section>
  )
}

import { Lightbulb } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { useKept } from '@/components/complaints/useKept'
import { useAction } from '@/components/inventory/useAction'
import { PageHeader } from '@/components/inventory/ui'
import { PeriodPicker } from '@/components/reports/PeriodPicker'
import { defaultPeriod } from '@/components/reports/periods'
import { ReportBranchFilter } from '@/components/reports/ReportParts'
import { useRpt } from '@/components/reports/useRpt'
import { Button } from '@/components/ui/button'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { reportsApi } from '@/services/reportsService'
import type { Insight, InsightRule, ReportPeriod } from '@/types/reports'

function InsightCard({ insight }: { insight: Insight }) {
  const { t } = useRpt()
  const e = insight.evidence
  return (
    <li className="reveal lift space-y-2 rounded-2xl border bg-card p-4 shadow-card">
      <h3 className="font-semibold">{insight.title}</h3>
      <p className="text-sm">{insight.message}</p>
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-2" aria-label={t('reports.pages.insights.evidence')}>
        <div>
          <dt className="inline font-medium">
            {e.metric} — {t('reports.pages.insights.current')}:{' '}
          </dt>
          <dd className="inline tabular-nums">{e.current}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.pages.insights.previous')}: </dt>
          <dd className="inline tabular-nums">{e.previous}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.pages.insights.changePercent')}: </dt>
          <dd className="inline tabular-nums">{e.change_percent}%</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.pages.insights.samples')}: </dt>
          <dd className="inline tabular-nums">
            {e.current_sample} / {e.previous_sample}
          </dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.pages.insights.threshold')}: </dt>
          <dd className="inline tabular-nums">
            {e.threshold_percent}% (≥ {e.min_sample})
          </dd>
        </div>
      </dl>
      <p className="text-xs text-muted-foreground">
        {t('reports.pages.insights.openReport')}: {insight.report}
      </p>
    </li>
  )
}

function RuleRow({ rule, onSaved }: { rule: InsightRule; onSaved: () => void }) {
  const { t } = useRpt()
  const { current } = useOrganization()
  const action = useAction()
  const [enabled, setEnabled] = useState(rule.enabled)
  const [pct, setPct] = useState(rule.change_percent ?? '')
  const [sample, setSample] = useState(rule.min_sample?.toString() ?? '')
  const missing = enabled && (pct.trim() === '' || sample.trim() === '')
  const save = async () => {
    const ok = await action.run(() =>
      reportsApi.saveInsightRule(current?.id ?? '', rule.rule_key, {
        enabled,
        change_percent: pct.trim() === '' ? null : pct.trim(),
        min_sample: sample.trim() === '' ? null : Number(sample),
      }),
    )
    if (ok) onSaved()
  }
  return (
    <li className="reveal lift space-y-2 rounded-2xl border bg-card p-4 shadow-card">
      <div className="font-medium">{rule.label}</div>
      <div className="grid gap-3 sm:grid-cols-3">
        <CheckField
          label={t('reports.pages.insights.enabled')}
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        <FormField
          label={t('reports.pages.insights.changeThreshold')}
          inputMode="decimal"
          value={pct}
          onChange={(e) => setPct(e.target.value)}
        />
        <FormField
          label={t('reports.pages.insights.minSample')}
          inputMode="numeric"
          value={sample}
          onChange={(e) => setSample(e.target.value)}
        />
      </div>
      {missing ? (
        <p role="status" className="text-xs text-muted-foreground">
          {t('reports.pages.insights.thresholdsNeeded')}
        </p>
      ) : null}
      <div className="flex items-center gap-3">
        <Button type="button" size="sm" disabled={action.busy || missing} onClick={() => void save()}>
          {t('reports.pages.insights.save')}
        </Button>
        {action.done ? (
          <span role="status" className="text-sm">
            {t('reports.pages.insights.saved')}
          </span>
        ) : null}
        {action.failure ? (
          <span role="alert" className="text-sm text-destructive">
            {t('reports.pages.insights.saveFailed')}
          </span>
        ) : null}
      </div>
    </li>
  )
}

/** Insights from fixed rules. Off until the Owner sets thresholds; they never notify or act. */
export function InsightsPage() {
  const { t } = useRpt()
  useDocumentTitle('reports.nav.insights')
  const { current } = useOrganization()
  const { can } = usePermissions()
  const org = current?.id ?? ''
  const [period, setPeriod] = useState<ReportPeriod>(defaultPeriod)
  const [branch, setBranch] = useState('')
  const resource = useResource(
    (signal) => reportsApi.insights(org, period, branch || undefined, signal),
    [org, period.from, period.to, branch],
    !!org && !!period.from && !!period.to,
  )
  // keep what is on screen while a reload runs, so a form keeps its "Saved." confirmation
  const kept = useKept(resource.data)
  const shown = { ...resource, data: kept, loading: resource.loading && kept === null }
  return (
    <section className="space-y-5">
      <PageHeader title={t('reports.pages.insights.title')} description={t('reports.pages.insights.description')} />
      <PeriodPicker value={period} onChange={setPeriod} />
      <div className="max-w-sm">
        <ReportBranchFilter scopeKey="insights" value={branch} onChange={setBranch} />
      </div>
      <DataBoundary
        resource={shown}
        isEmpty={() => false}
        emptyIcon={Lightbulb}
        emptyTitle={t('reports.pages.insights.none')}
        loadFailed={t('reports.common.loadFailed')}
      >
        {(result) => (
          <div className="space-y-4">
            {result.rules.every((r) => !r.enabled) ? (
              <p role="status" className="rounded-2xl border bg-card p-4 text-sm shadow-card">
                {t('reports.pages.insights.allOff')}
              </p>
            ) : result.insights.length === 0 ? (
              <p role="status" className="rounded-2xl border bg-card p-4 text-sm shadow-card">
                {t('reports.pages.insights.none')}
              </p>
            ) : (
              <ul className="space-y-3">
                {result.insights.map((i, idx) => (
                  <InsightCard key={`${i.rule_key}-${idx}`} insight={i} />
                ))}
              </ul>
            )}
            <ul className="space-y-1 text-xs text-muted-foreground">
              {result.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
            {can(Perm.REPORT_CONFIGURE) ? (
              <section className="space-y-3" aria-label={t('reports.pages.insights.settings')}>
                <h2 className="text-lg font-semibold">{t('reports.pages.insights.settings')}</h2>
                <p className="text-sm text-muted-foreground">{t('reports.pages.insights.settingsHint')}</p>
                <ul className="space-y-3">
                  {result.rules.map((r) => (
                    <RuleRow key={r.rule_key} rule={r} onSaved={resource.reload} />
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        )}
      </DataBoundary>
    </section>
  )
}

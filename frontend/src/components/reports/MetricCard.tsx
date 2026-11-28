import { useId } from 'react'
import { Badge } from '@/components/ui/badge'
import { formatChange, formatValue } from './format'
import { MetricInfo } from './MetricInfo'
import { useRpt } from './useRpt'
import type { MetricDefinition, ReportMetric } from '@/types/reports'

/** One headline figure: its value, the basis it is measured on, an estimate flag and how it is calculated. */
export function MetricCard({ metric, definition }: { metric: ReportMetric; definition?: MetricDefinition }) {
  const { t, language } = useRpt()
  const id = useId()
  const change = formatChange(metric.change)
  return (
    <div
      role="group"
      aria-labelledby={id}
      className="space-y-1.5 rounded-xl border bg-card p-4 shadow-card transition-shadow duration-200 hover:shadow-raised"
    >
      <div id={id} className="text-sm text-muted-foreground">
        {metric.label}
      </div>
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="text-2xl font-semibold tracking-tight tabular-nums">
          {formatValue(metric.value, metric.kind, language)}
        </span>
        {metric.estimate ? <Badge variant="outline">{t('reports.common.estimate')}</Badge> : null}
      </div>
      {metric.basis ? (
        <div className="text-xs text-muted-foreground">
          {t('reports.common.basis')}: {metric.basis}
        </div>
      ) : null}
      {change ? (
        <div className="text-xs">
          <span aria-hidden="true">{change.arrow} </span>
          {t('reports.common.change')}: {change.text}
        </div>
      ) : null}
      {metric.note ? <div className="text-xs text-muted-foreground">{metric.note}</div> : null}
      {definition ? <MetricInfo definition={definition} /> : null}
    </div>
  )
}

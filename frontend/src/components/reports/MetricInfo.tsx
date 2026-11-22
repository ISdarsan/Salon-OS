import { useRpt } from './useRpt'
import type { MetricDefinition } from '@/types/reports'

/** How one figure is calculated: formula, source of truth, date rule, branch rule and limitations. */
export function MetricInfo({ definition }: { definition: MetricDefinition }) {
  const { t } = useRpt()
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground underline-offset-2 hover:underline">
        {t('reports.common.definition')}
      </summary>
      <dl className="mt-2 space-y-1">
        <div>
          <dt className="inline font-medium">{t('reports.common.formula')}: </dt>
          <dd className="inline">{definition.formula}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.common.source')}: </dt>
          <dd className="inline">{definition.source}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.common.dateRule')}: </dt>
          <dd className="inline">{definition.date_rule}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.common.branchRule')}: </dt>
          <dd className="inline">{definition.branch_rule}</dd>
        </div>
        <div>
          <dt className="inline font-medium">{t('reports.common.limitations')}: </dt>
          <dd className="inline">{definition.limitations}</dd>
        </div>
      </dl>
    </details>
  )
}

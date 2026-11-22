import { Download } from 'lucide-react'
import { useAction } from '@/components/inventory/useAction'
import { SelectField } from '@/components/forms/SelectField'
import { Button } from '@/components/ui/button'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { downloadReport, reportsApi } from '@/services/reportsService'
import type { ReportKey, ReportPeriod } from '@/types/reports'
import { useRpt } from './useRpt'

/** Branch filter limited to the branches this report can cover for the caller (the server decides; "" = all of them). */
export function ReportBranchFilter({
  scopeKey,
  value,
  onChange,
}: {
  scopeKey: string
  value: string
  onChange: (value: string) => void
}) {
  const { t } = useRpt()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const scope = useResource((signal) => reportsApi.scope(org, scopeKey, signal), [org, scopeKey], !!org)
  const branches = scope.data?.branches ?? []
  return (
    <SelectField label={t('reports.common.branch')} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t('reports.common.allBranches')}</option>
      {branches.map((b) => (
        <option key={b.id} value={b.id}>
          {b.name}
        </option>
      ))}
    </SelectField>
  )
}

/** CSV and PDF of exactly what the screen shows; shown only to people who hold the export permission. */
export function ExportButtons({
  reportKey,
  period,
  branchId,
}: {
  reportKey: ReportKey
  period: ReportPeriod
  branchId: string
}) {
  const { t } = useRpt()
  const { current } = useOrganization()
  const { canAnywhere } = usePermissions()
  const action = useAction()
  if (!current || !canAnywhere(Perm.REPORT_EXPORT)) return null
  const run = (kind: 'csv' | 'pdf') =>
    void action.run(() => downloadReport(current.id, reportKey, kind, period, branchId || undefined))
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" disabled={action.busy} onClick={() => run('csv')}>
          <Download aria-hidden="true" /> {t('reports.export.csv')}
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={action.busy} onClick={() => run('pdf')}>
          <Download aria-hidden="true" /> {t('reports.export.pdf')}
        </Button>
      </div>
      {action.busy ? (
        <p role="status" className="text-xs">
          {t('reports.export.working')}
        </p>
      ) : null}
      {action.failure ? (
        <p role="alert" className="text-xs text-destructive">
          {t('reports.export.failed')}
        </p>
      ) : null}
      <p className="text-xs text-muted-foreground">{t('reports.export.note')}</p>
    </div>
  )
}

import { FilterBar } from '@/components/ui/surface'
import { Wallet } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { BranchFilter, CardList, CardRow, Money, StateBadge } from '@/components/finance/shared'
import { thisMonth } from '@/components/finance/values'
import { useFin, type FinKey } from '@/components/finance/useFin'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { financeApi } from '@/services/financeService'
import { useNavigate } from 'react-router-dom'

const STATES = ['DRAFT', 'REVIEWED', 'APPROVED', 'FINALIZED', 'PARTIALLY_PAID', 'PAID'] as const

/** Payroll runs (one per branch and month) and the button that calculates a draft. */
export function PayrollPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.payroll')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const navigate = useNavigate()
  const [branch, setBranch] = useState(selectedBranchId ?? '')
  const [period, setPeriod] = useState('')
  const [status, setStatus] = useState('')
  const [generatePeriod, setGeneratePeriod] = useState(thisMonth())
  const runs = useResource(
    (signal) => financeApi.runs(org, { branch_id: branch, period, status }, signal),
    [org, branch, period, status],
    !!org,
  )
  const generate = useAction()
  const canGenerate = !!selectedBranchId && permissions.can(Perm.PAYROLL_GENERATE, selectedBranchId)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!selectedBranchId) return
    void generate.run(async () => {
      const run = await financeApi.generate(org, selectedBranchId, generatePeriod)
      navigate(`/payroll/runs/${run.id}`)
    })
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.payroll.title')} description={t('finance.payroll.description')} />
      {permissions.canAnywhere(Perm.PAYROLL_GENERATE) ? (
        <form
          onSubmit={submit}
          className="grid max-w-xl gap-3 rounded-2xl border bg-card p-5 shadow-card sm:grid-cols-[1fr_auto] sm:items-end"
        >
          {selectedBranchId ? (
            <FormField
              label={t('finance.payroll.period')}
              type="month"
              value={generatePeriod}
              onChange={(e) => setGeneratePeriod(e.target.value)}
              required
            />
          ) : (
            <p className="text-sm text-muted-foreground">{t('finance.common.chooseBranch')}</p>
          )}
          <Button type="submit" disabled={!canGenerate || generate.busy || !generatePeriod}>
            {generate.busy ? t('finance.common.working') : t('finance.payroll.generate')}
          </Button>
          <div className="sm:col-span-2">
            <FormError error={generate.failure} />
          </div>
        </form>
      ) : null}
      <FilterBar className="">
        <BranchFilter value={branch} onChange={setBranch} />
        <FormField
          label={t('finance.common.month')}
          type="month"
          value={period}
          onChange={(e) => setPeriod(e.target.value)}
        />
        <SelectField label={t('finance.common.status')} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">—</option>
          {STATES.map((s) => (
            <option key={s} value={s}>
              {t(`finance.state.${s}` as FinKey)}
            </option>
          ))}
        </SelectField>
      </FilterBar>
      <DataBoundary
        resource={runs}
        isEmpty={(list) => list.length === 0}
        emptyIcon={Wallet}
        emptyTitle={t('finance.payroll.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(list) => (
          <CardList>
            {list.map((run) => (
              <CardRow key={run.id}>
                <div className="min-w-0 flex-1 basis-56">
                  <div className="font-medium">
                    {run.branch_name} · {run.period_start.slice(0, 7)}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {run.employee_count} {t('finance.payroll.employees')}
                    {run.processing_date ? ` · ${t('finance.payroll.processingDate')} ${run.processing_date}` : ''}
                  </div>
                  {run.status === 'FINALIZED' || run.status === 'PARTIALLY_PAID' || run.status === 'PAID' ? (
                    <div className="text-xs text-muted-foreground">
                      {t('finance.payroll.paid')} <Money value={run.paid_total} /> · {t('finance.payroll.outstanding')}{' '}
                      <Money value={run.outstanding_total} />
                    </div>
                  ) : null}
                </div>
                <div className="flex items-center gap-3">
                  <Money value={run.net_total} />
                  <StateBadge state={run.status} />
                  <Button
                    size="sm"
                    variant="outline"
                    nativeButton={false}
                    render={<Link to={`/payroll/runs/${run.id}`} />}
                  >
                    {t('finance.payroll.open')}
                  </Button>
                </div>
              </CardRow>
            ))}
          </CardList>
        )}
      </DataBoundary>
    </section>
  )
}

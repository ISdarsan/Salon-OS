import { FilterBar } from '@/components/ui/surface'
import { BarChart3 } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormField } from '@/components/forms/FormField'
import { PageHeader } from '@/components/inventory/ui'
import { BranchFilter, CardList, CardRow, Figure, Money } from '@/components/finance/shared'
import { thisMonth } from '@/components/finance/values'
import { useFin, type FinKey } from '@/components/finance/useFin'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { financeApi } from '@/services/financeService'

/** Owner, manager and accountant dashboard. The server limits every figure to what the caller may see. */
export function FinanceDashboardPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.dashboard')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const { selectedBranchId } = useBranch()
  const [month, setMonth] = useState(thisMonth())
  const [branch, setBranch] = useState(selectedBranchId ?? '')
  const summary = useResource(
    (signal) => financeApi.summary(org, { month, ...(branch ? { branch_id: branch } : {}) }, signal),
    [org, month, branch],
    !!org && !!month,
  )
  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.dashboard.title')} description={t('finance.dashboard.description')} />
      <FilterBar className="md:grid-cols-2" label={t('finance.dashboard.title')}>
        <FormField
          label={t('finance.common.month')}
          type="month"
          value={month}
          onChange={(e) => setMonth(e.target.value)}
        />
        <BranchFilter value={branch} onChange={setBranch} />
      </FilterBar>
      <DataBoundary
        resource={summary}
        isEmpty={() => false}
        emptyIcon={BarChart3}
        emptyTitle={t('finance.dashboard.noData')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(s) => (
          <>
            <div className="space-y-5">
              {s.expenses ? (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Figure label={t('finance.dashboard.monthlyExpenses')}>
                    <Money value={s.expenses.total} />
                  </Figure>
                  <Figure label={t('finance.dashboard.pendingApproval')}>
                    <Money value={s.expenses.pending_approval} />{' '}
                    <span className="text-sm font-normal text-muted-foreground">
                      ({s.expenses.pending_approval_count})
                    </span>
                  </Figure>
                  <Figure label={t('finance.dashboard.awaitingPayment')}>
                    <Money value={s.expenses.awaiting_payment} />
                  </Figure>
                  <Figure label={t('finance.dashboard.paidExpenses')}>
                    <Money value={s.expenses.paid} />
                  </Figure>
                </div>
              ) : null}
              {s.payroll ? (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Figure label={t('finance.dashboard.payrollCost')}>
                    <Money value={s.payroll.net_total} />
                  </Figure>
                  <Figure label={t('finance.dashboard.payrollPaid')}>
                    <Money value={s.payroll.paid_total} />
                  </Figure>
                  <Figure label={t('finance.dashboard.payrollOutstanding')}>
                    <Money value={s.payroll.outstanding_total} />
                  </Figure>
                </div>
              ) : null}
              {s.advances ? (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Figure label={t('finance.dashboard.advancesOutstanding')}>
                    <Money value={s.advances.outstanding} />
                  </Figure>
                  <Figure label={t('finance.dashboard.pendingAdvances')}>{s.advances.pending_requests}</Figure>
                </div>
              ) : null}
            </div>
            {s.payroll ? (
              <p className="text-sm text-muted-foreground">
                {t('finance.dashboard.payrollStatus')}:{' '}
                {Object.entries(s.payroll.by_status)
                  .filter(([, count]) => count > 0)
                  .map(([state, count]) => `${t(`finance.state.${state}` as FinKey)} ${count}`)
                  .join(' · ') || '—'}
              </p>
            ) : null}
            <div className="grid gap-5 lg:grid-cols-2">
              <section className="space-y-2" aria-labelledby="fin-by-branch">
                <h2 id="fin-by-branch" className="text-base font-semibold">
                  {t('finance.dashboard.byBranch')}
                </h2>
                {s.by_branch.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{t('finance.dashboard.noData')}</p>
                ) : null}
                <CardList>
                  {s.by_branch.map((b) => (
                    <CardRow key={b.branch_id}>
                      <div className="font-medium">{b.branch_name}</div>
                      <div className="flex flex-wrap gap-3 text-sm">
                        {s.can_see.expenses ? (
                          <span>
                            {t('finance.dashboard.expenses')} <Money value={b.expenses} />
                          </span>
                        ) : null}
                        {s.can_see.payroll ? (
                          <span>
                            {t('finance.dashboard.payroll')} <Money value={b.payroll} />
                          </span>
                        ) : null}
                      </div>
                    </CardRow>
                  ))}
                </CardList>
              </section>
              {s.can_see.expenses ? (
                <section className="space-y-2" aria-labelledby="fin-by-category">
                  <h2 id="fin-by-category" className="text-base font-semibold">
                    {t('finance.dashboard.byCategory')}
                  </h2>
                  {s.by_category.length === 0 ? (
                    <p className="text-sm text-muted-foreground">{t('finance.dashboard.noData')}</p>
                  ) : null}
                  <CardList>
                    {s.by_category.map((c) => (
                      <CardRow key={c.category_id}>
                        <span>{c.category_name}</span>
                        <Money value={c.amount} />
                      </CardRow>
                    ))}
                  </CardList>
                </section>
              ) : null}
            </div>
            <section className="space-y-2" aria-labelledby="fin-trend">
              <h2 id="fin-trend" className="text-base font-semibold">
                {t('finance.dashboard.trend')}
              </h2>
              <CardList>
                {s.trend.map((p) => (
                  <CardRow key={p.month}>
                    <span>{p.month}</span>
                    <div className="flex flex-wrap gap-3 text-sm">
                      {p.expenses !== undefined ? (
                        <span>
                          {t('finance.dashboard.expenses')} <Money value={p.expenses} />
                        </span>
                      ) : null}
                      {p.payroll !== undefined ? (
                        <span>
                          {t('finance.dashboard.payroll')} <Money value={p.payroll} />
                        </span>
                      ) : null}
                    </div>
                  </CardRow>
                ))}
              </CardList>
            </section>
          </>
        )}
      </DataBoundary>
    </section>
  )
}

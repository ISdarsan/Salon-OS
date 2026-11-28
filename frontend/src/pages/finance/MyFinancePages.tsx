import { HandCoins, ReceiptText } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { CardList, CardRow, Money, StateBadge } from '@/components/finance/shared'
import { thisMonth } from '@/components/finance/values'
import { useFin, type FinKey } from '@/components/finance/useFin'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { financeApi } from '@/services/financeService'

/** An employee's own advance requests. */
export function MyAdvancesPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.myAdvances')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const list = useResource((signal) => financeApi.myAdvances(org, signal), [org], !!org)
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const [month, setMonth] = useState(thisMonth())
  const save = useAction()
  const cancel = useAction()

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void save.run(async () => {
      await financeApi.requestAdvance(org, { amount, reason: reason.trim(), target_period: month })
      setAmount('')
      setReason('')
      list.reload()
    })
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.advances.myTitle')} description={t('finance.advances.myDescription')} />
      <form
        onSubmit={submit}
        className="grid max-w-3xl gap-3 rounded-2xl border bg-card p-5 shadow-card md:grid-cols-4 md:items-end"
      >
        <FormField
          label={t('finance.advances.requestAmount')}
          inputMode="decimal"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          required
        />
        <FormField
          label={t('finance.advances.requestReason')}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          required
        />
        <FormField
          label={t('finance.advances.forMonth')}
          type="month"
          value={month}
          onChange={(e) => setMonth(e.target.value)}
          required
        />
        <Button type="submit" disabled={save.busy || !amount || reason.trim().length < 3}>
          {t('finance.advances.request')}
        </Button>
        <div className="md:col-span-4">
          <FormError error={save.failure} />
        </div>
      </form>
      <FormError error={cancel.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={HandCoins}
        emptyTitle={t('finance.advances.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((a) => (
              <CardRow key={a.id}>
                <div className="min-w-0 flex-1 basis-56">
                  <div className="font-medium">
                    <Money value={a.amount_requested} /> · {a.reason}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {a.request_date} · {t('finance.advances.forMonth')} {a.target_period.slice(0, 7)}
                    {a.rejection_reason ? ` · ${a.rejection_reason}` : ''}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  {a.paid_amount ? (
                    <span>
                      {t('finance.advances.outstanding')} <Money value={a.outstanding} />
                    </span>
                  ) : null}
                  <StateBadge state={a.status} />
                  {a.status === 'REQUESTED' || a.status === 'APPROVED' ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={cancel.busy}
                      onClick={() =>
                        void cancel.run(async () => {
                          await financeApi.cancelAdvance(org, a.id)
                          list.reload()
                        })
                      }
                    >
                      {t('finance.advances.cancel')}
                    </Button>
                  ) : null}
                </div>
              </CardRow>
            ))}
          </CardList>
        )}
      </DataBoundary>
    </section>
  )
}

/** An employee's own finalized payroll lines. */
export function MyPayslipsPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.myPayroll')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const list = useResource((signal) => financeApi.myPayroll(org, signal), [org], !!org)
  return (
    <section className="space-y-5">
      <PageHeader title={t('finance.myPayroll.title')} description={t('finance.myPayroll.description')} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={ReceiptText}
        emptyTitle={t('finance.myPayroll.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(rows) => (
          <CardList>
            {rows.map((line) => (
              <li key={line.id} className="space-y-1 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-medium">{line.period_start.slice(0, 7)}</div>
                  <div className="text-lg font-semibold">
                    <Money value={line.net_payable} />
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-x-4 text-sm sm:grid-cols-4">
                  <dt className="text-muted-foreground">{t('finance.payroll.gross')}</dt>
                  <dd>
                    <Money value={line.gross_earnings} />
                  </dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.deductions')}</dt>
                  <dd>
                    <Money value={line.unpaid_deduction} />
                  </dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.advances')}</dt>
                  <dd>
                    <Money value={line.advance_recovery} />
                  </dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.unpaidLeave')}</dt>
                  <dd>{line.unpaid_leave_days + line.absence_days}</dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.halfDays')}</dt>
                  <dd>{line.half_days}</dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.halfDayDeduction')}</dt>
                  <dd>
                    <Money value={line.breakdown.half_day_deduction ?? '0.00'} />
                  </dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.paid')}</dt>
                  <dd>
                    <Money value={line.paid_amount} />
                  </dd>
                  <dt className="text-muted-foreground">{t('finance.payroll.outstanding')}</dt>
                  <dd>
                    <Money value={line.outstanding_amount} />
                  </dd>
                </dl>
                <p className="text-xs text-muted-foreground">{t('finance.payroll.divisorNote')}</p>
                {Number(line.legacy_paid_amount) > 0 ? (
                  <p role="note" className="text-xs text-muted-foreground">
                    {t('finance.payroll.legacyPaid')}
                  </p>
                ) : null}
                {line.payments.length ? (
                  <ul aria-label={t('finance.payroll.payments')} className="text-xs text-muted-foreground">
                    {line.payments.map((p) => (
                      <li key={p.id}>
                        {p.payment_date} · <Money value={p.amount} /> ·{' '}
                        {t(`finance.method.${p.payment_method}` as FinKey)}
                        {p.payment_reference ? ` · ${p.payment_reference}` : ''}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            ))}
          </CardList>
        )}
      </DataBoundary>
    </section>
  )
}

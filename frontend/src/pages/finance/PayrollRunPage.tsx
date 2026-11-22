import { Wallet } from 'lucide-react'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { CardList, Figure, Money, PaymentSheet, StateBadge } from '@/components/finance/shared'
import { useFin, type FinKey } from '@/components/finance/useFin'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { financeApi, saveBlob } from '@/services/financeService'
import type { PayrollLine, PayrollRunDetail, PayrollStatus } from '@/types/finance'

/** One payroll: every employee's calculation, the approval steps and (after finalization) adjustments. */
export function PayrollRunPage() {
  const { t } = useFin()
  useDocumentTitle('finance.nav.payroll')
  const { runId = '' } = useParams()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const permissions = usePermissions()
  const run = useResource((signal) => financeApi.run(org, runId, signal), [org, runId], !!org && !!runId)
  const step = useAction()
  const [confirm, setConfirm] = useState<'reject' | 'finalize' | null>(null)
  const [paying, setPaying] = useState(false)

  const act = (work: () => Promise<unknown>) =>
    void step.run(async () => {
      await work()
      run.reload()
    })

  return (
    <section className="space-y-5">
      <DataBoundary
        resource={run}
        isEmpty={() => false}
        emptyIcon={Wallet}
        emptyTitle={t('finance.payroll.empty')}
        loadFailed={t('finance.common.loadFailed')}
      >
        {(detail) => {
          const can = (perm: string) => permissions.can(perm, detail.branch_id)
          return (
            <>
              <PageHeader
                title={`${t('finance.payroll.title')} · ${detail.branch_name ?? ''} · ${detail.period_start.slice(0, 7)}`}
              />
              <div className="flex flex-wrap items-center gap-2">
                <StateBadge state={detail.status} />
                {detail.processing_date ? (
                  <span className="text-sm text-muted-foreground">
                    {t('finance.payroll.processingDate')}: {detail.processing_date}
                  </span>
                ) : null}
              </div>
              {detail.rejection_reason && detail.status === 'DRAFT' ? (
                <p role="status" className="rounded-lg border border-destructive/40 p-3 text-sm">
                  {t('finance.payroll.rejected')}: {detail.rejection_reason}
                </p>
              ) : null}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Figure label={t('finance.payroll.gross')}>
                  <Money value={detail.gross_total} />
                </Figure>
                <Figure label={t('finance.payroll.deductions')}>
                  <Money value={detail.unpaid_deduction_total} />
                </Figure>
                <Figure label={t('finance.payroll.advances')}>
                  <Money value={detail.advance_recovery_total} />
                </Figure>
                <Figure label={t('finance.payroll.net')}>
                  <Money value={detail.net_total} />
                </Figure>
              </div>
              {detail.paid_before_payment_records ? (
                <p role="note" className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
                  {t('finance.payroll.legacyPaid')}{' '}
                  {[detail.payment_date, detail.payment_method, detail.payment_reference].filter(Boolean).join(' · ')}
                </p>
              ) : null}
              {PUBLISHED.includes(detail.status) ? (
                <div className="grid gap-3 sm:grid-cols-3" aria-label={t('finance.payroll.payments')}>
                  <Figure label={t('finance.payroll.paid')}>
                    <Money value={detail.paid_total} />
                  </Figure>
                  <Figure label={t('finance.payroll.outstanding')}>
                    <Money value={detail.outstanding_total} />
                  </Figure>
                  <Figure label={t('finance.payroll.employeesOutstanding')}>{detail.employees_outstanding}</Figure>
                </div>
              ) : null}
              {detail.warnings.length ? (
                <div className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm" role="note">
                  <div className="font-medium">{t('finance.payroll.warnings')}</div>
                  <ul className="list-disc pl-5">
                    {detail.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <p className="text-sm text-muted-foreground">{t('finance.payroll.noStatutory')}</p>
              <div className="flex flex-wrap gap-2">
                {detail.status === 'DRAFT' && can(Perm.PAYROLL_GENERATE) ? (
                  <Button
                    variant="outline"
                    disabled={step.busy}
                    onClick={() =>
                      act(() => financeApi.generate(org, detail.branch_id, detail.period_start.slice(0, 7)))
                    }
                  >
                    {t('finance.payroll.recalculate')}
                  </Button>
                ) : null}
                {detail.status === 'DRAFT' && can(Perm.PAYROLL_REVIEW) ? (
                  <Button
                    disabled={step.busy}
                    onClick={() => act(() => financeApi.runAction(org, detail.id, 'submit'))}
                  >
                    {t('finance.payroll.submit')}
                  </Button>
                ) : null}
                {detail.status === 'REVIEWED' && can(Perm.PAYROLL_APPROVE) ? (
                  <Button
                    disabled={step.busy}
                    onClick={() => act(() => financeApi.runAction(org, detail.id, 'approve'))}
                  >
                    {t('finance.payroll.approve')}
                  </Button>
                ) : null}
                {(detail.status === 'REVIEWED' || detail.status === 'APPROVED') && can(Perm.PAYROLL_APPROVE) ? (
                  <Button variant="outline" onClick={() => setConfirm('reject')}>
                    {t('finance.payroll.reject')}
                  </Button>
                ) : null}
                {detail.status === 'APPROVED' && can(Perm.PAYROLL_FINALIZE) ? (
                  <Button onClick={() => setConfirm('finalize')}>{t('finance.payroll.finalize')}</Button>
                ) : null}
                {(detail.status === 'FINALIZED' || detail.status === 'PARTIALLY_PAID') &&
                can(Perm.PAYROLL_PAY) &&
                Number(detail.outstanding_total) > 0 ? (
                  <Button variant="outline" onClick={() => setPaying(true)}>
                    {t('finance.payroll.pay')}
                  </Button>
                ) : null}
                <Button
                  variant="ghost"
                  onClick={() =>
                    void step.run(async () =>
                      saveBlob(
                        await financeApi.runCsv(org, detail.id),
                        `payroll-${detail.period_start.slice(0, 7)}.csv`,
                      ),
                    )
                  }
                >
                  {t('finance.payroll.exported')}
                </Button>
              </div>
              <FormError error={step.failure} />
              <CardList>
                {detail.lines.map((line) => (
                  <LineCard key={line.id} line={line} run={detail} org={org} onChanged={run.reload} />
                ))}
              </CardList>
              {confirm === 'reject' ? (
                <ConfirmDialog
                  title={t('finance.payroll.rejectTitle')}
                  description={t('finance.payroll.rejectBody')}
                  confirmLabel={t('finance.payroll.reject')}
                  askReason
                  reasonRequired
                  reasonLabel={t('finance.common.reason')}
                  destructive
                  onConfirm={async (reason) => {
                    await financeApi.rejectRun(org, detail.id, reason)
                    run.reload()
                  }}
                  onClose={() => setConfirm(null)}
                />
              ) : null}
              {confirm === 'finalize' ? (
                <ConfirmDialog
                  title={t('finance.payroll.finalizeTitle')}
                  description={t('finance.payroll.finalizeBody')}
                  confirmLabel={t('finance.payroll.finalize')}
                  onConfirm={async () => {
                    await financeApi.runAction(org, detail.id, 'finalize')
                    run.reload()
                  }}
                  onClose={() => setConfirm(null)}
                />
              ) : null}
              {paying ? (
                <PaymentSheet
                  title={t('finance.payroll.pay')}
                  description={t('finance.payroll.payAllBody')}
                  onSubmit={async (input) => {
                    await financeApi.payRun(org, detail.id, input)
                    run.reload()
                  }}
                  onClose={() => setPaying(false)}
                />
              ) : null}
            </>
          )
        }}
      </DataBoundary>
    </section>
  )
}

const PUBLISHED: readonly PayrollStatus[] = ['FINALIZED', 'PARTIALLY_PAID', 'PAID']

function LineCard({
  line,
  run,
  org,
  onChanged,
}: {
  line: PayrollLine
  run: PayrollRunDetail
  org: string
  onChanged: () => void
}) {
  const { t } = useFin()
  const permissions = usePermissions()
  const [adjusting, setAdjusting] = useState(false)
  const [paying, setPaying] = useState(false)
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const add = useAction()
  const canAdjust = PUBLISHED.includes(run.status) && permissions.can(Perm.PAYROLL_FINALIZE, run.branch_id)
  const canPay =
    (run.status === 'FINALIZED' || run.status === 'PARTIALLY_PAID') &&
    line.status === 'included' &&
    Number(line.outstanding_amount) > 0 &&
    permissions.can(Perm.PAYROLL_PAY, run.branch_id)
  const b = line.breakdown
  return (
    <li className="space-y-2 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="font-medium">
          {line.staff_name}
          {line.status === 'excluded' ? (
            <span className="ml-2 text-xs text-muted-foreground">({t('finance.payroll.excluded')})</span>
          ) : null}
        </div>
        <div className="text-lg font-semibold">
          <Money value={line.net_payable} />
        </div>
      </div>
      <details>
        <summary className="cursor-pointer text-sm text-muted-foreground">{t('finance.payroll.breakdown')}</summary>
        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
          <dt className="text-muted-foreground">{t('finance.payroll.salary')}</dt>
          <dd>
            <Money value={line.monthly_salary} />
          </dd>
          <dt className="text-muted-foreground">{t('finance.payroll.periodDays')}</dt>
          <dd>{b.divisor_days ?? line.period_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.employedDays')}</dt>
          <dd>{line.employed_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.gross')}</dt>
          <dd>
            <Money value={line.gross_earnings} />
          </dd>
          <dt className="text-muted-foreground">{t('finance.payroll.paidLeave')}</dt>
          <dd>{line.paid_leave_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.unpaidLeave')}</dt>
          <dd>{line.unpaid_leave_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.absence')}</dt>
          <dd>{line.absence_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.halfDays')}</dt>
          <dd>{line.half_days}</dd>
          <dt className="text-muted-foreground">{t('finance.payroll.halfDayDeduction')}</dt>
          <dd>
            <Money value={b.half_day_deduction ?? '0.00'} />
          </dd>
          <dt className="text-muted-foreground">{t('finance.payroll.deductions')}</dt>
          <dd>
            <Money value={line.unpaid_deduction} />
          </dd>
          <dt className="text-muted-foreground">{t('finance.payroll.advances')}</dt>
          <dd>
            <Money value={line.advance_recovery} />
          </dd>
        </dl>
        {b.unpaid_dates?.length ? (
          <p className="mt-2 text-xs text-muted-foreground">
            {t('finance.payroll.unpaidDates')}:{' '}
            {b.unpaid_dates
              .map((d) => (d.kind === 'half_day' ? `${d.date} (${t('finance.payroll.halfDayMark')})` : d.date))
              .join(', ')}
          </p>
        ) : null}
        <p className="mt-1 text-xs text-muted-foreground">{t('finance.payroll.divisorNote')}</p>
        {b.segments && b.segments.length > 1 ? (
          <p className="mt-1 text-xs text-muted-foreground">
            {t('finance.payroll.segments')}:{' '}
            {b.segments.map((s) => `${s.from}–${s.to}: ₹${s.monthly_salary}`).join('; ')}
          </p>
        ) : null}
      </details>
      {PUBLISHED.includes(run.status) && line.status === 'included' ? (
        <div className="space-y-1 rounded-lg bg-muted/40 p-2 text-sm">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span>
              {t('finance.payroll.paid')} <Money value={line.paid_amount} /> {t('finance.common.of')}{' '}
              <Money value={line.payable_amount} />
            </span>
            <span>
              {t('finance.payroll.outstanding')} <Money value={line.outstanding_amount} />
            </span>
            <span className="font-medium">{t(`finance.payroll.lineStatus.${line.payment_status}` as FinKey)}</span>
          </div>
          {line.payments.length ? (
            <ul aria-label={t('finance.payroll.payments')} className="text-xs text-muted-foreground">
              {line.payments.map((p) => (
                <li key={p.id}>
                  {p.payment_date} · <Money value={p.amount} /> · {t(`finance.method.${p.payment_method}` as FinKey)}
                  {p.payment_reference ? ` · ${p.payment_reference}` : ''}
                </li>
              ))}
            </ul>
          ) : null}
          {canPay ? (
            <Button size="sm" variant="outline" onClick={() => setPaying(true)}>
              {t('finance.payroll.payOne')}
            </Button>
          ) : null}
        </div>
      ) : null}
      {paying ? (
        <PaymentSheet
          title={`${t('finance.payroll.payOneTitle')}: ${line.staff_name ?? ''}`}
          description={t('finance.payroll.payOneBody')}
          askAmount
          defaultAmount={line.outstanding_amount}
          onSubmit={async (input) => {
            await financeApi.payLine(org, line.id, { ...input, amount: input.amount ?? '' })
            onChanged()
          }}
          onClose={() => setPaying(false)}
        />
      ) : null}
      {line.adjustments.length ? (
        <ul className="text-sm">
          {line.adjustments.map((a) => (
            <li key={a.id}>
              {t('finance.payroll.adjustments')}: <Money value={a.amount} /> · {a.reason}
            </li>
          ))}
        </ul>
      ) : null}
      {canAdjust ? (
        adjusting ? (
          <form
            className="grid gap-2 sm:grid-cols-[10rem_1fr_auto] sm:items-end"
            onSubmit={(event) => {
              event.preventDefault()
              void add.run(async () => {
                await financeApi.adjust(org, line.id, { amount, reason })
                setAdjusting(false)
                onChanged()
              })
            }}
          >
            <FormField
              label={t('finance.payroll.adjustmentAmount')}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              inputMode="decimal"
            />
            <FormField label={t('finance.common.reason')} value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button type="submit" disabled={add.busy || reason.trim().length < 3 || !amount}>
              {t('finance.common.save')}
            </Button>
            <div className="sm:col-span-3">
              <FormError error={add.failure} />
            </div>
          </form>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setAdjusting(true)}>
            {t('finance.payroll.addAdjustment')}
          </Button>
        )
      ) : null}
    </li>
  )
}

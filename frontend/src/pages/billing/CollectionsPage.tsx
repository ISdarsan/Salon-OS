import { PageHeader } from '@/components/ui/page-header'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { HandCoins, Undo2, Wallet } from 'lucide-react'
import { DataBoundary } from '@/components/DataBoundary'
import { MetricTile } from '@/components/ui/surface'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { fromPaise, rupees, toPaise } from '@/lib/decimal'
import { Perm } from '@/lib/permissions'
import { ApiError } from '@/services/apiClient'
import { billingApi } from '@/services/billingService'

/** Money received and refunded at one branch on one day, by method, plus the end-of-day cash count. */
export function CollectionsPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('billing.nav.collections')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const [date, setDate] = useState('')
  const [counted, setCounted] = useState('')
  const [note, setNote] = useState('')
  const [failure, setFailure] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const summary = useResource(
    (signal) => billingApi.summary(org, selectedBranchId as string, date || undefined, signal),
    [org, selectedBranchId, date],
    !!org && !!selectedBranchId,
  )
  const money = (value: string) => rupees(value, i18n.language)
  const noZone = summary.error instanceof ApiError && summary.error.status === 422

  const save = async (event: FormEvent) => {
    event.preventDefault()
    const paise = toPaise(counted)
    if (paise === null || !summary.data) return
    setBusy(true)
    setFailure(null)
    try {
      await billingApi.reconcile(org, selectedBranchId as string, {
        business_date: summary.data.business_date,
        counted_cash: fromPaise(paise),
        ...(note.trim() ? { note: note.trim() } : {}),
      })
      setCounted('')
      setNote('')
      summary.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  if (!selectedBranchId) {
    return (
      <section className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{t('billing.collections.title')}</h1>
        <p role="status" className="text-muted-foreground">
          {t('billing.chooseBranchHelp')}
        </p>
      </section>
    )
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('billing.collections.title')} description={t('billing.collections.description')} />
      <div className="max-w-xs">
        <FormField
          label={t('billing.collections.date')}
          type="date"
          value={date || (summary.data?.business_date ?? '')}
          onChange={(event) => setDate(event.target.value)}
        />
      </div>
      {noZone ? (
        <p role="alert" className="rounded-lg border border-destructive/50 p-3 text-sm">
          {t('billing.collections.noTimezone')}
        </p>
      ) : (
        <DataBoundary
          resource={summary}
          isEmpty={() => false}
          emptyTitle=""
          loadFailed={t('billing.collections.loadFailed')}
        >
          {(data) => (
            <div className="space-y-5">
              <p className="text-xs text-muted-foreground">
                {t('billing.collections.timezone', { zone: data.timezone })}
              </p>
              <div className="grid gap-3 sm:grid-cols-3">
                <MetricTile
                  order={0}
                  tone="good"
                  icon={HandCoins}
                  label={t('billing.collections.received')}
                  value={money(data.received_total)}
                />
                <MetricTile
                  order={1}
                  icon={Undo2}
                  label={t('billing.collections.refunded')}
                  value={money(data.refunded_total)}
                />
                <MetricTile
                  order={2}
                  icon={Wallet}
                  label={t('billing.collections.net')}
                  value={money(data.net_total)}
                />
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b bg-muted/40 text-muted-foreground">
                    <tr>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('billing.collections.method')}
                      </th>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('billing.collections.received')}
                      </th>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('billing.collections.refunded')}
                      </th>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('billing.collections.net')}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.methods.map((row) => (
                      <tr key={row.method} className="border-b">
                        <th scope="row" className="px-4 py-2 font-medium">
                          {t(`billing.method.${row.method}`)}
                        </th>
                        <td className="px-4 py-2">{money(row.received)}</td>
                        <td className="px-4 py-2">{money(row.refunded)}</td>
                        <td className="px-4 py-2">{money(row.net)}</td>
                      </tr>
                    ))}
                    <tr className="font-semibold">
                      <th scope="row" className="px-4 py-2">
                        {t('billing.collections.totals')}
                      </th>
                      <td className="px-4 py-2">{money(data.received_total)}</td>
                      <td className="px-4 py-2">{money(data.refunded_total)}</td>
                      <td className="px-4 py-2">{money(data.net_total)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <dl className="grid gap-x-8 gap-y-1 rounded-2xl border bg-card p-5 text-sm shadow-card sm:grid-cols-2 [&>div]:border-b [&>div]:py-2.5 [&>div:last-child]:border-b-0 sm:[&>div:nth-last-child(2)]:border-b-0 [&_dd]:font-medium [&_dd]:tabular-nums">
                <div className="flex justify-between">
                  <dt>{t('billing.collections.invoicesIssued')}</dt>
                  <dd>{data.invoices_issued}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>{t('billing.collections.membershipInvoices')}</dt>
                  <dd>{data.membership_invoices}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>{t('billing.collections.cancelled')}</dt>
                  <dd>{data.invoices_cancelled}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>{t('billing.collections.discounts')}</dt>
                  <dd>{money(data.discount_total)}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>{t('billing.collections.tax')}</dt>
                  <dd>{money(data.tax_total)}</dd>
                </div>
                <div className="flex justify-between">
                  <dt>{t('billing.collections.outstanding')}</dt>
                  <dd>{money(data.outstanding_from_day)}</dd>
                </div>
              </dl>
              {data.reconciliation ? (
                <p role="status" className="text-sm">
                  {t('billing.collections.lastCount', {
                    counted: money(data.reconciliation.counted_cash),
                    expected: money(data.reconciliation.expected_cash),
                    variance: money(data.reconciliation.variance),
                  })}
                </p>
              ) : null}
              {permissions.can(Perm.CASH_RECONCILE, selectedBranchId) ? (
                <form
                  onSubmit={(event) => void save(event)}
                  className="max-w-md space-y-3 rounded-2xl border bg-card p-5 shadow-card"
                  aria-label={t('billing.collections.reconcile')}
                >
                  <h2 className="font-medium">{t('billing.collections.reconcile')}</h2>
                  <FormField
                    label={t('billing.collections.counted')}
                    inputMode="decimal"
                    value={counted}
                    onChange={(event) => setCounted(event.target.value)}
                  />
                  <FormField
                    label={t('billing.collections.note')}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                  />
                  <FormError error={failure} />
                  <Button type="submit" disabled={busy || toPaise(counted) === null}>
                    {t('billing.collections.saveCount')}
                  </Button>
                </form>
              ) : null}
            </div>
          )}
        </DataBoundary>
      )}
    </section>
  )
}

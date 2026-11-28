import { ReceiptText } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InvoiceSheet } from '@/components/billing/InvoiceSheet'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader } from '@/components/ui/page-header'
import { FormField } from '@/components/forms/FormField'
import { FilterBar } from '@/components/ui/surface'
import { SelectField } from '@/components/forms/SelectField'
import { CustomerPicker, type CustomerChoice } from '@/components/scheduling/pickers'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { rupees } from '@/lib/decimal'
import { formatDateTime } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { billingApi } from '@/services/billingService'

/** Invoice history of the selected branch (or every branch the person may see), with a customer filter. */
export function InvoicesPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('billing.nav.invoices')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const can = (permission: string) => permissions.can(permission, selectedBranchId)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [customer, setCustomer] = useState<CustomerChoice>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [offset, setOffset] = useState(0)
  const customerId = customer?.kind === 'existing' ? customer.customer.id : undefined

  const list = useResource(
    (signal) =>
      billingApi.list(
        org,
        {
          limit: 25,
          offset,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
          ...(q.trim() ? { q: q.trim() } : {}),
          ...(status ? { status } : {}),
          ...(customerId ? { customer_id: customerId } : {}),
        },
        signal,
      ),
    [org, selectedBranchId, q, status, customerId, offset],
    !!org,
  )

  return (
    <section className="space-y-5">
      <PageHeader title={t('billing.invoices.title')} description={t('billing.invoices.description')} />
      <FilterBar label={t('billing.invoices.title')}>
        <FormField
          label={t('billing.invoices.search')}
          value={q}
          onChange={(event) => {
            setQ(event.target.value)
            setOffset(0)
          }}
        />
        <SelectField
          label={t('billing.invoices.status')}
          value={status}
          onChange={(event) => {
            setStatus(event.target.value)
            setOffset(0)
          }}
        >
          <option value="">{t('billing.invoices.allStatuses')}</option>
          <option value="issued">{t('billing.invoiceStatus.issued')}</option>
          <option value="cancelled">{t('billing.invoiceStatus.cancelled')}</option>
        </SelectField>
        <div className="space-y-1">
          <CustomerPicker
            organizationId={org}
            value={customer}
            onChange={(value) => {
              setCustomer(value?.kind === 'new' ? null : value)
              setOffset(0)
            }}
          />
        </div>
      </FilterBar>
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={ReceiptText}
        emptyTitle={t('billing.invoices.emptyTitle')}
        emptyDescription={t('billing.invoices.emptyDescription')}
        loadFailed={t('billing.invoices.loadFailed')}
      >
        {(page) => (
          <>
            <div className="overflow-x-auto rounded-xl border">
              <table className="w-full text-left text-sm">
                <thead className="border-b bg-muted/40 text-muted-foreground">
                  <tr>
                    {(['number', 'date', 'customer', 'total', 'state'] as const).map((column) => (
                      <th key={column} scope="col" className="px-4 py-2 font-medium">
                        {t(`billing.invoices.${column}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((invoice) => (
                    <tr key={invoice.id} className="border-b last:border-0">
                      <th scope="row" className="px-4 py-3 font-medium">
                        <button
                          type="button"
                          className="underline-offset-4 hover:underline"
                          onClick={() => setSelected(invoice.id)}
                        >
                          {invoice.invoice_number}
                        </button>
                      </th>
                      <td className="px-4 py-3">{formatDateTime(invoice.issued_at, i18n.language)}</td>
                      <td className="px-4 py-3">{invoice.customer_name}</td>
                      <td className="px-4 py-3">{rupees(invoice.total, i18n.language)}</td>
                      <td className="px-4 py-3">
                        {invoice.status === 'cancelled' ? (
                          <Badge variant="secondary">{t('billing.invoiceStatus.cancelled')}</Badge>
                        ) : (
                          <Badge variant="outline">{t(`billing.paymentStatus.${invoice.payment_status}`)}</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {page.total > page.limit ? (
              <div className="flex justify-end gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - page.limit))}
                >
                  ‹
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset + page.limit >= page.total}
                  onClick={() => setOffset(offset + page.limit)}
                >
                  ›
                </Button>
              </div>
            ) : null}
          </>
        )}
      </DataBoundary>
      {selected ? (
        <InvoiceSheet
          key={selected}
          organizationId={org}
          invoiceId={selected}
          canCollect={can(Perm.PAYMENT_RECORD)}
          canRefund={can(Perm.REFUND_APPROVE)}
          canCancel={can(Perm.INVOICE_CANCEL)}
          canInviteReview={can(Perm.REVIEW_INVITE)}
          onClose={() => setSelected(null)}
          onChanged={list.reload}
        />
      ) : null}
    </section>
  )
}

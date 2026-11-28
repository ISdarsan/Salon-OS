import { useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { PaymentRows } from '@/components/billing/PaymentRows'
import { newRow, toPayments, type PaymentRow } from '@/lib/paymentRows'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormError } from '@/components/FormError'
import { DataBoundary } from '@/components/DataBoundary'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { fromPaise, rupees, toPaise } from '@/lib/decimal'
import { billingApi, newIdempotencyKey } from '@/services/billingService'
import type { Invoice, Method } from '@/types/billing'

interface InvoiceSheetProps {
  organizationId: string
  invoiceId: string
  canCollect: boolean
  canRefund: boolean
  canCancel: boolean
  canInviteReview?: boolean
  onClose: () => void
  onChanged: () => void
}

type Mode = 'collect' | 'refund' | 'cancel' | null

/** One invoice: lines, tax, the payment and refund ledger, the PDF, and the actions the person may take. */
export function InvoiceSheet({
  organizationId,
  invoiceId,
  canCollect,
  canRefund,
  canCancel,
  canInviteReview = false,
  onClose,
  onChanged,
}: InvoiceSheetProps) {
  const { t, i18n } = useTranslation()
  const detail = useResource((signal) => billingApi.get(organizationId, invoiceId, signal), [organizationId, invoiceId])
  const [mode, setMode] = useState<Mode>(null)
  const [failure, setFailure] = useState<unknown>(null)

  const changed = () => {
    setMode(null)
    detail.reload()
    onChanged()
  }
  const openPdf = async () => {
    setFailure(null)
    try {
      const blob = await billingApi.pdf(organizationId, invoiceId)
      window.open(URL.createObjectURL(blob), '_blank', 'noopener')
    } catch (error) {
      setFailure(error)
    }
  }
  const money = (value: string) => rupees(value, i18n.language)

  const body = (invoice: Invoice) => (
    <div className="space-y-5 px-4 pb-6">
      <p className="text-sm text-muted-foreground">
        {t('billing.invoices.issuedBy', {
          name: invoice.issued_by_name ?? '—',
          date: formatDateTime(invoice.issued_at, i18n.language),
        })}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={invoice.status === 'cancelled' ? 'secondary' : 'default'}>
          {t(`billing.invoiceStatus.${invoice.status}`)}
        </Badge>
        <Badge variant="outline">{t(`billing.paymentStatus.${invoice.payment_status}`)}</Badge>
        {invoice.member_pricing_applied ? <Badge variant="outline">{t('billing.member')}</Badge> : null}
      </div>
      <p className="text-sm">
        <strong>{invoice.customer_name}</strong>
        {invoice.customer.phone ? ` · ${invoice.customer.phone}` : ''}
      </p>
      {invoice.status === 'cancelled' ? (
        <p role="status" className="text-sm">
          {t('billing.invoices.cancelledOn', {
            date: formatDateTime(invoice.cancelled_at ?? invoice.issued_at, i18n.language),
            reason: invoice.cancel_reason ?? '',
          })}
        </p>
      ) : null}

      <section className="space-y-2">
        <h3 className="font-medium">{t('billing.invoices.lines')}</h3>
        <ul className="divide-y rounded-lg border text-sm">
          {invoice.lines.map((line) => (
            <li key={line.id} className="space-y-0.5 p-3">
              <div className="flex justify-between gap-2">
                <span>
                  {line.description} × {line.quantity}
                  {line.staff_name ? ` · ${line.staff_name}` : ''}
                </span>
                <span>{money(line.net_amount)}</span>
              </div>
              <p className="text-xs text-muted-foreground">
                {t(`billing.basis.${line.price_basis as 'regular' | 'member' | 'manual' | 'fee' | 'sale'}`)}{' '}
                {money(line.unit_price)}
                {line.pricing_note ? ` — ${line.pricing_note}` : ''}
              </p>
              {line.discount_reason ? (
                <p className="text-xs text-muted-foreground">
                  {t('billing.invoices.discountNote', {
                    amount: money(line.discount_amount),
                    reason: line.discount_reason,
                    name: line.discount_by_name ?? '—',
                  })}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
        <dl className="space-y-1 text-sm">
          <div className="flex justify-between">
            <dt>{t('billing.pos.serviceTotal')}</dt>
            <dd>{money(invoice.service_total)}</dd>
          </div>
          <div className="flex justify-between">
            <dt>{t('billing.pos.salesTotal')}</dt>
            <dd>{money(invoice.sales_total)}</dd>
          </div>
          <div className="flex justify-between">
            <dt>{t('billing.pos.subtotal')}</dt>
            <dd>{money(invoice.subtotal)}</dd>
          </div>
          <div className="flex justify-between">
            <dt>{t('billing.pos.discountTotal')}</dt>
            <dd>{money(invoice.discount_total)}</dd>
          </div>
          <div className="flex justify-between text-muted-foreground">
            <dt>{t('billing.invoices.taxable')}</dt>
            <dd>{money(invoice.taxable_total)}</dd>
          </div>
          <div className="flex justify-between text-muted-foreground">
            <dt>{t('billing.invoices.tax', { rate: invoice.tax_rate_percent })}</dt>
            <dd>{money(invoice.tax_total)}</dd>
          </div>
          <div className="flex justify-between border-t pt-1 font-semibold">
            <dt>{t('billing.invoices.total')}</dt>
            <dd>{money(invoice.total)}</dd>
          </div>
          <div className="flex justify-between">
            <dt>{t('billing.invoices.balanceDue')}</dt>
            <dd>{money(invoice.balance_due)}</dd>
          </div>
        </dl>
        {invoice.client_feedback || invoice.client_source ? (
          <p className="text-sm text-muted-foreground">
            {invoice.client_feedback ? `${t('billing.pos.clientFeedback')}: ${invoice.client_feedback}. ` : ''}
            {invoice.client_source ? `${t('billing.pos.clientSource')}: ${invoice.client_source}` : ''}
          </p>
        ) : null}
      </section>

      <section className="space-y-2">
        <h3 className="font-medium">{t('billing.invoices.ledger')}</h3>
        {invoice.payments.length === 0 ? (
          <p className="text-sm text-muted-foreground">—</p>
        ) : (
          <ul className="divide-y rounded-lg border text-sm">
            {invoice.payments.map((payment) => (
              <li key={payment.id} className="p-3">
                <div className="flex justify-between gap-2">
                  <span>
                    {payment.kind === 'refund' ? t('billing.invoices.refundWord') : t('billing.invoices.paymentWord')} ·{' '}
                    {t(`billing.method.${payment.method}`)}
                  </span>
                  <span>{payment.kind === 'refund' ? `− ${money(payment.amount)}` : money(payment.amount)}</span>
                </div>
                <p className="text-xs text-muted-foreground">
                  {formatDateTime(payment.recorded_at, i18n.language)} ·{' '}
                  {t('billing.invoices.by', { name: payment.recorded_by_name ?? '—' })}
                  {payment.reason ? ` — ${payment.reason}` : ''}
                  {payment.reference ? ` (${payment.reference})` : ''}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <FormError error={failure} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void openPdf()}>{t('billing.invoices.pdf')}</Button>
        {canCollect && invoice.status === 'issued' && toPaise(invoice.balance_due) !== 0 ? (
          <Button variant="outline" onClick={() => setMode('collect')}>
            {t('billing.invoices.collect')}
          </Button>
        ) : null}
        {canRefund &&
        invoice.status === 'issued' &&
        toPaise(invoice.amount_paid) !== toPaise(invoice.amount_refunded) ? (
          <Button variant="outline" onClick={() => setMode('refund')}>
            {t('billing.invoices.refund')}
          </Button>
        ) : null}
        {canCancel && invoice.status === 'issued' ? (
          <Button variant="outline" onClick={() => setMode('cancel')}>
            {t('billing.invoices.cancel')}
          </Button>
        ) : null}
      </div>

      {canInviteReview && invoice.status === 'issued' && invoice.appointment_id ? (
        <ReviewLink organizationId={organizationId} appointmentId={invoice.appointment_id} />
      ) : null}

      {mode === 'collect' ? (
        <CollectForm organizationId={organizationId} invoice={invoice} onDone={changed} onClose={() => setMode(null)} />
      ) : null}
      {mode === 'refund' ? (
        <RefundForm organizationId={organizationId} invoice={invoice} onDone={changed} onClose={() => setMode(null)} />
      ) : null}
      {mode === 'cancel' ? (
        <ConfirmDialog
          title={t('billing.invoices.cancel')}
          description={t('billing.invoices.cancelDescription')}
          confirmLabel={t('billing.invoices.cancel')}
          askReason
          reasonRequired
          reasonLabel={t('billing.invoices.cancelReason')}
          destructive
          onConfirm={async (reason) => {
            await billingApi.cancel(organizationId, invoiceId, reason)
            changed()
          }}
          onClose={() => setMode(null)}
        />
      ) : null}
    </div>
  )

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>
            {detail.data
              ? t('billing.invoices.detailTitle', { number: detail.data.invoice_number })
              : t('billing.invoices.title')}
          </SheetTitle>
          <SheetDescription>{detail.data?.seller.branch_name ?? ''}</SheetDescription>
        </SheetHeader>
        <DataBoundary
          resource={detail}
          isEmpty={() => false}
          emptyTitle=""
          loadFailed={t('billing.invoices.loadFailed')}
        >
          {body}
        </DataBoundary>
      </SheetContent>
    </Sheet>
  )
}

/** The single-use review link for this visit, to hand to the customer (the server refuses a visit that is not completed and billed). */
function ReviewLink({ organizationId, appointmentId }: { organizationId: string; appointmentId: string }) {
  const { t } = useTranslation()
  const [link, setLink] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const create = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const invite = await billingApi.reviewInvite(organizationId, appointmentId)
      setLink(`${window.location.origin}/review/${invite.token}`)
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2">
      <Button variant="outline" disabled={busy} onClick={() => void create()}>
        {t('billing.invoices.reviewLink')}
      </Button>
      <FormError error={failure} />
      {link ? (
        <p className="text-sm" role="status">
          {t('billing.invoices.reviewLinkHelp')}{' '}
          <a className="break-all underline underline-offset-4" href={link} target="_blank" rel="noopener noreferrer">
            {link}
          </a>
        </p>
      ) : null}
    </div>
  )
}

function CollectForm({
  organizationId,
  invoice,
  onDone,
  onClose,
}: {
  organizationId: string
  invoice: Invoice
  onDone: () => void
  onClose: () => void
}) {
  const { t } = useTranslation()
  const due = toPaise(invoice.balance_due) ?? 0
  const [rows, setRows] = useState<PaymentRow[]>([newRow('cash', fromPaise(due))])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const payments = toPayments(rows)
    const bodyJson = JSON.stringify(payments)
    if (keyRef.current?.body !== bodyJson) keyRef.current = { body: bodyJson, key: newIdempotencyKey() }
    setBusy(true)
    setFailure(null)
    try {
      await billingApi.addPayments(organizationId, invoice.id, payments, keyRef.current.key)
      onDone()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => void submit(event)}
      className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border"
      aria-label={t('billing.invoices.collectTitle')}
    >
      <h3 className="font-medium">{t('billing.invoices.collectTitle')}</h3>
      <PaymentRows rows={rows} onChange={setRows} dueInPaise={due} />
      <FormError error={failure} />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy || toPayments(rows).length === 0}>
          {t('billing.invoices.save')}
        </Button>
        <Button type="button" variant="ghost" onClick={onClose}>
          {t('billing.invoices.close')}
        </Button>
      </div>
    </form>
  )
}

function RefundForm({
  organizationId,
  invoice,
  onDone,
  onClose,
}: {
  organizationId: string
  invoice: Invoice
  onDone: () => void
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [amount, setAmount] = useState('')
  const [method, setMethod] = useState<Method>('cash')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const valid = (toPaise(amount) ?? 0) > 0 && reason.trim().length >= 3
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!valid) return
    const body = { method, amount: fromPaise(toPaise(amount) ?? 0), reason: reason.trim() }
    const bodyJson = JSON.stringify(body)
    if (keyRef.current?.body !== bodyJson) keyRef.current = { body: bodyJson, key: newIdempotencyKey() }
    setBusy(true)
    setFailure(null)
    try {
      await billingApi.refund(organizationId, invoice.id, body, keyRef.current.key)
      onDone()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => void submit(event)}
      className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border"
      aria-label={t('billing.invoices.refund')}
    >
      <h3 className="font-medium">{t('billing.invoices.refund')}</h3>
      <FormField
        label={t('billing.invoices.refundAmount')}
        inputMode="decimal"
        value={amount}
        onChange={(event) => setAmount(event.target.value)}
      />
      <SelectField
        label={t('billing.invoices.refundMethod')}
        value={method}
        onChange={(event) => setMethod(event.target.value as Method)}
      >
        {(['cash', 'upi', 'card'] as const).map((m) => (
          <option key={m} value={m}>
            {t(`billing.method.${m}`)}
          </option>
        ))}
      </SelectField>
      <FormField
        label={t('billing.invoices.refundReason')}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('billing.invoices.refundLimit')}</p>
      <FormError error={failure} />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy || !valid}>
          {t('billing.invoices.refund')}
        </Button>
        <Button type="button" variant="ghost" onClick={onClose}>
          {t('billing.invoices.close')}
        </Button>
      </div>
    </form>
  )
}

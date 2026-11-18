import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PaymentRows } from '@/components/billing/PaymentRows'
import { toPayments, type PaymentRow } from '@/lib/paymentRows'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { CustomerPicker, type CustomerChoice } from '@/components/scheduling/pickers'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { fromPaise, rupees, sumPaise, toPaise } from '@/lib/decimal'
import { ApiError } from '@/services/apiClient'
import { billingApi, newIdempotencyKey } from '@/services/billingService'
import { inventoryApi } from '@/services/inventoryService'
import type { Invoice, InvoiceInput, LineInput, PosVariant, PreviewLine } from '@/types/billing'

interface CartLine {
  key: string
  variantId: string
  label: string
  quantity: number
  unitPrice: string
  priceNote: string
  acceptRegular: boolean
  discountAmount: string
  discountReason: string
}

interface SaleRow {
  key: string
  description: string
  quantity: number
  unitPrice: string
  /** Set when the row was picked from the retail catalogue; links the sale to stock. */
  productId: string
}

let lineCounter = 0

function toLineInput(line: CartLine): LineInput {
  const discount = toPaise(line.discountAmount) ?? 0
  return {
    variant_id: line.variantId,
    quantity: line.quantity,
    ...(line.unitPrice.trim() ? { unit_price: line.unitPrice.trim(), price_note: line.priceNote.trim() } : {}),
    ...(line.acceptRegular ? { accept_regular_price: true } : {}),
    ...(discount > 0
      ? { discount_amount: line.discountAmount.trim(), discount_reason: line.discountReason.trim() }
      : {}),
  }
}

/** The receptionist's bill: customer, services, member pricing, discounts, split payments, invoice. */
export function PosPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('billing.nav.newBill')
  const { current } = useOrganization()
  const { selectedBranch, selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const branchId = selectedBranchId ?? ''

  const [customer, setCustomer] = useState<CustomerChoice>(null)
  const [cart, setCart] = useState<CartLine[]>([])
  const [rows, setRows] = useState<PaymentRow[]>([])
  const [sales, setSales] = useState<SaleRow[]>([])
  const [note, setNote] = useState('')
  const [feedback, setFeedback] = useState('')
  const [source, setSource] = useState('')
  const [search, setSearch] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [done, setDone] = useState<Invoice | null>(null)
  const keyRef = useRef<{ body: string; key: string } | null>(null)

  const customerId = customer?.kind === 'existing' ? customer.customer.id : null
  const ready = customer !== null && (customer.kind === 'existing' || customer.fullName.trim().length > 0)

  // Retail products the biller may sell here; an error (or none) just hides the picker and the name is typed.
  const retail = useResource(
    (signal) => inventoryApi.retailProducts(org, branchId, signal),
    [org, branchId],
    !!org && !!branchId,
  )
  const catalogue = useResource(
    (signal) => billingApi.catalogue(org, branchId, customerId, signal),
    [org, branchId, customerId],
    !!org && !!branchId,
  )

  const draft: InvoiceInput | null = useMemo(() => {
    // a product row counts once it has a name and a valid positive price
    const saleInputs = sales
      .filter((s) => s.description.trim() && (toPaise(s.unitPrice) ?? 0) > 0)
      .map((s) => ({
        description: s.description.trim(),
        quantity: s.quantity,
        unit_price: s.unitPrice.trim(),
        ...(s.productId ? { product_id: s.productId } : {}),
      }))
    if (!ready || (cart.length === 0 && saleInputs.length === 0) || !customer) return null
    return {
      ...(customer.kind === 'existing'
        ? { customer_id: customer.customer.id }
        : {
            walk_in: {
              full_name: customer.fullName.trim(),
              ...(customer.phone.trim() ? { phone: customer.phone.trim() } : {}),
            },
          }),
      lines: cart.map(toLineInput),
      ...(saleInputs.length > 0 ? { sales: saleInputs } : {}),
      payments: [],
    }
  }, [ready, customer, cart, sales])

  const preview = useResource(
    (signal) => billingApi.preview(org, branchId, draft as InvoiceInput, signal),
    [org, branchId, JSON.stringify(draft)],
    !!org && !!branchId && draft !== null,
  )
  const quote = preview.data
  const totalPaise = quote?.total ? toPaise(quote.total) : null
  const paidPaise = sumPaise(rows.map((row) => row.amount))
  const salesPaise = sumPaise((quote?.sales ?? []).map((s) => s.net_amount ?? '0'))
  const allowBalance = quote?.allow_outstanding_balance ?? false
  const paymentOk =
    totalPaise !== null &&
    (totalPaise === 0 ? paidPaise === 0 : allowBalance ? paidPaise <= totalPaise : paidPaise === totalPaise)
  const canIssue = !!quote?.can_issue && paymentOk && !busy

  const issue = async () => {
    if (!draft || !quote) return
    // free-text fields are added only when issuing: they do not change the price, so typing in them must not
    // re-price the bill (which would flicker the form and lose the cursor)
    const body: InvoiceInput = {
      ...draft,
      payments: toPayments(rows),
      ...(note.trim() ? { note: note.trim() } : {}),
      ...(feedback.trim() ? { client_feedback: feedback.trim() } : {}),
      ...(source.trim() ? { client_source: source.trim() } : {}),
    }
    const bodyJson = JSON.stringify(body)
    // A retry of the same bill reuses its key; any change to the bill starts a new one.
    if (keyRef.current?.body !== bodyJson) keyRef.current = { body: bodyJson, key: newIdempotencyKey() }
    setBusy(true)
    setFailure(null)
    try {
      setDone(await billingApi.issue(org, branchId, body, keyRef.current.key))
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  const reset = () => {
    setCustomer(null)
    setCart([])
    setSales([])
    setRows([])
    setNote('')
    setFeedback('')
    setSource('')
    setDone(null)
    setFailure(null)
    keyRef.current = null
  }

  const patchLine = (key: string, change: Partial<CartLine>) =>
    setCart((lines) => lines.map((line) => (line.key === key ? { ...line, ...change } : line)))

  const patchSale = (key: string, change: Partial<SaleRow>) =>
    setSales((rowsNow) => rowsNow.map((row) => (row.key === key ? { ...row, ...change } : row)))

  const addVariant = (serviceName: string, variant: PosVariant) =>
    setCart((lines) => [
      ...lines,
      {
        key: `line-${(lineCounter += 1)}`,
        variantId: variant.variant_id,
        label: variant.label ? `${serviceName} — ${variant.label}` : serviceName,
        quantity: 1,
        unitPrice: '',
        priceNote: '',
        acceptRegular: false,
        discountAmount: '',
        discountReason: '',
      },
    ])

  const openPdf = async (invoice: Invoice) => {
    try {
      const blob = await billingApi.pdf(org, invoice.id)
      window.open(URL.createObjectURL(blob), '_blank', 'noopener')
    } catch (error) {
      setFailure(error)
    }
  }

  if (!branchId) {
    return (
      <section className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{t('billing.pos.title')}</h1>
        <p role="status" className="text-muted-foreground">
          {t('billing.chooseBranchHelp')}
        </p>
      </section>
    )
  }

  if (done) {
    return (
      <section className="space-y-4" aria-live="polite">
        <h1 className="text-2xl font-semibold tracking-tight">
          {t('billing.pos.issued', { number: done.invoice_number })}
        </h1>
        <p>
          {t('billing.pos.issuedDetail', {
            total: rupees(done.total, i18n.language),
            status: t(`billing.paymentStatus.${done.payment_status}`),
          })}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => void openPdf(done)}>{t('billing.pos.openPdf')}</Button>
          <Button variant="outline" onClick={reset}>
            {t('billing.pos.newBill')}
          </Button>
        </div>
        <FormError error={failure} />
      </section>
    )
  }

  const services = (catalogue.data?.services ?? []).filter((service) =>
    service.name.toLowerCase().includes(search.trim().toLowerCase()),
  )

  return (
    <section className="space-y-5">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('billing.pos.title')}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('billing.pos.description')}</p>
        <p className="text-sm font-medium">{t('billing.pos.branch', { name: selectedBranch?.name ?? '' })}</p>
      </div>

      {catalogue.data && !catalogue.data.tax_configured ? (
        <div role="alert" className="rounded-lg border border-destructive/50 p-3 text-sm">
          <strong>{t('billing.taxMissingTitle')}</strong>
          <p>{t('billing.taxMissingBody')}</p>
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-[1fr_24rem]">
        <div className="space-y-4">
          <CustomerPicker organizationId={org} value={customer} onChange={setCustomer} />
          {customerId && catalogue.data ? (
            <p className="flex items-center gap-2 text-sm">
              <Badge variant={catalogue.data.is_member ? 'default' : 'outline'}>
                {catalogue.data.is_member ? t('billing.member') : t('billing.notMember')}
              </Badge>
              {catalogue.data.is_member ? t('billing.memberHelp') : null}
              {catalogue.data.card_not_valid_here ? t('billing.cardNotValidHere') : null}
            </p>
          ) : null}

          <fieldset className="space-y-3">
            <legend className="text-sm font-medium">{t('billing.pos.services')}</legend>
            <FormField
              label={t('billing.pos.searchServices')}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            <div className="max-h-96 space-y-3 overflow-y-auto rounded-lg border p-2">
              {services.length === 0 ? (
                <p className="p-2 text-sm text-muted-foreground">{t('billing.pos.noServices')}</p>
              ) : (
                services.map((service) => (
                  <div key={service.service_id} className="space-y-1">
                    <p className="px-1 text-sm font-medium">{service.name}</p>
                    <ul className="space-y-1">
                      {service.variants.map((variant) => (
                        <li
                          key={variant.variant_id}
                          className="flex items-center justify-between gap-2 rounded-md px-2 py-1 text-sm hover:bg-muted"
                        >
                          <span>
                            {variant.label ?? ''}{' '}
                            <span className="text-muted-foreground">
                              {variant.regular_price === null
                                ? t('billing.pos.noPrice')
                                : variant.is_starting_price
                                  ? t('billing.pos.from', { price: rupees(variant.regular_price, i18n.language) })
                                  : rupees(variant.regular_price, i18n.language)}
                              {variant.member_price !== null
                                ? ` · ${t('billing.pos.memberPrice', { price: rupees(variant.member_price, i18n.language) })}`
                                : ''}
                            </span>
                          </span>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            aria-label={`${t('billing.pos.add')} ${service.name} ${variant.label ?? ''}`.trim()}
                            onClick={() => addVariant(service.name, variant)}
                          >
                            {t('billing.pos.add')}
                          </Button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))
              )}
            </div>
          </fieldset>
        </div>

        <aside className="space-y-4 rounded-xl border p-4" aria-label={t('billing.pos.cart')}>
          <h2 className="text-lg font-semibold">{t('billing.pos.cart')}</h2>
          {cart.length === 0 ? <p className="text-sm text-muted-foreground">{t('billing.pos.emptyCart')}</p> : null}
          {cart.map((line, index) => {
            const result: PreviewLine | undefined = quote?.lines.find((l) => l.index === index)
            return (
              <div key={line.key} className="space-y-2 rounded-lg border p-3">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-sm font-medium">{line.label}</p>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setCart(cart.filter((l) => l.key !== line.key))}
                  >
                    {t('billing.pos.remove')}
                  </Button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <FormField
                    label={t('billing.pos.quantity')}
                    type="number"
                    min={1}
                    max={99}
                    value={line.quantity}
                    onChange={(event) =>
                      patchLine(line.key, { quantity: Math.max(1, Math.min(99, Number(event.target.value) || 1)) })
                    }
                  />
                  <p className="self-end pb-2 text-right text-sm">
                    {result?.net_amount ? rupees(result.net_amount, i18n.language) : '—'}
                  </p>
                </div>
                {result?.status === 'needs_choice' ? (
                  <div role="group" className="space-y-1 rounded-md bg-muted p-2 text-sm">
                    <p>{result.message}</p>
                    {result.regular_price ? (
                      <CheckField
                        label={t('billing.pos.useRegular', { price: rupees(result.regular_price, i18n.language) })}
                        checked={line.acceptRegular}
                        onChange={(event) => patchLine(line.key, { acceptRegular: event.target.checked })}
                      />
                    ) : null}
                  </div>
                ) : null}
                {result?.status === 'needs_amount' || line.unitPrice !== '' ? (
                  <div className="space-y-2 rounded-md bg-muted p-2 text-sm">
                    {result?.message ? <p>{result.message}</p> : null}
                    <FormField
                      label={t('billing.pos.enterAmount')}
                      inputMode="decimal"
                      value={line.unitPrice}
                      onChange={(event) => patchLine(line.key, { unitPrice: event.target.value })}
                    />
                    <FormField
                      label={t('billing.pos.enterAmountNote')}
                      value={line.priceNote}
                      onChange={(event) => patchLine(line.key, { priceNote: event.target.value })}
                    />
                  </div>
                ) : null}
                <div className="grid gap-2 sm:grid-cols-2">
                  <FormField
                    label={t('billing.pos.discountAmount')}
                    inputMode="decimal"
                    value={line.discountAmount}
                    onChange={(event) => patchLine(line.key, { discountAmount: event.target.value })}
                  />
                  {(toPaise(line.discountAmount) ?? 0) > 0 ? (
                    <FormField
                      label={t('billing.pos.discountReason')}
                      value={line.discountReason}
                      onChange={(event) => patchLine(line.key, { discountReason: event.target.value })}
                    />
                  ) : null}
                </div>
              </div>
            )
          })}

          <fieldset className="space-y-2 rounded-lg border p-3">
            <legend className="px-1 text-sm font-medium">{t('billing.pos.productSales')}</legend>
            <p className="text-xs text-muted-foreground">{t('billing.pos.productsHelp')}</p>
            {sales.map((row) => (
              <div key={row.key} className="space-y-2">
                {(retail.data ?? []).length > 0 ? (
                  <SelectField
                    label={t('billing.pos.pickProduct')}
                    value={row.productId}
                    onChange={(event) => {
                      const picked = (retail.data ?? []).find((p) => p.id === event.target.value)
                      patchSale(
                        row.key,
                        picked
                          ? {
                              productId: picked.id,
                              description: picked.name,
                              // a configured retail price is offered; with none the person types it (never assumed)
                              ...(picked.retail_price ? { unitPrice: picked.retail_price } : {}),
                            }
                          : { productId: '' },
                      )
                    }}
                  >
                    <option value="">{t('billing.pos.typedProduct')}</option>
                    {(retail.data ?? []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </SelectField>
                ) : null}
                <div className="grid gap-2 sm:grid-cols-[1fr_5rem_7rem_auto] sm:items-end">
                  <FormField
                    label={t('billing.pos.productName')}
                    value={row.description}
                    maxLength={200}
                    onChange={(event) => patchSale(row.key, { description: event.target.value })}
                  />
                  <FormField
                    label={t('billing.pos.quantity')}
                    type="number"
                    min={1}
                    max={99}
                    value={row.quantity}
                    onChange={(event) =>
                      patchSale(row.key, { quantity: Math.max(1, Math.min(99, Number(event.target.value) || 1)) })
                    }
                  />
                  <FormField
                    label={t('billing.pos.productPrice')}
                    inputMode="decimal"
                    value={row.unitPrice}
                    onChange={(event) => patchSale(row.key, { unitPrice: event.target.value })}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setSales(sales.filter((s) => s.key !== row.key))}
                  >
                    {t('billing.pos.removeProduct')}
                  </Button>
                </div>
              </div>
            ))}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                setSales([
                  ...sales,
                  { key: `sale-${(lineCounter += 1)}`, description: '', quantity: 1, unitPrice: '', productId: '' },
                ])
              }
            >
              {t('billing.pos.addProductSale')}
            </Button>
          </fieldset>

          {quote && quote.issues.length > 0 ? (
            <div role="alert" className="space-y-1 rounded-lg border border-destructive/50 p-3 text-sm">
              <strong>{t('billing.pos.blocked')}</strong>
              <ul className="list-disc pl-5">
                {quote.issues.map((issue, index) => (
                  <li key={`${issue.code}-${index}`}>{issue.message}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {quote?.total ? (
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between">
                <dt>{t('billing.pos.serviceTotal')}</dt>
                <dd>{rupees(fromPaise(totalPaise === null ? 0 : totalPaise - salesPaise), i18n.language)}</dd>
              </div>
              <div className="flex justify-between">
                <dt>{t('billing.pos.salesTotal')}</dt>
                <dd>{rupees(fromPaise(salesPaise), i18n.language)}</dd>
              </div>
              <div className="flex justify-between">
                <dt>{t('billing.pos.subtotal')}</dt>
                <dd>{rupees(quote.subtotal, i18n.language)}</dd>
              </div>
              <div className="flex justify-between">
                <dt>{t('billing.pos.discountTotal')}</dt>
                <dd>{rupees(quote.discount_total, i18n.language)}</dd>
              </div>
              <div className="flex justify-between text-muted-foreground">
                <dt>{t('billing.pos.gstIncluded')}</dt>
                <dd>{rupees(quote.tax_total, i18n.language)}</dd>
              </div>
              <div className="flex justify-between border-t pt-1 text-base font-semibold">
                <dt>{t('billing.pos.total')}</dt>
                <dd>{rupees(quote.total, i18n.language)}</dd>
              </div>
            </dl>
          ) : null}

          {quote?.total ? <PaymentRows rows={rows} onChange={setRows} dueInPaise={totalPaise} /> : null}
          {quote?.total && allowBalance ? (
            <p className="text-xs text-muted-foreground">{t('billing.pos.balanceNote')}</p>
          ) : null}
          {quote?.total && !paymentOk && rows.length > 0 && !allowBalance ? (
            <p className="text-sm text-destructive">{t('billing.pos.mustMatch')}</p>
          ) : null}
          {quote?.total ? (
            <FormField label={t('billing.pos.note')} value={note} onChange={(event) => setNote(event.target.value)} />
          ) : null}
          {quote?.total ? (
            <div className="space-y-2">
              <FormField
                label={t('billing.pos.clientFeedback')}
                value={feedback}
                maxLength={1000}
                onChange={(event) => setFeedback(event.target.value)}
              />
              <FormField
                label={t('billing.pos.clientSource')}
                value={source}
                maxLength={120}
                onChange={(event) => setSource(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('billing.pos.clientHelp')}</p>
            </div>
          ) : null}
          <FormError error={failure} />
          {failure instanceof ApiError && failure.issues.length > 0 ? (
            <ul className="list-disc pl-5 text-sm text-destructive">
              {failure.issues.map((issue, index) => (
                <li key={`${issue.code}-${index}`}>{issue.message ?? issue.code}</li>
              ))}
            </ul>
          ) : null}
          <Button className="w-full" disabled={!canIssue} onClick={() => void issue()}>
            {busy ? t('billing.pos.issuing') : t('billing.pos.issue')}
          </Button>
        </aside>
      </div>
    </section>
  )
}

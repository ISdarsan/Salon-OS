import { CircleCheck, Minus, Plus, ReceiptText, SlidersHorizontal, Store, X } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PaymentRows } from '@/components/billing/PaymentRows'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { CustomerPicker } from '@/components/scheduling/pickers'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { fromPaise, rupees, toPaise } from '@/lib/decimal'
import { cn } from '@/lib/utils'
import { nextSaleRow, usePos, type CartLine } from '@/pages/billing/usePos'
import { ApiError } from '@/services/apiClient'
import type { PosVariant, PreviewLine } from '@/types/billing'

type Pos = ReturnType<typeof usePos>

const clamp = (value: number) => Math.max(1, Math.min(99, value))

function PanelTitle({ children, id }: { children: React.ReactNode; id?: string }) {
  return (
    <h2 id={id} className="mb-3 flex items-center gap-2 text-sm font-semibold tracking-tight">
      <span aria-hidden="true" className="h-4 w-1 rounded-full bg-[var(--copper)]" />
      {children}
    </h2>
  )
}

/* ------------------------------------------------------------------ service menu */

function PriceLine({ variant }: { variant: PosVariant }) {
  const { t, i18n } = useTranslation()
  const regular =
    variant.regular_price === null
      ? t('billing.pos.noPrice')
      : variant.is_starting_price
        ? t('billing.pos.from', { price: rupees(variant.regular_price, i18n.language) })
        : rupees(variant.regular_price, i18n.language)
  return (
    <span className="flex flex-col items-end text-right text-sm tabular-nums">
      <span className="font-medium">{regular}</span>
      {variant.member_price !== null ? (
        <span className="text-xs text-primary">
          {t('billing.pos.memberPrice', { price: rupees(variant.member_price, i18n.language) })}
        </span>
      ) : null}
    </span>
  )
}

function ServiceMenu({ pos }: { pos: Pos }) {
  const { t } = useTranslation()
  return (
    <section aria-labelledby="pos-services" className="rounded-2xl border bg-card p-4">
      <PanelTitle id="pos-services">{t('billing.pos.services')}</PanelTitle>
      <FormField
        label={t('billing.pos.searchServices')}
        value={pos.search}
        onChange={(event) => pos.setSearch(event.target.value)}
      />
      <div className="mt-4 lg:max-h-[min(36rem,calc(100svh-24rem))] lg:overflow-y-auto lg:pr-1">
        {pos.services.length === 0 ? (
          <p className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">
            {t('billing.pos.noServices')}
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 2xl:grid-cols-3">
            {pos.services.map((service) => (
              <div key={service.service_id} className="min-w-0 space-y-1.5 rounded-xl bg-muted/60 p-2.5">
                <p className="truncate px-1 text-sm font-semibold">{service.name}</p>
                <ul className="space-y-1.5">
                  {service.variants.map((variant) => (
                    <li key={variant.variant_id}>
                      <button
                        type="button"
                        aria-label={`${t('billing.pos.add')} ${service.name} ${variant.label ?? ''}`.trim()}
                        onClick={() => pos.addVariant(service.name, variant)}
                        className="group flex min-h-11 w-full items-center gap-3 rounded-lg border bg-card px-3 py-2 text-left transition-all hover:border-primary/50 hover:shadow-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none active:scale-[0.99]"
                      >
                        <span
                          aria-hidden="true"
                          className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-accent-foreground transition-colors group-hover:bg-primary group-hover:text-primary-foreground"
                        >
                          <Plus className="size-3.5" />
                        </span>
                        <span className="min-w-0 flex-1 truncate text-sm">
                          {variant.label ?? t('billing.pos.addToBill')}
                        </span>
                        <span className="shrink-0">
                          <PriceLine variant={variant} />
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------ ticket */

function TicketLine({
  line,
  result,
  pos,
  order = 0,
}: {
  line: CartLine
  result: PreviewLine | undefined
  pos: Pos
  /** Position when the line was added: a later line pops in a beat after an earlier one, never on quantity changes. */
  order?: number
}) {
  const { t, i18n } = useTranslation()
  const [manual, setManual] = useState(false)
  const panelId = useId()
  const needsAttention =
    result?.status === 'needs_choice' ||
    result?.status === 'needs_amount' ||
    line.unitPrice !== '' ||
    line.discountAmount !== ''
  const open = manual || needsAttention
  const step = (delta: number) => pos.patchLine(line.key, { quantity: clamp(line.quantity + delta) })
  return (
    <li
      className="pop-in space-y-2 rounded-xl border bg-background p-3"
      style={{ ['--i' as string]: Math.min(order, 4) }}
    >
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-sm font-medium">{line.label}</p>
        <p className="text-sm font-semibold tabular-nums">
          {result?.net_amount ? rupees(result.net_amount, i18n.language) : '—'}
        </p>
      </div>
      <div className="flex items-center gap-2">
        <div
          role="group"
          aria-label={`${t('billing.pos.quantity')}: ${line.label}`}
          className="flex items-center rounded-lg border"
        >
          <button
            type="button"
            aria-label={`${t('billing.pos.decrease')}: ${line.label}`}
            disabled={line.quantity <= 1}
            onClick={() => step(-1)}
            className="grid size-9 place-items-center rounded-l-lg hover:bg-muted disabled:opacity-40"
          >
            <Minus className="size-4" aria-hidden="true" />
          </button>
          <output aria-live="polite" className="w-8 text-center text-sm font-medium tabular-nums">
            {line.quantity}
          </output>
          <button
            type="button"
            aria-label={`${t('billing.pos.increase')}: ${line.label}`}
            disabled={line.quantity >= 99}
            onClick={() => step(1)}
            className="grid size-9 place-items-center rounded-r-lg hover:bg-muted disabled:opacity-40"
          >
            <Plus className="size-4" aria-hidden="true" />
          </button>
        </div>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setManual((value) => !value)}
          className={cn(
            'inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground',
            needsAttention && 'text-[var(--copper)]',
          )}
        >
          <SlidersHorizontal className="size-3.5" aria-hidden="true" />
          {t('billing.pos.adjust')}
        </button>
        <button
          type="button"
          aria-label={`${t('billing.pos.remove')}: ${line.label}`}
          onClick={() => pos.setCart(pos.cart.filter((l) => l.key !== line.key))}
          className="ml-auto grid size-9 place-items-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>
      {open ? (
        <div id={panelId} className="space-y-3 rounded-lg bg-muted/70 p-3 text-sm">
          {result?.status === 'needs_choice' ? (
            <div role="group" className="space-y-1">
              <p>{result.message}</p>
              {result.regular_price ? (
                <CheckField
                  label={t('billing.pos.useRegular', { price: rupees(result.regular_price, i18n.language) })}
                  checked={line.acceptRegular}
                  onChange={(event) => pos.patchLine(line.key, { acceptRegular: event.target.checked })}
                />
              ) : null}
            </div>
          ) : null}
          {result?.status === 'needs_amount' || line.unitPrice !== '' ? (
            <div className="space-y-2">
              {result?.message ? <p>{result.message}</p> : null}
              <FormField
                label={t('billing.pos.enterAmount')}
                inputMode="decimal"
                value={line.unitPrice}
                onChange={(event) => pos.patchLine(line.key, { unitPrice: event.target.value })}
              />
              <FormField
                label={t('billing.pos.enterAmountNote')}
                value={line.priceNote}
                onChange={(event) => pos.patchLine(line.key, { priceNote: event.target.value })}
              />
            </div>
          ) : null}
          <div className="grid gap-2 sm:grid-cols-2">
            <FormField
              label={t('billing.pos.discountAmount')}
              inputMode="decimal"
              value={line.discountAmount}
              onChange={(event) => pos.patchLine(line.key, { discountAmount: event.target.value })}
            />
            {(toPaise(line.discountAmount) ?? 0) > 0 ? (
              <FormField
                label={t('billing.pos.discountReason')}
                value={line.discountReason}
                onChange={(event) => pos.patchLine(line.key, { discountReason: event.target.value })}
              />
            ) : null}
          </div>
        </div>
      ) : null}
    </li>
  )
}

function ProductSales({ pos }: { pos: Pos }) {
  const { t } = useTranslation()
  const products = pos.retail.data ?? []
  return (
    <fieldset className="space-y-3 rounded-xl border border-dashed p-3">
      <legend className="px-1 text-sm font-semibold">{t('billing.pos.productSales')}</legend>
      <p className="text-xs text-muted-foreground">{t('billing.pos.productsHelp')}</p>
      {pos.sales.map((row) => (
        <div key={row.key} className="space-y-2 rounded-lg bg-muted/60 p-2.5">
          {products.length > 0 ? (
            <SelectField
              label={t('billing.pos.pickProduct')}
              value={row.productId}
              onChange={(event) => {
                const picked = products.find((p) => p.id === event.target.value)
                pos.patchSale(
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
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </SelectField>
          ) : null}
          <div className="grid grid-cols-[minmax(0,1fr)_4.5rem] gap-2 sm:grid-cols-[minmax(0,1fr)_4.5rem_6.5rem_auto] sm:items-end">
            <FormField
              label={t('billing.pos.productName')}
              value={row.description}
              maxLength={200}
              onChange={(event) => pos.patchSale(row.key, { description: event.target.value })}
            />
            <FormField
              label={t('billing.pos.quantity')}
              type="number"
              min={1}
              max={99}
              value={row.quantity}
              onChange={(event) => pos.patchSale(row.key, { quantity: clamp(Number(event.target.value) || 1) })}
            />
            <FormField
              label={t('billing.pos.productPrice')}
              inputMode="decimal"
              value={row.unitPrice}
              onChange={(event) => pos.patchSale(row.key, { unitPrice: event.target.value })}
            />
            <button
              type="button"
              aria-label={`${t('billing.pos.removeProduct')}: ${row.description || t('billing.pos.productName')}`}
              onClick={() => pos.setSales(pos.sales.filter((s) => s.key !== row.key))}
              className="grid size-9 place-items-center justify-self-end rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      ))}
      <Button type="button" variant="outline" size="sm" onClick={() => pos.setSales([...pos.sales, nextSaleRow()])}>
        {t('billing.pos.addProductSale')}
      </Button>
    </fieldset>
  )
}

function Totals({ pos }: { pos: Pos }) {
  const { t, i18n } = useTranslation()
  const quote = pos.quote
  if (!quote?.total) return null
  const row = 'flex items-baseline justify-between gap-3'
  return (
    <dl className="space-y-1.5 text-sm tabular-nums">
      <div className={row}>
        <dt className="text-muted-foreground">{t('billing.pos.serviceTotal')}</dt>
        <dd>{rupees(fromPaise(pos.totalPaise === null ? 0 : pos.totalPaise - pos.salesPaise), i18n.language)}</dd>
      </div>
      <div className={row}>
        <dt className="text-muted-foreground">{t('billing.pos.salesTotal')}</dt>
        <dd>{rupees(fromPaise(pos.salesPaise), i18n.language)}</dd>
      </div>
      <div className={row}>
        <dt className="text-muted-foreground">{t('billing.pos.subtotal')}</dt>
        <dd>{rupees(quote.subtotal, i18n.language)}</dd>
      </div>
      <div className={row}>
        <dt className="text-muted-foreground">{t('billing.pos.discountTotal')}</dt>
        <dd>{rupees(quote.discount_total, i18n.language)}</dd>
      </div>
      <div className={cn(row, 'text-xs text-muted-foreground')}>
        <dt>{t('billing.pos.gstIncluded')}</dt>
        <dd>{rupees(quote.tax_total, i18n.language)}</dd>
      </div>
      <div className={cn(row, 'border-t border-dashed pt-2')}>
        <dt className="font-semibold">{t('billing.pos.total')}</dt>
        <dd className="text-2xl font-semibold tracking-tight">{rupees(quote.total, i18n.language)}</dd>
      </div>
    </dl>
  )
}

function Ticket({ pos }: { pos: Pos }) {
  const { t } = useTranslation()
  const quote = pos.quote
  const itemCount = pos.cart.length + pos.sales.length
  const customerName =
    pos.customer?.kind === 'existing' ? pos.customer.customer.full_name : pos.customer?.fullName.trim() || null
  return (
    <aside
      id="pos-ticket"
      aria-label={t('billing.pos.cart')}
      className="overflow-hidden rounded-2xl border bg-card shadow-card lg:sticky lg:top-3 lg:flex lg:max-h-[calc(100svh-6rem)] lg:flex-col"
    >
      <header className="flex items-center gap-3 bg-sidebar px-4 py-3 text-sidebar-accent-foreground">
        <ReceiptText className="size-5 text-sidebar-primary" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold">{t('billing.pos.cart')}</h2>
          <p className="truncate text-xs text-sidebar-foreground/70">
            {customerName ?? t('billing.pos.noCustomerYet')}
          </p>
        </div>
        {itemCount > 0 ? (
          <span className="rounded-full bg-sidebar-primary px-2.5 py-0.5 text-xs font-semibold text-sidebar-primary-foreground tabular-nums">
            {t('billing.pos.items', { count: itemCount })}
          </span>
        ) : null}
      </header>

      <div className="space-y-4 p-4 lg:flex-1 lg:overflow-y-auto">
        {pos.cart.length === 0 && pos.sales.length === 0 ? (
          <div className="rounded-xl border border-dashed p-6 text-center">
            <ReceiptText className="mx-auto mb-2 size-8 text-muted-foreground/60" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">{t('billing.pos.emptyCart')}</p>
          </div>
        ) : null}

        {pos.cart.length > 0 ? (
          <ul className="space-y-2">
            {pos.cart.map((line, index) => (
              <TicketLine
                key={line.key}
                line={line}
                result={quote?.lines.find((l) => l.index === index)}
                pos={pos}
                order={index}
              />
            ))}
          </ul>
        ) : null}

        <ProductSales pos={pos} />

        {quote && quote.issues.length > 0 ? (
          <div
            role="alert"
            className="space-y-1 rounded-xl border border-[var(--copper)]/50 bg-[var(--copper)]/10 p-3 text-sm"
          >
            <strong>{t('billing.pos.blocked')}</strong>
            <ul className="list-disc pl-5">
              {quote.issues.map((issue, index) => (
                <li key={`${issue.code}-${index}`}>{issue.message}</li>
              ))}
            </ul>
          </div>
        ) : null}

        <Totals pos={pos} />

        {quote?.total ? (
          <div className="space-y-3 rounded-xl bg-muted/60 p-3">
            <PaymentRows rows={pos.rows} onChange={pos.setRows} dueInPaise={pos.totalPaise} />
            {pos.allowBalance ? <p className="text-xs text-muted-foreground">{t('billing.pos.balanceNote')}</p> : null}
            {!pos.paymentOk && pos.rows.length > 0 && !pos.allowBalance ? (
              <p className="text-sm text-destructive">{t('billing.pos.mustMatch')}</p>
            ) : null}
          </div>
        ) : null}

        {quote?.total ? (
          <details className="rounded-2xl border bg-card p-4 shadow-card">
            <summary className="cursor-pointer text-sm font-medium">{t('billing.pos.moreDetails')}</summary>
            <div className="mt-3 space-y-3">
              <FormField
                label={t('billing.pos.note')}
                value={pos.note}
                onChange={(event) => pos.setNote(event.target.value)}
              />
              <FormField
                label={t('billing.pos.clientFeedback')}
                value={pos.feedback}
                maxLength={1000}
                onChange={(event) => pos.setFeedback(event.target.value)}
              />
              <FormField
                label={t('billing.pos.clientSource')}
                value={pos.source}
                maxLength={120}
                onChange={(event) => pos.setSource(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('billing.pos.clientHelp')}</p>
            </div>
          </details>
        ) : null}

        <FormError error={pos.failure} />
        {pos.failure instanceof ApiError && pos.failure.issues.length > 0 ? (
          <ul className="list-disc pl-5 text-sm text-destructive">
            {pos.failure.issues.map((issue, index) => (
              <li key={`${issue.code}-${index}`}>{issue.message ?? issue.code}</li>
            ))}
          </ul>
        ) : null}
      </div>

      <footer className="border-t bg-card p-4">
        <Button
          className="h-11 w-full text-base font-semibold"
          disabled={!pos.canIssue}
          onClick={() => void pos.issue()}
        >
          {pos.busy ? t('billing.pos.issuing') : t('billing.pos.issue')}
        </Button>
      </footer>
    </aside>
  )
}

/* ------------------------------------------------------------------ phone summary bar */

function PhoneSummary({ pos }: { pos: Pos }) {
  const { t, i18n } = useTranslation()
  const itemCount = pos.cart.length + pos.sales.length
  // The summary is only useful while the ticket is off-screen; once it is in view the bar would cover its buttons.
  const [ticketInView, setTicketInView] = useState(false)
  useEffect(() => {
    const ticket = document.getElementById('pos-ticket')
    if (!ticket || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(([entry]) => setTicketInView(entry?.isIntersecting ?? false), {
      // "in view" means the ticket has reached the upper part of the screen, so a peeking header still shows the total
      rootMargin: '0px 0px -55% 0px',
      threshold: 0,
    })
    observer.observe(ticket)
    return () => observer.disconnect()
  }, [])
  if (itemCount === 0 || ticketInView) return null
  return (
    <div className="fixed inset-x-3 bottom-[calc(6rem+env(safe-area-inset-bottom))] z-20 flex items-center gap-3 rounded-xl md:right-6 md:bottom-6 md:left-[6.5rem] md:mx-auto md:max-w-xl bg-sidebar px-4 py-2.5 text-sidebar-accent-foreground shadow-overlay lg:hidden">
      <span className="text-sm tabular-nums">{t('billing.pos.items', { count: itemCount })}</span>
      <span className="ml-auto text-base font-semibold tabular-nums">
        {pos.quote?.total ? rupees(pos.quote.total, i18n.language) : '—'}
      </span>
      <button
        type="button"
        onClick={() => document.getElementById('pos-ticket')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
        className="min-h-9 rounded-lg bg-sidebar-primary px-3 text-sm font-semibold text-sidebar-primary-foreground"
      >
        {t('billing.pos.viewTicket')}
      </button>
    </div>
  )
}

/* ------------------------------------------------------------------ receipt */

function Receipt({ pos }: { pos: Pos }) {
  const { t, i18n } = useTranslation()
  const invoice = pos.done!
  return (
    <section aria-live="polite" className="mx-auto max-w-md space-y-4 py-4">
      <div className="overflow-hidden rounded-2xl border bg-card shadow-raised">
        <div className="flex flex-col items-center gap-2 bg-sidebar px-6 py-8 text-center text-sidebar-accent-foreground">
          <span className="grid size-14 place-items-center rounded-full bg-sidebar-primary text-sidebar-primary-foreground">
            <CircleCheck className="size-8" aria-hidden="true" />
          </span>
          <h1 className="text-2xl">{t('billing.pos.issued', { number: invoice.invoice_number })}</h1>
        </div>
        <div className="space-y-4 border-t border-dashed p-6 text-center">
          <p className="text-3xl font-semibold tracking-tight tabular-nums">{rupees(invoice.total, i18n.language)}</p>
          <p className="text-sm text-muted-foreground">
            {t('billing.pos.issuedDetail', {
              total: rupees(invoice.total, i18n.language),
              status: t(`billing.paymentStatus.${invoice.payment_status}`),
            })}
          </p>
          <div className="flex flex-wrap justify-center gap-2 pt-2">
            <Button className="h-10" onClick={() => void pos.openPdf(invoice)}>
              {t('billing.pos.openPdf')}
            </Button>
            <Button className="h-10" variant="outline" onClick={pos.reset}>
              {t('billing.pos.newBill')}
            </Button>
          </div>
          <FormError error={pos.failure} />
        </div>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------ page */

/** The point of sale: a service menu beside a ticket. Every figure and rule comes from `usePos`. */
export function PosPage() {
  const { t } = useTranslation()
  useDocumentTitle('billing.nav.newBill')
  const pos = usePos()
  const compact = useMediaQuery('(max-width: 1023px)')

  if (!pos.branchId) {
    return (
      <section className="mx-auto max-w-lg space-y-3 py-10 text-center">
        <span className="mx-auto grid size-12 place-items-center rounded-full bg-accent text-accent-foreground">
          <Store className="size-6" aria-hidden="true" />
        </span>
        <h1 className="text-3xl">{t('billing.pos.title')}</h1>
        <p role="status" className="text-muted-foreground">
          {t('billing.chooseBranchHelp')}
        </p>
      </section>
    )
  }

  if (pos.done) return <Receipt pos={pos} />

  return (
    <section className={cn('space-y-4', compact && pos.cart.length + pos.sales.length > 0 && 'pb-16')}>
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div className="space-y-1">
          <h1 className="text-3xl md:text-4xl">{t('billing.pos.title')}</h1>
          <p className="max-w-2xl text-sm text-muted-foreground">{t('billing.pos.description')}</p>
        </div>
        <p className="inline-flex items-center gap-2 rounded-full border bg-card px-3 py-1.5 text-sm font-medium">
          <span aria-hidden="true" className="size-2 rounded-full bg-primary" />
          {t('billing.pos.branch', { name: pos.selectedBranch?.name ?? '' })}
        </p>
      </header>

      {pos.catalogue.data && !pos.catalogue.data.tax_configured ? (
        <div role="alert" className="rounded-xl border border-destructive/50 bg-destructive/5 p-3 text-sm">
          <strong>{t('billing.taxMissingTitle')}</strong>
          <p>{t('billing.taxMissingBody')}</p>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_26rem] xl:grid-cols-[minmax(0,1fr)_29rem]">
        <div className="min-w-0 space-y-4">
          <CustomerPicker organizationId={pos.org} value={pos.customer} onChange={pos.setCustomer} />
          {pos.customerId && pos.catalogue.data ? (
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <span
                className={cn(
                  'rounded-full px-2.5 py-0.5 text-xs font-semibold',
                  pos.catalogue.data.is_member ? 'bg-primary text-primary-foreground' : 'border bg-card',
                )}
              >
                {pos.catalogue.data.is_member ? t('billing.member') : t('billing.notMember')}
              </span>
              {pos.catalogue.data.is_member ? t('billing.memberHelp') : null}
              {pos.catalogue.data.card_not_valid_here ? t('billing.cardNotValidHere') : null}
            </p>
          ) : null}
          <ServiceMenu pos={pos} />
        </div>
        <Ticket pos={pos} />
      </div>

      {compact ? <PhoneSummary pos={pos} /> : null}
    </section>
  )
}

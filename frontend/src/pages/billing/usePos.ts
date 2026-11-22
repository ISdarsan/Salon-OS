import { useMemo, useRef, useState } from 'react'
import { toPayments, type PaymentRow } from '@/lib/paymentRows'
import type { CustomerChoice } from '@/components/scheduling/pickers'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { sumPaise, toPaise } from '@/lib/decimal'
import { billingApi, newIdempotencyKey } from '@/services/billingService'
import { inventoryApi } from '@/services/inventoryService'
import type { Invoice, InvoiceInput, LineInput, PosVariant } from '@/types/billing'

export interface CartLine {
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

export interface SaleRow {
  key: string
  description: string
  quantity: number
  unitPrice: string
  /** Set when the row was picked from the retail catalogue; links the sale to stock. */
  productId: string
}

let lineCounter = 0

export function nextSaleRow(): SaleRow {
  return { key: `sale-${(lineCounter += 1)}`, description: '', quantity: 1, unitPrice: '', productId: '' }
}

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

/**
 * Everything the point of sale knows and does: the customer, the cart, the server-priced quote, payments and issuing.
 * Both presentations of the POS use this one hook, so the money rules live in exactly one place and a redesign can
 * never change a price, a payment check or the idempotency of issuing.
 */
export function usePos() {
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

  const services = (catalogue.data?.services ?? []).filter((service) =>
    service.name.toLowerCase().includes(search.trim().toLowerCase()),
  )

  return {
    org,
    branchId,
    selectedBranch,
    customer,
    setCustomer,
    customerId,
    cart,
    setCart,
    rows,
    setRows,
    sales,
    setSales,
    note,
    setNote,
    feedback,
    setFeedback,
    source,
    setSource,
    search,
    setSearch,
    busy,
    failure,
    done,
    retail,
    catalogue,
    quote,
    totalPaise,
    paidPaise,
    salesPaise,
    allowBalance,
    paymentOk,
    canIssue,
    issue,
    reset,
    patchLine,
    patchSale,
    addVariant,
    openPdf,
    services,
  }
}

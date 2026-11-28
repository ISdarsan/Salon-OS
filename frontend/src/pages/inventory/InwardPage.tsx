import { useRef, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { FormShell } from '@/components/inventory/FormShell'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { LinesEditor } from '@/components/inventory/LinesEditor'
import { buildLines, newRow, type Row } from '@/lib/inventoryRows'
import { NeedBranch, PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useBranchProducts } from '@/components/inventory/useProducts'
import { useInv } from '@/components/inventory/useInv'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'

const today = () => new Date().toISOString().slice(0, 10)

function InwardForm({ branchId }: { branchId: string }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const [params] = useSearchParams()
  const products = useBranchProducts(branchId)
  const orders = useResource(
    (signal) => inventoryApi.purchaseOrders(org, { branch_id: branchId, status: 'ordered', limit: 100 }, signal),
    [org, branchId],
    !!org,
  )
  const [orderId, setOrderId] = useState(params.get('order') ?? '')
  const [reference, setReference] = useState('')
  const [receivedOn, setReceivedOn] = useState(today())
  const [rows, setRows] = useState<Row[]>([newRow()])
  const [lastKey, setLastKey] = useState<string | null>(null)
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const action = useAction()
  const order = orders.data?.items.find((o) => o.id === orderId)
  const lines = buildLines(rows, true, true)

  const fillFromOrder = (id: string) => {
    setOrderId(id)
    const next = orders.data?.items.find((o) => o.id === id)
    if (next) {
      setRows(
        next.lines.map((line) => ({
          ...newRow(),
          productId: line.product_id,
          quantity: line.outstanding_base_quantity.replace(/\.?0+$/, ''),
          unit: line.base_unit as Row['unit'],
        })),
      )
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!lines) return
    const body: Record<string, unknown> = {
      received_on: receivedOn,
      ...(reference.trim() ? { reference: reference.trim() } : {}),
      ...(order
        ? {
            purchase_order_id: order.id,
            lines: lines.map((line, index) => ({
              ...line,
              purchase_order_line_id: order.lines.find((l) => l.product_id === rows[index]?.productId)?.id,
            })),
          }
        : { lines }),
    }
    const json = JSON.stringify(body)
    if (keyRef.current?.body !== json) keyRef.current = { body: json, key: newIdempotencyKey() }
    void action.run(async () => {
      await inventoryApi.createReceipt(org, branchId, body, keyRef.current?.key ?? '')
      setLastKey(keyRef.current?.key ?? null)
      setRows([newRow()])
      keyRef.current = null
      products.reload()
    })
  }

  return (
    <FormShell
      onSubmit={submit}
      details={
        <div className="grid gap-3 md:grid-cols-3">
          <SelectField
            label={t('inventory.inward.order')}
            value={orderId}
            onChange={(event) => fillFromOrder(event.target.value)}
          >
            <option value="">{t('inventory.inward.noOrder')}</option>
            {(orders.data?.items ?? []).map((o) => (
              <option key={o.id} value={o.id}>
                {(o.reference ?? o.id.slice(0, 8)) + ' · ' + (o.supplier_name ?? '')}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('inventory.inward.reference')}
            value={reference}
            maxLength={80}
            onChange={(event) => setReference(event.target.value)}
          />
          <FormField
            label={t('inventory.inward.receivedOn')}
            type="date"
            max={today()}
            value={receivedOn}
            onChange={(event) => setReceivedOn(event.target.value)}
          />
        </div>
      }
      lines={<LinesEditor rows={rows} onChange={setRows} products={products.data?.items ?? []} batch cost />}
      aside={
        <>
          <p className="text-xs text-muted-foreground">{t('inventory.inward.help')}</p>
          <FormError error={action.failure} />
          {action.done && lastKey ? (
            <p role="status" className="text-sm">
              {t('inventory.inward.done')}
            </p>
          ) : null}
          <Button type="submit" disabled={action.busy || !lines}>
            {t('inventory.inward.confirm')}
          </Button>
        </>
      }
    />
  )
}

/** Goods received: the only way a purchase raises stock. */
export function InwardPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.inward')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.inward.title')} description={t('inventory.inward.description')} />
      <NeedBranch>{(branchId) => <InwardForm key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

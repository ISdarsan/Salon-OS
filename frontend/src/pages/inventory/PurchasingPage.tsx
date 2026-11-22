import { ClipboardList } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormShell } from '@/components/inventory/FormShell'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { LinesEditor } from '@/components/inventory/LinesEditor'
import { buildLines, newRow, type Row } from '@/lib/inventoryRows'
import { NeedBranch, PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useBranchProducts } from '@/components/inventory/useProducts'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { qty } from '@/lib/units'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'

function NewOrder({ branchId, onCreated }: { branchId: string; onCreated: () => void }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const products = useBranchProducts(branchId)
  const suppliers = useResource((signal) => inventoryApi.suppliers(org, signal), [org], !!org)
  const [supplier, setSupplier] = useState('')
  const [reference, setReference] = useState('')
  const [place, setPlace] = useState(false)
  const [rows, setRows] = useState<Row[]>([newRow()])
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const action = useAction()
  const lines = buildLines(rows, false, true)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!lines || !supplier) return
    const body = { supplier_id: supplier, place, ...(reference.trim() ? { reference: reference.trim() } : {}), lines }
    const json = JSON.stringify(body)
    if (keyRef.current?.body !== json) keyRef.current = { body: json, key: newIdempotencyKey() }
    void action.run(async () => {
      await inventoryApi.createPo(org, branchId, body, keyRef.current?.key ?? '')
      setRows([newRow()])
      setReference('')
      keyRef.current = null
      onCreated()
    })
  }
  return (
    <FormShell
      onSubmit={submit}
      title={t('inventory.purchasing.newOrder')}
      details={
        <div className="grid gap-3 md:grid-cols-2">
          <SelectField
            label={t('inventory.purchasing.supplier')}
            value={supplier}
            onChange={(event) => setSupplier(event.target.value)}
          >
            <option value="">{t('inventory.purchasing.chooseSupplier')}</option>
            {(suppliers.data?.items ?? [])
              .filter((s) => s.status === 'active')
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
          </SelectField>
          <FormField
            label={t('inventory.purchasing.reference')}
            value={reference}
            maxLength={80}
            onChange={(event) => setReference(event.target.value)}
          />
        </div>
      }
      lines={<LinesEditor rows={rows} onChange={setRows} products={products.data?.items ?? []} cost />}
      aside={
        <>
          <CheckField
            label={t('inventory.purchasing.placeNow')}
            checked={place}
            onChange={(event) => setPlace(event.target.checked)}
          />
          <p className="text-xs text-muted-foreground">{t('inventory.purchasing.help')}</p>
          <FormError error={action.failure} />
          <Button type="submit" disabled={action.busy || !lines || !supplier}>
            {t('inventory.purchasing.create')}
          </Button>
        </>
      }
    />
  )
}

function Orders({ branchId }: { branchId: string }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const list = useResource(
    (signal) => inventoryApi.purchaseOrders(org, { branch_id: branchId, limit: 50 }, signal),
    [org, branchId],
    !!org,
  )
  const act = useAction()
  const canBuy = permissions.can(Perm.INVENTORY_PURCHASE_CREATE, branchId)
  const canReceive = permissions.can(Perm.INVENTORY_RECEIVE, branchId)
  return (
    <div className="space-y-6">
      {canBuy ? <NewOrder branchId={branchId} onCreated={list.reload} /> : null}
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={ClipboardList}
        emptyTitle={t('inventory.purchasing.emptyTitle')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(page) => (
          <SimpleTable
            columns={[
              t('inventory.purchasing.reference'),
              t('inventory.purchasing.supplier'),
              t('inventory.cols.state'),
              t('inventory.purchasing.received'),
              '',
            ]}
          >
            {page.items.map((o) => (
              <tr key={o.id} className="border-b align-top last:border-0">
                <Td>
                  {o.reference ?? o.id.slice(0, 8)}
                  <span className="block text-xs text-muted-foreground">
                    {o.lines.map((l) => `${l.product_name} ${qty(l.base_quantity)} ${l.base_unit}`).join('; ')}
                  </span>
                </Td>
                <Td>{o.supplier_name ?? '—'}</Td>
                <Td>
                  <Badge variant="outline">{t(`inventory.poStatus.${o.status}`)}</Badge>
                </Td>
                <Td>{t(`inventory.fulfilment.${o.fulfilment}`)}</Td>
                <Td>
                  <span className="flex flex-wrap gap-1">
                    {o.status === 'draft' && canBuy ? (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() =>
                          void act.run(async () => {
                            await inventoryApi.placePo(org, o.id)
                            list.reload()
                          })
                        }
                      >
                        {t('inventory.purchasing.place')}
                      </Button>
                    ) : null}
                    {o.status === 'ordered' && canReceive ? (
                      <Button size="sm" variant="outline" render={<Link to={`/inventory/inward?order=${o.id}`} />}>
                        {t('inventory.purchasing.receive')}
                      </Button>
                    ) : null}
                    {o.status !== 'cancelled' && canBuy && o.fulfilment === 'none' ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          const why = window.prompt(t('inventory.purchasing.cancelPrompt'))
                          if (why && why.trim().length >= 3)
                            void act.run(async () => {
                              await inventoryApi.cancelPo(org, o.id, why.trim())
                              list.reload()
                            })
                        }}
                      >
                        {t('inventory.purchasing.cancel')}
                      </Button>
                    ) : null}
                  </span>
                </Td>
              </tr>
            ))}
          </SimpleTable>
        )}
      </DataBoundary>
    </div>
  )
}

/** Purchase orders. An order never changes stock: goods received (Stock inward) do. */
export function PurchasingPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.purchasing')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.purchasing.title')} description={t('inventory.purchasing.description')} />
      <NeedBranch>{(branchId) => <Orders key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

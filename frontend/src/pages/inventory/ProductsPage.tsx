import { Package } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useInv } from '@/components/inventory/useInv'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { FilterBar } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'

/** The product catalogue (every product) or, in `stock` mode, only what is held at the chosen branch. */
export function InventoryProductsPage({ mode }: { mode: 'catalogue' | 'stock' }) {
  const { t } = useInv()
  useDocumentTitle(mode === 'stock' ? 'inventory.nav.stock' : 'inventory.nav.products')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('')
  const [state, setState] = useState('')
  const [offset, setOffset] = useState(0)
  const list = useResource(
    (signal) =>
      inventoryApi.products(
        org,
        {
          limit: 25,
          offset,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
          ...(q.trim() ? { q: q.trim() } : {}),
          ...(kind ? { kind } : {}),
          ...(state ? { state } : {}),
          ...(mode === 'stock' ? { in_stock_only: 'true' } : {}),
        },
        signal,
      ),
    [org, selectedBranchId, q, kind, state, offset, mode],
    !!org,
  )
  const reset = () => setOffset(0)
  return (
    <section className="space-y-5">
      <PageHeader
        title={t(mode === 'stock' ? 'inventory.stock.title' : 'inventory.products.title')}
        description={t(mode === 'stock' ? 'inventory.stock.description' : 'inventory.products.description')}
      />
      <FilterBar>
        <FormField
          label={t('inventory.common.search')}
          value={q}
          onChange={(event) => {
            setQ(event.target.value)
            reset()
          }}
        />
        <SelectField
          label={t('inventory.cols.kind')}
          value={kind}
          onChange={(event) => {
            setKind(event.target.value)
            reset()
          }}
        >
          <option value="">{t('inventory.common.all')}</option>
          <option value="consumable">{t('inventory.kind.consumable')}</option>
          <option value="retail">{t('inventory.kind.retail')}</option>
        </SelectField>
        <SelectField
          label={t('inventory.cols.state')}
          value={state}
          onChange={(event) => {
            setState(event.target.value)
            reset()
          }}
        >
          <option value="">{t('inventory.common.all')}</option>
          <option value="low">{t('inventory.flags.low')}</option>
          <option value="negative">{t('inventory.flags.negative')}</option>
        </SelectField>
      </FilterBar>
      {!selectedBranchId ? (
        <p className="text-sm text-muted-foreground">{t('inventory.common.allBranchesNote')}</p>
      ) : null}
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Package}
        emptyTitle={t('inventory.products.emptyTitle')}
        emptyDescription={t('inventory.products.emptyDescription')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(page) => (
          <>
            <SimpleTable
              className="max-sm:[&_td:nth-child(2)]:hidden max-sm:[&_td:nth-child(4)]:hidden max-sm:[&_th:nth-child(2)]:hidden max-sm:[&_th:nth-child(4)]:hidden"
              columns={[
                t('inventory.cols.product'),
                t('inventory.cols.kind'),
                t('inventory.cols.stock'),
                t('inventory.cols.minimum'),
                t('inventory.cols.state'),
              ]}
            >
              {page.items.map((row) => (
                <tr key={row.product_id} className="border-b last:border-0">
                  <Td>
                    <Link
                      className="font-medium underline-offset-4 hover:underline"
                      to={`/inventory/products/${row.product_id}`}
                    >
                      {row.product_name}
                    </Link>
                    {row.brand ? <span className="block text-xs text-muted-foreground">{row.brand}</span> : null}
                  </Td>
                  <Td>{t(row.kind === 'retail' ? 'inventory.kind.retail' : 'inventory.kind.consumable')}</Td>
                  <Td right>
                    {qty(row.quantity)} {row.base_unit}
                    {Number(row.min_stock ?? 0) > 0 && Number(row.quantity) >= 0 ? (
                      <span
                        className="mt-1.5 ml-auto block h-1 w-20 overflow-hidden rounded-full bg-muted"
                        aria-hidden="true"
                      >
                        <span
                          className={`meter-fill block h-full rounded-full ${row.is_low ? 'bg-[var(--copper)]' : 'bg-primary'}`}
                          style={{ width: `${Math.min(1, Number(row.quantity) / Number(row.min_stock)) * 100}%` }}
                        />
                      </span>
                    ) : null}
                  </Td>
                  <Td right>{row.min_stock ? qty(row.min_stock) : '—'}</Td>
                  <Td>
                    <span className="flex flex-wrap gap-1">
                      {row.is_negative ? <Badge variant="destructive">{t('inventory.flags.negative')}</Badge> : null}
                      {row.is_low ? <Badge variant="outline">{t('inventory.flags.low')}</Badge> : null}
                      {Number(row.expired_quantity) > 0 ? (
                        <Badge variant="destructive">{t('inventory.flags.expired')}</Badge>
                      ) : null}
                      {!row.is_available ? <Badge variant="outline">{t('inventory.flags.unavailable')}</Badge> : null}
                    </span>
                  </Td>
                </tr>
              ))}
            </SimpleTable>
            <div className="flex items-center justify-between text-sm">
              <span>{t('inventory.common.count', { n: page.total })}</span>
              <span className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - 25))}
                >
                  {t('inventory.common.previous')}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={offset + 25 >= page.total}
                  onClick={() => setOffset(offset + 25)}
                >
                  {t('inventory.common.next')}
                </Button>
              </span>
            </div>
          </>
        )}
      </DataBoundary>
    </section>
  )
}

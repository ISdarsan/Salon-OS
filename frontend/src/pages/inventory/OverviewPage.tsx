import { Boxes } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'
import type { Level } from '@/types/inventory'

function Stat({ label, value, tone }: { label: string; value: number | string; tone?: 'warn' }) {
  return (
    <div className="rounded-xl border p-4">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p
        className={`text-2xl font-semibold tabular-nums ${tone === 'warn' && Number(value) > 0 ? 'text-destructive' : ''}`}
      >
        {value}
      </p>
    </div>
  )
}

function LevelList({ title, rows, empty }: { title: string; rows: Level[]; empty: string }) {
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="divide-y rounded-xl border text-sm">
          {rows.slice(0, 8).map((row) => (
            <li key={row.product_id} className="flex justify-between gap-3 px-3 py-2">
              <Link className="underline-offset-4 hover:underline" to={`/inventory/products/${row.product_id}`}>
                {row.product_name}
              </Link>
              <span className="tabular-nums">
                {qty(row.quantity)} {row.base_unit}
                {row.min_stock ? ` / min ${qty(row.min_stock)}` : ''}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** Stock at a glance for the chosen branch (or all the branches the person may see). */
export function OverviewPage() {
  const { t, lang } = useInv()
  useDocumentTitle('inventory.nav.overview')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const data = useResource(
    (signal) => inventoryApi.overview(org, selectedBranchId, signal),
    [org, selectedBranchId],
    !!org,
  )
  return (
    <section className="space-y-6">
      <PageHeader title={t('inventory.overview.title')} description={t('inventory.overview.description')} />
      <DataBoundary
        resource={data}
        isEmpty={() => false}
        emptyTitle=""
        emptyIcon={Boxes}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(d) => (
          <>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label={t('inventory.overview.tracked')} value={d.products_tracked} />
              <Stat label={t('inventory.overview.withStock')} value={d.products_with_stock} />
              <Stat label={t('inventory.overview.low')} value={d.low_stock.length} tone="warn" />
              <Stat label={t('inventory.overview.negative')} value={d.negative_stock.length} tone="warn" />
              <Stat label={t('inventory.overview.expired')} value={d.expired_batches.length} tone="warn" />
              <Stat label={t('inventory.overview.expiringSoon')} value={d.expiring_soon.length} />
              <Stat label={t('inventory.overview.receipts')} value={d.receipts_last_30_days.receipts} />
              <Stat label={t('inventory.overview.pendingSales')} value={d.pending_retail_postings} tone="warn" />
            </div>
            <p className="text-sm text-muted-foreground">{t('inventory.overview.thresholdNote')}</p>
            <div className="grid gap-6 lg:grid-cols-2">
              <LevelList
                title={t('inventory.overview.lowTitle')}
                rows={d.low_stock}
                empty={t('inventory.overview.noneLow')}
              />
              <LevelList
                title={t('inventory.overview.negativeTitle')}
                rows={d.negative_stock}
                empty={t('inventory.overview.noneNegative')}
              />
            </div>
            <section className="space-y-2">
              <h2 className="text-lg font-semibold">{t('inventory.overview.consumption')}</h2>
              {d.consumption_last_30_days.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('inventory.overview.noConsumption')}</p>
              ) : (
                <SimpleTable columns={[t('inventory.cols.product'), t('inventory.cols.quantity')]}>
                  {d.consumption_last_30_days.map((row) => (
                    <tr key={row.product_id} className="border-b last:border-0">
                      <Td>{row.product_name}</Td>
                      <Td right>
                        {qty(row.quantity)} {row.unit}
                      </Td>
                    </tr>
                  ))}
                </SimpleTable>
              )}
            </section>
            <section className="space-y-2">
              <h2 className="text-lg font-semibold">{t('inventory.overview.recent')}</h2>
              {d.recent_movements.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('inventory.overview.noMovements')}</p>
              ) : (
                <SimpleTable
                  columns={[
                    t('inventory.cols.when'),
                    t('inventory.cols.product'),
                    t('inventory.cols.type'),
                    t('inventory.cols.quantity'),
                    t('inventory.cols.by'),
                  ]}
                >
                  {d.recent_movements.map((m) => (
                    <tr key={m.id} className="border-b last:border-0">
                      <Td>{formatDateTime(m.occurred_at, lang)}</Td>
                      <Td>{m.product_name}</Td>
                      <Td>
                        <Badge variant="outline">{m.movement_type}</Badge>
                      </Td>
                      <Td right>
                        {qty(m.quantity)} {m.unit}
                      </Td>
                      <Td>{m.actor_name ?? '—'}</Td>
                    </tr>
                  ))}
                </SimpleTable>
              )}
            </section>
            {d.branches.length > 1 ? (
              <section className="space-y-2">
                <h2 className="text-lg font-semibold">{t('inventory.overview.branches')}</h2>
                <SimpleTable
                  columns={[
                    t('inventory.cols.branch'),
                    t('inventory.overview.withStock'),
                    t('inventory.overview.low'),
                    t('inventory.overview.negative'),
                    t('inventory.overview.expired'),
                  ]}
                >
                  {d.branches.map((b) => (
                    <tr key={b.branch_id} className="border-b last:border-0">
                      <Td>{b.branch_name}</Td>
                      <Td right>{b.products_with_stock}</Td>
                      <Td right>{b.low_stock}</Td>
                      <Td right>{b.negative_stock}</Td>
                      <Td right>{b.expired_batches}</Td>
                    </tr>
                  ))}
                </SimpleTable>
              </section>
            ) : null}
          </>
        )}
      </DataBoundary>
    </section>
  )
}

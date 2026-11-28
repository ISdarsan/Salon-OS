import {
  Boxes,
  CalendarX,
  CircleAlert,
  CircleCheck,
  Hourglass,
  PackageCheck,
  ReceiptText,
  Truck,
  TrendingDown,
  type LucideIcon,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { MetricTile, SectionHeading, Surface } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'
import type { Level } from '@/types/inventory'

function Stat({
  label,
  value,
  tone,
  icon,
  to,
  order,
}: {
  label: string
  value: number | string
  tone?: 'warn'
  icon: LucideIcon
  to?: string
  order: number
}) {
  // Copper only when there is something to look at; a quiet zero stays quiet.
  const warn = tone === 'warn' && Number(value) > 0
  return (
    <MetricTile
      label={label}
      value={value}
      icon={icon}
      tone={warn ? 'warn' : 'neutral'}
      order={order}
      {...(to ? { to } : {})}
    />
  )
}

function LevelList({ title, rows, empty }: { title: string; rows: Level[]; empty: string }) {
  return (
    <Surface title={title}>
      {rows.length === 0 ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <CircleCheck className="size-4 text-primary" aria-hidden="true" />
          {empty}
        </p>
      ) : (
        <ul className="-mx-2 space-y-0.5 text-sm">
          {rows.slice(0, 8).map((row) => {
            const min = Number(row.min_stock ?? 0)
            const have = Number(row.quantity)
            // geometry only: how far up to its minimum this product is; the figures beside it are the real values
            const share = min > 0 && have >= 0 ? Math.min(1, have / min) : null
            return (
              <li key={row.product_id}>
                <Link
                  className="block rounded-xl px-2 py-2 transition-colors hover:bg-muted/70 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  to={`/inventory/products/${row.product_id}`}
                >
                  <span className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 truncate font-medium">{row.product_name}</span>
                    <span className="shrink-0 text-muted-foreground tabular-nums">
                      {qty(row.quantity)} {row.base_unit}
                      {row.min_stock ? ` / min ${qty(row.min_stock)}` : ''}
                    </span>
                  </span>
                  {share !== null ? (
                    <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                      <span
                        className="meter-fill block h-full rounded-full bg-[var(--copper)]"
                        style={{ width: `${share * 100}%` }}
                      />
                    </span>
                  ) : null}
                </Link>
              </li>
            )
          })}
        </ul>
      )}
    </Surface>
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
              <Stat
                order={0}
                icon={Boxes}
                to="/inventory/products"
                label={t('inventory.overview.tracked')}
                value={d.products_tracked}
              />
              <Stat
                order={1}
                icon={PackageCheck}
                to="/inventory/stock"
                label={t('inventory.overview.withStock')}
                value={d.products_with_stock}
              />
              <Stat
                order={2}
                icon={TrendingDown}
                to="/inventory/stock"
                label={t('inventory.overview.low')}
                value={d.low_stock.length}
                tone="warn"
              />
              <Stat
                order={3}
                icon={CircleAlert}
                to="/inventory/stock"
                label={t('inventory.overview.negative')}
                value={d.negative_stock.length}
                tone="warn"
              />
              <Stat
                order={4}
                icon={CalendarX}
                to="/inventory/expiry"
                label={t('inventory.overview.expired')}
                value={d.expired_batches.length}
                tone="warn"
              />
              <Stat
                order={5}
                icon={Hourglass}
                to="/inventory/expiry"
                label={t('inventory.overview.expiringSoon')}
                value={d.expiring_soon.length}
              />
              <Stat
                order={6}
                icon={Truck}
                to="/inventory/inward"
                label={t('inventory.overview.receipts')}
                value={d.receipts_last_30_days.receipts}
              />
              <Stat
                order={7}
                icon={ReceiptText}
                label={t('inventory.overview.pendingSales')}
                value={d.pending_retail_postings}
                tone="warn"
              />
            </div>
            <p className="max-w-3xl text-sm text-muted-foreground">{t('inventory.overview.thresholdNote')}</p>
            <div className="grid gap-4 lg:grid-cols-2">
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
            <section className="space-y-3">
              <SectionHeading>{t('inventory.overview.consumption')}</SectionHeading>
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
            <section className="space-y-3">
              <SectionHeading>{t('inventory.overview.recent')}</SectionHeading>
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

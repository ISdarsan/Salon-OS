import { useState, type FormEvent } from 'react'
import { useParams } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { SectionHeading, Surface } from '@/components/ui/surface'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'
import type { Profile } from '@/types/inventory'

function ProfileForm({
  org,
  productId,
  retail,
  profile,
}: {
  org: string
  productId: string
  retail: boolean
  profile: Profile | null
}) {
  const { t } = useInv()
  const [category, setCategory] = useState(profile?.category ?? '')
  const [expiry, setExpiry] = useState(profile?.tracks_expiry ?? false)
  const [price, setPrice] = useState(profile?.retail_price ?? '')
  const action = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void action.run(async () => {
      await inventoryApi.saveProfile(org, productId, {
        tracks_expiry: expiry,
        ...(category.trim() ? { category: category.trim() } : { clear: ['category'] }),
        ...(retail && price.trim() ? { retail_price: price.trim() } : {}),
      })
    })
  }
  return (
    <form onSubmit={submit} className="max-w-xl space-y-3">
      <h2 className="text-lg font-semibold">{t('inventory.detail.facts')}</h2>
      <FormField
        label={t('inventory.detail.category')}
        value={category}
        onChange={(event) => setCategory(event.target.value)}
      />
      <CheckField
        label={t('inventory.detail.tracksExpiry')}
        checked={expiry}
        onChange={(event) => setExpiry(event.target.checked)}
      />
      {retail ? (
        <>
          <FormField
            label={t('inventory.detail.retailPrice')}
            inputMode="decimal"
            value={price}
            onChange={(event) => setPrice(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">{t('inventory.detail.retailPriceHelp')}</p>
        </>
      ) : null}
      <FormError error={action.failure} />
      {action.done ? <p role="status">{t('inventory.common.saved')}</p> : null}
      <Button type="submit" disabled={action.busy}>
        {t('inventory.common.save')}
      </Button>
    </form>
  )
}

function ThresholdForm({
  org,
  branchId,
  productId,
  current,
}: {
  org: string
  branchId: string
  productId: string
  current: string | null
}) {
  const { t } = useInv()
  const [min, setMin] = useState(current ?? '')
  const action = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void action.run(async () => {
      await inventoryApi.saveBranchSetting(
        org,
        branchId,
        productId,
        min.trim() ? { min_stock: min.trim() } : { clear_min_stock: true },
      )
    })
  }
  return (
    <form onSubmit={submit} className="max-w-sm space-y-2">
      <FormField
        label={t('inventory.detail.minimum')}
        inputMode="decimal"
        value={min}
        onChange={(event) => setMin(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('inventory.detail.minimumHelp')}</p>
      <FormError error={action.failure} />
      <Button type="submit" size="sm" disabled={action.busy}>
        {t('inventory.common.save')}
      </Button>
    </form>
  )
}

/** One product: facts, stock per branch, batches and the full movement history. */
export function ProductDetailPage() {
  const { t, lang } = useInv()
  useDocumentTitle('inventory.nav.products')
  const { productId = '' } = useParams()
  const { current } = useOrganization()
  const { selectedBranchId, branches } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const detail = useResource(
    (signal) => inventoryApi.product(org, productId, signal),
    [org, productId],
    !!org && !!productId,
  )
  const history = useResource(
    (signal) =>
      inventoryApi.movements(
        org,
        { product_id: productId, limit: 50, ...(selectedBranchId ? { branch_id: selectedBranchId } : {}) },
        signal,
      ),
    [org, productId, selectedBranchId],
    !!org && !!productId,
  )
  return (
    <section className="space-y-6">
      <DataBoundary resource={detail} isEmpty={() => false} emptyTitle="" loadFailed={t('inventory.common.loadFailed')}>
        {(p) => (
          <>
            <PageHeader
              title={p.name}
              description={`${p.brand ?? ''} ${p.sku ? `· ${p.sku}` : ''} · ${p.base_unit}`.trim()}
            />
            <section className="space-y-3">
              <SectionHeading>{t('inventory.detail.stockByBranch')}</SectionHeading>
              {p.levels.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('inventory.detail.noLevels')}</p>
              ) : (
                <SimpleTable
                  columns={[
                    t('inventory.cols.branch'),
                    t('inventory.cols.stock'),
                    t('inventory.cols.minimum'),
                    t('inventory.cols.state'),
                  ]}
                >
                  {p.levels.map((lv) => {
                    const min = Number(lv.min_stock ?? 0)
                    const have = Number(lv.quantity)
                    // geometry only: how far up to its minimum; the figures shown are the real values
                    const share = min > 0 && have >= 0 ? Math.min(1, have / min) : null
                    return (
                      <tr key={lv.branch_id ?? 'all'} className="border-b last:border-0">
                        <Td>{branches.find((b) => b.id === lv.branch_id)?.name ?? lv.branch_id}</Td>
                        <Td right>
                          <span className="text-base font-semibold">
                            {qty(lv.quantity)} {lv.base_unit}
                          </span>
                          {share !== null ? (
                            <span
                              className="mt-1.5 ml-auto block h-1.5 w-28 overflow-hidden rounded-full bg-muted"
                              aria-hidden="true"
                            >
                              <span
                                className={`meter-fill block h-full rounded-full ${lv.is_low ? 'bg-[var(--copper)]' : 'bg-primary'}`}
                                style={{ width: `${share * 100}%` }}
                              />
                            </span>
                          ) : null}
                        </Td>
                        <Td right>{lv.min_stock ? qty(lv.min_stock) : '—'}</Td>
                        <Td>
                          {lv.is_negative ? <Badge variant="destructive">{t('inventory.flags.negative')}</Badge> : null}
                          {lv.is_low ? <Badge variant="outline">{t('inventory.flags.low')}</Badge> : null}
                        </Td>
                      </tr>
                    )
                  })}
                </SimpleTable>
              )}
            </section>
            {permissions.can(Perm.INVENTORY_PRODUCT_MANAGE, null) ? (
              <Surface>
                <ProfileForm org={org} productId={p.product_id} retail={p.kind === 'retail'} profile={p.profile} />
              </Surface>
            ) : null}
            {selectedBranchId && permissions.can(Perm.INVENTORY_PRODUCT_MANAGE, selectedBranchId) ? (
              <Surface>
                <ThresholdForm
                  key={selectedBranchId}
                  org={org}
                  branchId={selectedBranchId}
                  productId={p.product_id}
                  current={p.levels.find((lv) => lv.branch_id === selectedBranchId)?.min_stock ?? null}
                />
              </Surface>
            ) : null}
            {p.batches.length > 0 ? (
              <section className="space-y-3">
                <SectionHeading>{t('inventory.detail.batches')}</SectionHeading>
                <ul className="grid gap-2 sm:grid-cols-2">
                  {p.batches.map((b) => (
                    <li
                      key={b.id}
                      className="flex items-center justify-between gap-3 rounded-xl border bg-card p-3 shadow-card"
                    >
                      <div className="min-w-0 text-sm">
                        <p className="font-medium">
                          <span className="sr-only">{t('inventory.lines.batchCode')}: </span>
                          {b.batch_code ?? '—'}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {t('inventory.lines.expiry')}: {b.expiry_date ?? '—'}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1 text-sm">
                        <span className="tabular-nums">
                          {qty(b.remaining)} {b.base_unit}
                        </span>
                        <Badge variant={b.status === 'expired' ? 'destructive' : 'outline'}>
                          {t(`inventory.batchStatus.${b.status}`)}
                        </Badge>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </>
        )}
      </DataBoundary>
      <section className="space-y-3">
        <SectionHeading>{t('inventory.detail.history')}</SectionHeading>
        <DataBoundary
          resource={history}
          isEmpty={(page) => page.items.length === 0}
          emptyTitle={t('inventory.detail.noHistory')}
          loadFailed={t('inventory.common.loadFailed')}
        >
          {(page) => (
            <SimpleTable
              columns={[
                t('inventory.cols.when'),
                t('inventory.cols.type'),
                t('inventory.cols.quantity'),
                t('inventory.cols.reason'),
                t('inventory.cols.by'),
              ]}
            >
              {page.items.map((m) => (
                <tr key={m.id} className="border-b last:border-0">
                  <Td>{formatDateTime(m.occurred_at, lang)}</Td>
                  <Td>
                    <Badge variant="outline">{m.movement_type}</Badge>
                    {m.reversed ? (
                      <span className="ml-1 text-xs text-muted-foreground">{t('inventory.detail.reversed')}</span>
                    ) : null}
                  </Td>
                  <Td right>
                    {qty(m.quantity)} {m.unit}
                  </Td>
                  <Td>{m.reason ?? '—'}</Td>
                  <Td>{m.actor_name ?? '—'}</Td>
                </tr>
              ))}
            </SimpleTable>
          )}
        </DataBoundary>
      </section>
    </section>
  )
}

import { CalendarX } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { SelectField } from '@/components/forms/SelectField'
import { NeedBranch, PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { FilterBar } from '@/components/ui/surface'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { UNIT_CHOICES, qty } from '@/lib/units'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'

function ExpiryBody({ branchId }: { branchId: string }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const [status, setStatus] = useState('')
  const settings = useResource((signal) => inventoryApi.settings(org, signal), [org], !!org)
  const list = useResource(
    (signal) => inventoryApi.batches(org, { branch_id: branchId, ...(status ? { status } : {}) }, signal),
    [org, branchId, status],
    !!org,
  )
  const act = useAction()
  const canAdjust = permissions.can(Perm.INVENTORY_ADJUST, branchId)
  return (
    <div className="space-y-4">
      {settings.data && settings.data.expiry_alert_days === null ? (
        <p role="status" className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
          {t('inventory.expiry.noAlertPeriod')}
        </p>
      ) : null}
      <FilterBar className="max-w-md md:grid-cols-1">
        <SelectField
          label={t('inventory.cols.state')}
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="">{t('inventory.common.all')}</option>
          <option value="expired">{t('inventory.batchStatus.expired')}</option>
          <option value="expiring_soon">{t('inventory.batchStatus.expiring_soon')}</option>
          <option value="ok">{t('inventory.batchStatus.ok')}</option>
        </SelectField>
      </FilterBar>
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={CalendarX}
        emptyTitle={t('inventory.expiry.emptyTitle')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(rows) => (
          <ul className="grid gap-3 lg:grid-cols-2">
            {rows.map((b, index) => (
              <li
                key={b.id}
                className={`reveal relative flex items-center gap-4 overflow-hidden rounded-2xl border bg-card p-4 pl-5 shadow-card ${
                  b.status === 'expired' ? 'border-destructive/40' : ''
                }`}
                style={{ ['--i' as string]: Math.min(index, 8) }}
              >
                <span
                  aria-hidden="true"
                  className={`absolute inset-y-0 left-0 w-1.5 ${
                    b.status === 'expired'
                      ? 'bg-destructive'
                      : b.status === 'expiring_soon'
                        ? 'bg-[var(--copper)]'
                        : 'bg-primary/60'
                  }`}
                />
                <div className="min-w-0 flex-1 space-y-0.5 text-sm">
                  <p className="text-base font-semibold">{b.product_name}</p>
                  <p className="text-muted-foreground">
                    {t('inventory.lines.batchCode')}: {b.batch_code ?? '—'}
                  </p>
                  <p>
                    {t('inventory.lines.expiry')}: {b.expiry_date ?? '—'}
                    {b.days_to_expiry !== null ? (
                      <span className="block text-xs text-muted-foreground">
                        {t('inventory.expiry.days', { n: b.days_to_expiry })}
                      </span>
                    ) : null}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-2 text-sm">
                  <span className="font-medium tabular-nums">
                    {qty(b.remaining)} {b.base_unit}
                  </span>
                  <Badge variant={b.status === 'expired' ? 'destructive' : 'outline'}>
                    {t(`inventory.batchStatus.${b.status}`)}
                  </Badge>
                  {b.status === 'expired' && canAdjust ? (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        void act.run(async () => {
                          await inventoryApi.entry(
                            org,
                            branchId,
                            {
                              movement_type: 'expiry_writeoff',
                              reason: t('inventory.expiry.writeoffReason'),
                              lines: [
                                {
                                  product_id: b.product_id,
                                  quantity: b.remaining,
                                  unit: UNIT_CHOICES[b.base_unit][0] ?? 'g',
                                  batch_id: b.id,
                                },
                              ],
                            },
                            newIdempotencyKey(),
                          )
                          list.reload()
                        })
                      }
                    >
                      {t('inventory.expiry.writeoff')}
                    </Button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
      <p className="text-xs text-muted-foreground">{t('inventory.expiry.fefo')}</p>
    </div>
  )
}

/** Expiry: batches per branch, flagged expired / expiring soon. Expired stock is never assumed usable. */
export function ExpiryPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.expiry')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.expiry.title')} description={t('inventory.expiry.description')} />
      <NeedBranch>{(branchId) => <ExpiryBody key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

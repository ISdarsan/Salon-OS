import { CalendarX } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { SelectField } from '@/components/forms/SelectField'
import { NeedBranch, PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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
        <p role="status" className="rounded-lg border p-3 text-sm">
          {t('inventory.expiry.noAlertPeriod')}
        </p>
      ) : null}
      <div className="max-w-xs">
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
      </div>
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={CalendarX}
        emptyTitle={t('inventory.expiry.emptyTitle')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(rows) => (
          <SimpleTable
            columns={[
              t('inventory.cols.product'),
              t('inventory.lines.batchCode'),
              t('inventory.lines.expiry'),
              t('inventory.cols.quantity'),
              t('inventory.cols.state'),
              '',
            ]}
          >
            {rows.map((b) => (
              <tr key={b.id} className="border-b last:border-0">
                <Td>{b.product_name}</Td>
                <Td>{b.batch_code ?? '—'}</Td>
                <Td>
                  {b.expiry_date ?? '—'}
                  {b.days_to_expiry !== null ? (
                    <span className="block text-xs text-muted-foreground">
                      {t('inventory.expiry.days', { n: b.days_to_expiry })}
                    </span>
                  ) : null}
                </Td>
                <Td right>
                  {qty(b.remaining)} {b.base_unit}
                </Td>
                <Td>
                  <Badge variant={b.status === 'expired' ? 'destructive' : 'outline'}>
                    {t(`inventory.batchStatus.${b.status}`)}
                  </Badge>
                </Td>
                <Td>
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
                </Td>
              </tr>
            ))}
          </SimpleTable>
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

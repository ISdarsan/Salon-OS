import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormShell } from '@/components/inventory/FormShell'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { inventoryApi } from '@/services/inventoryService'
import type { InventorySettings } from '@/types/inventory'

function SettingsForm({ org, data }: { org: string; data: InventorySettings }) {
  const { t } = useInv()
  const [trigger, setTrigger] = useState(data.consumption_trigger ?? '')
  const [posting, setPosting] = useState(data.retail_stock_posting ?? '')
  const [tolerance, setTolerance] = useState(data.overuse_tolerance_percent ?? '')
  const [alertDays, setAlertDays] = useState(data.expiry_alert_days === null ? '' : String(data.expiry_alert_days))
  const [partial, setPartial] = useState(data.kits_may_be_partial === null ? '' : String(data.kits_may_be_partial))
  const action = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void action.run(async () => {
      await inventoryApi.saveSettings(org, {
        ...(trigger ? { consumption_trigger: trigger } : {}),
        ...(posting ? { retail_stock_posting: posting } : {}),
        ...(tolerance.trim() ? { overuse_tolerance_percent: tolerance.trim() } : {}),
        ...(alertDays.trim() ? { expiry_alert_days: Number(alertDays) } : {}),
        ...(partial ? { kits_may_be_partial: partial === 'true' } : {}),
      })
    })
  }
  return (
    <FormShell
      onSubmit={submit}
      details={
        <div className="grid gap-4 md:grid-cols-2">
          <SelectField
            label={t('inventory.settings.trigger')}
            value={trigger}
            onChange={(event) => setTrigger(event.target.value)}
            help={t('inventory.settings.triggerHelp')}
          >
            <option value="">
              {t('inventory.settings.recommended', { value: data.effective_consumption_trigger })}
            </option>
            <option value="appointment_completed">{t('inventory.settings.appointmentCompleted')}</option>
            <option value="invoice_issued">{t('inventory.settings.invoiceIssued')}</option>
            <option value="manual_only">{t('inventory.settings.manualOnly')}</option>
          </SelectField>
          <SelectField
            label={t('inventory.settings.posting')}
            value={posting}
            onChange={(event) => setPosting(event.target.value)}
            help={t('inventory.settings.postingHelp')}
          >
            <option value="">{t('inventory.settings.notDecided')}</option>
            <option value="manual">{t('inventory.settings.postManual')}</option>
            <option value="on_invoice">{t('inventory.settings.postOnInvoice')}</option>
            <option value="on_full_payment">{t('inventory.settings.postOnPayment')}</option>
          </SelectField>
          <FormField
            label={t('inventory.settings.tolerance')}
            inputMode="decimal"
            value={tolerance}
            onChange={(event) => setTolerance(event.target.value)}
          />
          <FormField
            label={t('inventory.settings.alertDays')}
            inputMode="numeric"
            value={alertDays}
            onChange={(event) => setAlertDays(event.target.value)}
          />
          <SelectField
            label={t('inventory.settings.partialKits')}
            value={partial}
            onChange={(event) => setPartial(event.target.value)}
          >
            <option value="">{t('inventory.settings.notDecided')}</option>
            <option value="true">{t('inventory.settings.yes')}</option>
            <option value="false">{t('inventory.settings.no')}</option>
          </SelectField>
        </div>
      }
      aside={
        <>
          <p className="text-xs text-muted-foreground">{t('inventory.settings.neverInvented')}</p>
          <FormError error={action.failure} />
          {action.done ? <p role="status">{t('inventory.common.saved')}</p> : null}
          <Button type="submit" disabled={action.busy}>
            {t('inventory.common.save')}
          </Button>
        </>
      }
    />
  )
}

/** Owner-only inventory policy. Every value starts undecided; nothing is assumed. */
export function InventorySettingsPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.settings')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const data = useResource((signal) => inventoryApi.settings(org, signal), [org], !!org)
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.settings.title')} description={t('inventory.settings.description')} />
      <DataBoundary resource={data} isEmpty={() => false} emptyTitle="" loadFailed={t('inventory.common.loadFailed')}>
        {(d) => <SettingsForm org={org} data={d} />}
      </DataBoundary>
    </section>
  )
}

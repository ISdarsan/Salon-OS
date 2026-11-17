import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { billingApi } from '@/services/billingService'
import type { BillingSettings, TaxSettings } from '@/types/billing'

/** Owner-only: GST details per branch and the salon's billing rules. Nothing is pre-filled with an assumed value. */
export function BillingSettingsPage() {
  const { t } = useTranslation()
  useDocumentTitle('billing.nav.settings')
  const { current } = useOrganization()
  const { selectedBranch, selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const tax = useResource(
    (signal) => billingApi.tax(org, selectedBranchId as string, signal),
    [org, selectedBranchId],
    !!org && !!selectedBranchId,
  )
  const rules = useResource((signal) => billingApi.settings(org, signal), [org], !!org)

  return (
    <section className="space-y-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('billing.settings.title')}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('billing.settings.description')}</p>
      </div>
      {selectedBranchId ? (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">
            {t('billing.settings.branchTax', { name: selectedBranch?.name ?? '' })}
          </h2>
          <DataBoundary
            resource={tax}
            isEmpty={() => false}
            emptyTitle=""
            loadFailed={t('billing.settings.loadFailed')}
          >
            {(data) => (
              <TaxForm key={data.branch_id} org={org} branchId={selectedBranchId} data={data} onSaved={tax.reload} />
            )}
          </DataBoundary>
        </div>
      ) : (
        <p role="status" className="text-muted-foreground">
          {t('billing.chooseBranchHelp')}
        </p>
      )}
      <div className="space-y-3">
        <h2 className="text-lg font-semibold">{t('billing.settings.rules')}</h2>
        <DataBoundary
          resource={rules}
          isEmpty={() => false}
          emptyTitle=""
          loadFailed={t('billing.settings.loadFailed')}
        >
          {(data) => <RulesForm org={org} data={data} onSaved={rules.reload} />}
        </DataBoundary>
      </div>
    </section>
  )
}

function useSaved() {
  const [state, setState] = useState<{ busy: boolean; failure: unknown; saved: boolean }>({
    busy: false,
    failure: null,
    saved: false,
  })
  const run = async (work: () => Promise<unknown>) => {
    setState({ busy: true, failure: null, saved: false })
    try {
      await work()
      setState({ busy: false, failure: null, saved: true })
    } catch (error) {
      setState({ busy: false, failure: error, saved: false })
    }
  }
  return { ...state, run }
}

function TaxForm({
  org,
  branchId,
  data,
  onSaved,
}: {
  org: string
  branchId: string
  data: TaxSettings
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [legalName, setLegalName] = useState(data.legal_name ?? '')
  const [address, setAddress] = useState(data.address ?? '')
  const [gstin, setGstin] = useState(data.gst_registration_number ?? '')
  const [rate, setRate] = useState(data.tax_rate_percent ?? '')
  const { busy, failure, saved, run } = useSaved()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      await billingApi.saveTax(org, branchId, {
        legal_name: legalName.trim() || null,
        address: address.trim() || null,
        gst_registration_number: gstin.trim().toUpperCase() || null,
        tax_rate_percent: rate.trim() || null,
      })
      onSaved()
    })
  }
  return (
    <form onSubmit={submit} className="max-w-xl space-y-3">
      <FormField
        label={t('billing.settings.legalName')}
        value={legalName}
        onChange={(event) => setLegalName(event.target.value)}
      />
      <FormField
        label={t('billing.settings.address')}
        value={address}
        onChange={(event) => setAddress(event.target.value)}
      />
      <FormField
        label={t('billing.settings.gstin')}
        value={gstin}
        maxLength={15}
        onChange={(event) => setGstin(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('billing.settings.gstinHelp')}</p>
      <FormField
        label={t('billing.settings.rate')}
        inputMode="decimal"
        value={rate}
        onChange={(event) => setRate(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('billing.settings.rateHelp')}</p>
      <FormError error={failure} />
      {saved ? (
        <p role="status" className="text-sm">
          {t('billing.settings.saved')}
        </p>
      ) : null}
      <Button type="submit" disabled={busy}>
        {t('billing.settings.save')}
      </Button>
    </form>
  )
}

function RulesForm({ org, data, onSaved }: { org: string; data: BillingSettings; onSaved: () => void }) {
  const { t } = useTranslation()
  const [fee, setFee] = useState(data.membership_fee)
  const [scope, setScope] = useState(data.membership_branch_scope ?? '')
  const [feeTax, setFeeTax] = useState(data.membership_fee_tax ?? '')
  const [balance, setBalance] = useState(data.allow_outstanding_balance)
  const [discount, setDiscount] = useState(data.discount_limit_percent ?? '')
  const [refund, setRefund] = useState(data.refund_limit_amount ?? '')
  const { busy, failure, saved, run } = useSaved()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      await billingApi.saveSettings(org, {
        membership_fee: fee,
        ...(scope ? { membership_branch_scope: scope as 'all_branches' | 'issuing_branch' } : {}),
        ...(feeTax ? { membership_fee_tax: feeTax as 'taxable' | 'not_applied' } : {}),
        allow_outstanding_balance: balance,
        ...(discount.trim() ? { discount_limit_percent: discount.trim() } : { clear_discount_limit: true }),
        ...(refund.trim() ? { refund_limit_amount: refund.trim() } : { clear_refund_limit: true }),
      })
      onSaved()
    })
  }
  return (
    <form onSubmit={submit} className="max-w-xl space-y-3">
      <FormField
        label={t('billing.settings.membershipFee')}
        inputMode="decimal"
        value={fee}
        onChange={(event) => setFee(event.target.value)}
      />
      <SelectField
        label={t('billing.settings.membershipScope')}
        value={scope}
        onChange={(event) => setScope(event.target.value)}
        help={t('billing.settings.membershipScopeHelp')}
      >
        <option value="">{t('billing.settings.notDecided')}</option>
        <option value="all_branches">{t('billing.settings.scopeAll')}</option>
        <option value="issuing_branch">{t('billing.settings.scopeIssuing')}</option>
      </SelectField>
      <SelectField
        label={t('billing.settings.membershipFeeTax')}
        value={feeTax}
        onChange={(event) => setFeeTax(event.target.value)}
        help={t('billing.settings.membershipFeeTaxHelp')}
      >
        <option value="">{t('billing.settings.notDecided')}</option>
        <option value="taxable">{t('billing.settings.feeTaxable')}</option>
        <option value="not_applied">{t('billing.settings.feeNoTax')}</option>
      </SelectField>
      <CheckField
        label={t('billing.settings.allowBalance')}
        checked={balance}
        onChange={(event) => setBalance(event.target.checked)}
      />
      <FormField
        label={t('billing.settings.discountLimit')}
        inputMode="decimal"
        value={discount}
        onChange={(event) => setDiscount(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('billing.settings.discountLimitHelp')}</p>
      <FormField
        label={t('billing.settings.refundLimit')}
        inputMode="decimal"
        value={refund}
        onChange={(event) => setRefund(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">{t('billing.settings.refundLimitHelp')}</p>
      <FormError error={failure} />
      {saved ? (
        <p role="status" className="text-sm">
          {t('billing.settings.saved')}
        </p>
      ) : null}
      <Button type="submit" disabled={busy}>
        {t('billing.settings.save')}
      </Button>
    </form>
  )
}

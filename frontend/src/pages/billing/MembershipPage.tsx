import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PaymentRows } from '@/components/billing/PaymentRows'
import { toPayments, type PaymentRow } from '@/lib/paymentRows'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormError } from '@/components/FormError'
import { CustomerPicker, type CustomerChoice } from '@/components/scheduling/pickers'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { rupees, sumPaise, toPaise } from '@/lib/decimal'
import { formatDate } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { billingApi, newIdempotencyKey } from '@/services/billingService'

/** Lifetime membership: see a customer's status, issue the card (fee collected in full), revoke with a reason. */
export function MembershipPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('billing.nav.memberships')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const [customer, setCustomer] = useState<CustomerChoice>(null)
  const [rows, setRows] = useState<PaymentRow[]>([])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [revoking, setRevoking] = useState(false)
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const customerId = customer?.kind === 'existing' ? customer.customer.id : null

  const status = useResource(
    (signal) => billingApi.membership(org, customerId as string, signal),
    [org, customerId],
    !!customerId,
  )
  const settings = useResource((signal) => billingApi.settings(org, signal), [org], !!org)
  const fee = settings.data?.membership_fee ?? null
  const feePaise = fee ? toPaise(fee) : null
  const canIssue = permissions.can(Perm.MEMBERSHIP_ISSUE, selectedBranchId) && !!selectedBranchId

  const issue = async () => {
    if (!customerId || !selectedBranchId) return
    const payments = toPayments(rows)
    const bodyJson = JSON.stringify([customerId, payments])
    if (keyRef.current?.body !== bodyJson) keyRef.current = { body: bodyJson, key: newIdempotencyKey() }
    setBusy(true)
    setFailure(null)
    try {
      const card = await billingApi.issueMembership(org, selectedBranchId, customerId, payments, keyRef.current.key)
      setMessage(t('billing.membership.issued', { number: card.invoice_number ?? '' }))
      setRows([])
      status.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="space-y-5">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('billing.membership.title')}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('billing.membership.description')}</p>
      </div>
      <CustomerPicker
        organizationId={org}
        value={customer}
        onChange={(value) => {
          setCustomer(value?.kind === 'new' ? null : value)
          setMessage(null)
          setFailure(null)
          setRows([])
        }}
      />
      {!customerId ? <p className="text-sm text-muted-foreground">{t('billing.membership.findCustomer')}</p> : null}
      {status.data ? (
        <div className="space-y-3 rounded-xl border p-4">
          {status.data.is_member && status.data.card ? (
            <>
              <p className="flex items-center gap-2">
                <Badge>{t('billing.membership.active')}</Badge>
              </p>
              <p className="text-sm">
                {t('billing.membership.activeDetail', {
                  date: formatDate(status.data.card.issued_at, i18n.language),
                  name: status.data.card.issued_by_name ?? '—',
                })}
              </p>
              {permissions.can(Perm.MEMBERSHIP_MANAGE, selectedBranchId) ? (
                <Button variant="outline" onClick={() => setRevoking(true)}>
                  {t('billing.membership.revoke')}
                </Button>
              ) : null}
            </>
          ) : (
            <>
              <p className="flex items-center gap-2">
                <Badge variant="outline">{t('billing.membership.none')}</Badge>
              </p>
              {fee ? (
                <p className="text-sm">
                  {t('billing.membership.fee', { fee: rupees(fee, i18n.language) })}{' '}
                  {settings.data?.membership_fee_is_default ? t('billing.membership.feeDefault') : ''}
                </p>
              ) : null}
              {canIssue ? (
                <>
                  <p className="text-sm text-muted-foreground">{t('billing.membership.payFull')}</p>
                  <PaymentRows rows={rows} onChange={setRows} dueInPaise={feePaise} />
                  <Button
                    disabled={busy || feePaise === null || sumPaise(rows.map((r) => r.amount)) !== feePaise}
                    onClick={() => void issue()}
                  >
                    {t('billing.membership.issue')}
                  </Button>
                </>
              ) : null}
            </>
          )}
          {message ? (
            <p role="status" className="text-sm">
              {message}
            </p>
          ) : null}
          <FormError error={failure} />
        </div>
      ) : status.error ? (
        <FormError error={status.error} />
      ) : null}
      {revoking && status.data?.card ? (
        <ConfirmDialog
          title={t('billing.membership.revoke')}
          description={t('billing.membership.revoked')}
          confirmLabel={t('billing.membership.revoke')}
          askReason
          reasonRequired
          reasonLabel={t('billing.membership.revokeReason')}
          destructive
          onConfirm={async (reason) => {
            await billingApi.revokeMembership(org, status.data?.card?.id ?? '', reason)
            setRevoking(false)
            status.reload()
          }}
          onClose={() => setRevoking(false)}
        />
      ) : null}
    </section>
  )
}

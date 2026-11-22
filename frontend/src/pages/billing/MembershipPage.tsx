import { PageHeader } from '@/components/ui/page-header'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PaymentRows } from '@/components/billing/PaymentRows'
import { toPayments, type PaymentRow } from '@/lib/paymentRows'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormError } from '@/components/FormError'
import { CustomerPicker, type CustomerChoice } from '@/components/scheduling/pickers'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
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
      <PageHeader title={t('billing.membership.title')} description={t('billing.membership.description')} />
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
        <div className="pop-in grid gap-4 lg:grid-cols-[minmax(0,21rem)_minmax(0,1fr)] lg:items-start">
          <div
            aria-hidden="true"
            className={cn(
              'relative flex aspect-[1.6/1] flex-col justify-between overflow-hidden rounded-2xl p-5',
              status.data.is_member
                ? 'bg-sidebar text-sidebar-accent-foreground shadow-raised'
                : 'border-2 border-dashed bg-muted/40 text-muted-foreground',
            )}
          >
            {status.data.is_member ? (
              <>
                <span className="pointer-events-none absolute -top-16 -right-16 size-52 rounded-full border border-sidebar-primary/30" />
                <span className="pointer-events-none absolute -top-8 -right-8 size-36 rounded-full border border-sidebar-primary/20" />
              </>
            ) : null}
            <p className="relative text-xs font-medium tracking-[0.14em] uppercase opacity-80">{current?.name}</p>
            <div className="relative">
              <p className="hero-title text-2xl leading-tight">
                {customer?.kind === 'existing' ? customer.customer.full_name : ''}
              </p>
              {status.data.is_member && status.data.card ? (
                <p className="mt-1 text-xs opacity-80">{formatDate(status.data.card.issued_at, i18n.language)}</p>
              ) : null}
            </div>
          </div>
          <div className="space-y-3 rounded-2xl border bg-card p-5 shadow-card">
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

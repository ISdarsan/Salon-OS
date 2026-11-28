import { useState } from 'react'
import { useAcc } from '@/components/access/useAcc'
import { useAction } from '@/components/inventory/useAction'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { accessApi } from '@/services/accessService'
import type { CustomerLookupMatch } from '@/types/access'

interface Props {
  organizationId: string
  branchId: string | null
  phone: string
  /** Called when the person chooses an existing customer instead of creating a duplicate. */
  onUse: (match: CustomerLookupMatch) => void
}

/**
 * Duplicate check before a customer is created. The directory is branch-limited, so this is the one cross-branch path:
 * an exact phone number returns only a first name, a last initial and the last digits. The server enforces the limits.
 */
export function CustomerLookupPanel({ organizationId, branchId, phone, onUse }: Props) {
  const { t } = useAcc()
  const [matches, setMatches] = useState<CustomerLookupMatch[] | null>(null)
  const check = useAction()
  const link = useAction()
  const digits = phone.replace(/\D/g, '')

  const run = () =>
    void check.run(async () => {
      const result = await accessApi.customerLookup(organizationId, { phone: phone.trim() })
      setMatches(result.matches)
    })

  const use = (match: CustomerLookupMatch) => {
    if (match.in_my_branches || !branchId) {
      onUse(match)
      return
    }
    void link.run(async () => {
      const linked = await accessApi.customerAssociate(organizationId, match.customer_id, {
        branch_id: branchId,
        phone: phone.trim(),
      })
      onUse(linked)
    })
  }

  return (
    <section
      aria-label={t('access.customer.lookupTitle')}
      className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm sm:col-span-2"
    >
      <p className="text-xs text-muted-foreground">{t('access.customer.lookupHelp')}</p>
      <Button type="button" variant="outline" size="sm" disabled={digits.length < 6 || check.busy} onClick={run}>
        {check.busy ? t('access.customer.checking') : t('access.customer.check')}
      </Button>
      {digits.length > 0 && digits.length < 6 ? (
        <p className="text-xs text-muted-foreground">{t('access.customer.needOne')}</p>
      ) : null}
      <FormError error={check.failure ?? link.failure} />
      {matches !== null && matches.length === 0 ? <p role="status">{t('access.customer.none')}</p> : null}
      {matches?.map((m) => (
        <div
          key={m.customer_id}
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/40 p-2 ring-1 ring-border"
        >
          <div>
            <div className="font-medium">{m.display_name}</div>
            <div className="text-xs text-muted-foreground">
              {m.phone_tail ? `${t('access.customer.lastDigits', { digits: m.phone_tail })} · ` : ''}
              {m.in_my_branches ? t('access.customer.matchIn') : t('access.customer.matchOther')}
            </div>
          </div>
          <Button type="button" size="sm" disabled={link.busy} onClick={() => use(m)}>
            {m.in_my_branches ? t('access.customer.useExisting') : t('access.customer.useThis')}
          </Button>
        </div>
      ))}
    </section>
  )
}

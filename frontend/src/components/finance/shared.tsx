import { useState, type FormEvent, type ReactNode } from 'react'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { rupees } from '@/lib/decimal'
import type { PaymentMethod } from '@/types/finance'
import { METHODS, today } from './values'
import { useFin, type FinKey } from './useFin'

/** Amount in rupees from a decimal string ("25000.00" -> "₹25,000.00"). */
export function Money({ value }: { value: string | null | undefined }) {
  const { language } = useFin()
  return <span className="tabular-nums">{rupees(value, language)}</span>
}

const TONE: Record<string, 'default' | 'secondary' | 'destructive' | 'outline' | 'success' | 'warning' | 'info'> = {
  DRAFT: 'outline',
  REQUESTED: 'warning',
  SUBMITTED: 'warning',
  REVIEWED: 'info',
  VERIFIED: 'info',
  APPROVED: 'success',
  FINALIZED: 'success',
  PARTIALLY_PAID: 'info',
  PAID: 'success',
  PARTIALLY_RECOVERED: 'info',
  RECOVERED: 'secondary',
  REJECTED: 'destructive',
  CANCELLED: 'secondary',
}

export function StateBadge({ state }: { state: string }) {
  const { t } = useFin()
  return <Badge variant={TONE[state] ?? 'outline'}>{t(`finance.state.${state}` as FinKey)}</Badge>
}

/** A labelled figure on the dashboards. */
export function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="reveal rounded-2xl border bg-card p-4 shadow-card">
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className="mt-1.5 text-2xl leading-tight font-semibold tracking-tight tabular-nums">{children}</div>
    </div>
  )
}

/** Branch filter limited to the branches the caller can see; "" = all of them. */
export function BranchFilter({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useFin()
  const { branches } = useBranch()
  return (
    <SelectField label={t('finance.common.branch')} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t('finance.common.allBranches')}</option>
      {branches.map((b) => (
        <option key={b.id} value={b.id}>
          {b.name}
        </option>
      ))}
    </SelectField>
  )
}

export interface PaymentInput {
  amount?: string
  payment_date: string
  payment_method: PaymentMethod
  payment_reference?: string
}

/** Records a payment (date, method, reference, and optionally an amount). The server validates everything. */
export function PaymentSheet({
  title,
  description,
  askAmount,
  defaultAmount,
  onSubmit,
  onClose,
}: {
  title: string
  description?: string
  askAmount?: boolean
  defaultAmount?: string
  onSubmit: (input: PaymentInput) => Promise<unknown>
  onClose: () => void
}) {
  const { t } = useFin()
  const [amount, setAmount] = useState(defaultAmount ?? '')
  const [date, setDate] = useState(today())
  const [method, setMethod] = useState<PaymentMethod>('cash')
  const [reference, setReference] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setFailure(null)
    try {
      await onSubmit({
        ...(askAmount ? { amount } : {}),
        payment_date: date,
        payment_method: method,
        ...(reference.trim() ? { payment_reference: reference.trim() } : {}),
      })
      onClose()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="bottom" className="mx-auto w-full max-w-lg rounded-t-xl pb-4 sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          {description ? <SheetDescription>{description}</SheetDescription> : null}
        </SheetHeader>
        <form className="space-y-3 px-4" onSubmit={(event) => void submit(event)}>
          {askAmount ? (
            <FormField
              label={t('finance.advances.payAmount')}
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              required
            />
          ) : null}
          <FormField
            label={t('finance.common.paymentDate')}
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            required
          />
          <SelectField
            label={t('finance.common.paymentMethod')}
            value={method}
            onChange={(e) => setMethod(e.target.value as PaymentMethod)}
          >
            {METHODS.map((m) => (
              <option key={m} value={m}>
                {t(`finance.method.${m}` as FinKey)}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('finance.common.paymentReference')}
            value={reference}
            onChange={(e) => setReference(e.target.value)}
          />
          <FormError error={failure} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('finance.common.cancel')}
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? t('finance.common.working') : t('finance.common.recordPayment')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

/** A list of cards that stays readable on a phone (action buttons never scroll off-screen). */
export function CardList({ children }: { children: ReactNode }) {
  return <ul className="space-y-2">{children}</ul>
}

export { Initial } from '@/components/ui/initial'

/** A raised row. `accent` paints a thin rail on its leading edge: copper when something awaits action, green when settled. */
export function CardRow({ children, accent }: { children: ReactNode; accent?: 'warn' | 'good' }) {
  return (
    <li className="reveal lift relative flex flex-wrap items-start justify-between gap-3 overflow-hidden rounded-2xl border bg-card p-4 pl-5 shadow-card">
      {accent ? (
        <span
          aria-hidden="true"
          className={`absolute inset-y-0 left-0 w-1.5 ${accent === 'warn' ? 'bg-[var(--copper)]' : 'bg-primary/60'}`}
        />
      ) : null}
      {children}
    </li>
  )
}

import { useTranslation } from 'react-i18next'
import { FormField } from '@/components/forms/FormField'
import { Button } from '@/components/ui/button'
import { fromPaise, rupees, sumPaise } from '@/lib/decimal'
import { METHODS, newRow, type PaymentRow } from '@/lib/paymentRows'
import type { Method } from '@/types/billing'

interface PaymentRowsProps {
  rows: PaymentRow[]
  onChange: (rows: PaymentRow[]) => void
  /** Amount the rows should add up to, in paise (null = unknown yet). */
  dueInPaise: number | null
}

/** Split-payment entry: any mix of cash, UPI and card, with the remaining amount always visible. */
export function PaymentRows({ rows, onChange, dueInPaise }: PaymentRowsProps) {
  const { t, i18n } = useTranslation()
  const received = sumPaise(rows.map((row) => row.amount))
  const remaining = dueInPaise === null ? null : dueInPaise - received
  const patch = (id: string, change: Partial<PaymentRow>) =>
    onChange(rows.map((row) => (row.id === id ? { ...row, ...change } : row)))

  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">{t('billing.pos.payments')}</legend>
      {dueInPaise !== null && dueInPaise > 0 ? (
        <div className="flex flex-wrap gap-2">
          {METHODS.map((method) => (
            <Button
              key={method}
              type="button"
              size="sm"
              variant="outline"
              onClick={() => onChange([newRow(method, fromPaise(dueInPaise))])}
            >
              {t('billing.pos.payFull', { method: t(`billing.method.${method}`) })}
            </Button>
          ))}
        </div>
      ) : null}
      {rows.map((row, index) => (
        <div
          key={row.id}
          className="grid gap-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border sm:grid-cols-[8rem_1fr_1fr_auto] sm:items-end"
        >
          <div className="space-y-1.5">
            <label htmlFor={`${row.id}-method`} className="text-sm font-medium">
              {t('billing.pos.payments')} {index + 1}
            </label>
            <select
              id={`${row.id}-method`}
              className="h-8 w-full rounded-lg border border-input bg-background px-2.5 text-sm"
              value={row.method}
              onChange={(event) => patch(row.id, { method: event.target.value as Method })}
            >
              {METHODS.map((method) => (
                <option key={method} value={method}>
                  {t(`billing.method.${method}`)}
                </option>
              ))}
            </select>
          </div>
          <FormField
            label={t('billing.pos.amount')}
            inputMode="decimal"
            value={row.amount}
            onChange={(event) => patch(row.id, { amount: event.target.value })}
          />
          <FormField
            label={t('billing.pos.reference')}
            value={row.reference}
            maxLength={64}
            onChange={(event) => patch(row.id, { reference: event.target.value })}
          />
          <Button type="button" variant="ghost" size="sm" onClick={() => onChange(rows.filter((r) => r.id !== row.id))}>
            {t('billing.pos.remove')}
          </Button>
        </div>
      ))}
      <p className="text-xs text-muted-foreground">{t('billing.pos.referenceHelp')}</p>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button type="button" variant="outline" size="sm" onClick={() => onChange([...rows, newRow('cash')])}>
          {t('billing.pos.addPayment')}
        </Button>
        <p className="text-sm" aria-live="polite">
          {t('billing.pos.paid')}: <strong>{rupees(fromPaise(received), i18n.language)}</strong>
          {remaining !== null && remaining > 0 ? (
            <>
              {' · '}
              {t('billing.pos.remaining')}: <strong>{rupees(fromPaise(remaining), i18n.language)}</strong>
            </>
          ) : null}
          {remaining !== null && remaining < 0 ? (
            <>
              {' · '}
              <span className="text-destructive">{t('billing.pos.overpaid')}</span>
            </>
          ) : null}
        </p>
      </div>
    </fieldset>
  )
}

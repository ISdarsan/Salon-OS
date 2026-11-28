import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Button } from '@/components/ui/button'
import { newRow, type Row } from '@/lib/inventoryRows'
import { UNIT_CHOICES } from '@/lib/units'
import type { EntryUnit, Level } from '@/types/inventory'
import { useInv } from './useInv'

interface Props {
  rows: Row[]
  onChange: (rows: Row[]) => void
  products: Level[]
  batch?: boolean
  cost?: boolean
}

/** Product / quantity / unit rows shared by every stock form. The unit choices follow the product's base unit. */
export function LinesEditor({ rows, onChange, products, batch = false, cost = false }: Props) {
  const { t } = useInv()
  const patch = (key: string, change: Partial<Row>) =>
    onChange(rows.map((row) => (row.key === key ? { ...row, ...change } : row)))
  return (
    <div className="space-y-3">
      {rows.map((row, index) => {
        const product = products.find((p) => p.product_id === row.productId)
        const units = product ? UNIT_CHOICES[product.base_unit] : []
        return (
          <div
            key={row.key}
            className="pop-in grid gap-2 rounded-xl bg-muted/50 p-3 ring-1 ring-border md:grid-cols-[2fr_1fr_1fr_auto] md:items-end"
          >
            <SelectField
              label={`${t('inventory.lines.product')} ${index + 1}`}
              value={row.productId}
              onChange={(event) => {
                const next = products.find((p) => p.product_id === event.target.value)
                patch(row.key, {
                  productId: event.target.value,
                  unit: next ? (UNIT_CHOICES[next.base_unit][0] ?? '') : '',
                })
              }}
            >
              <option value="">{t('inventory.lines.chooseProduct')}</option>
              {products.map((p) => (
                <option key={p.product_id} value={p.product_id}>
                  {p.product_name} ({p.base_unit})
                </option>
              ))}
            </SelectField>
            <FormField
              label={t('inventory.lines.quantity')}
              inputMode="decimal"
              value={row.quantity}
              onChange={(event) => patch(row.key, { quantity: event.target.value })}
            />
            <SelectField
              label={t('inventory.lines.unit')}
              value={row.unit}
              onChange={(event) => patch(row.key, { unit: event.target.value as EntryUnit })}
            >
              {units.length === 0 ? <option value="">—</option> : null}
              {units.map((unit) => (
                <option key={unit} value={unit}>
                  {unit}
                </option>
              ))}
            </SelectField>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => onChange(rows.filter((r) => r.key !== row.key))}
            >
              {t('inventory.lines.remove')}
            </Button>
            {batch ? (
              <>
                <FormField
                  label={t('inventory.lines.batchCode')}
                  value={row.batchCode}
                  maxLength={80}
                  onChange={(event) => patch(row.key, { batchCode: event.target.value })}
                />
                <FormField
                  label={t('inventory.lines.expiry')}
                  type="date"
                  value={row.expiry}
                  onChange={(event) => patch(row.key, { expiry: event.target.value })}
                />
              </>
            ) : null}
            {cost ? (
              <div className="space-y-1">
                <FormField
                  label={row.unit ? t('inventory.lines.costPerUnit', { unit: row.unit }) : t('inventory.lines.cost')}
                  inputMode="decimal"
                  value={row.cost}
                  onChange={(event) => patch(row.key, { cost: event.target.value })}
                />
                {row.unit ? (
                  <p className="text-xs text-muted-foreground">{t('inventory.lines.costHelp', { unit: row.unit })}</p>
                ) : null}
              </div>
            ) : null}
          </div>
        )
      })}
      <Button type="button" variant="outline" size="sm" onClick={() => onChange([...rows, newRow()])}>
        {t('inventory.lines.add')}
      </Button>
    </div>
  )
}

import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { usePermissions } from '@/features/permissions/usePermissions'
import type { FieldError } from '@/lib/forms'
import { Perm } from '@/lib/permissions'
import { mappingApi } from '@/services/phase3Service'
import type { Product, ProductGroup, QuantityMode, Service } from '@/types/api'

const POSITIVE = /^\d{1,9}(\.\d{1,3})?$/
const MODES: QuantityMode[] = ['fixed', 'range', 'actual', 'excluded']

interface MappingLineSheetProps {
  organizationId: string
  service: Service
  products: Product[]
  groups: ProductGroup[]
  onClose: () => void
  onSaved: () => void
}

/** Add a DRAFT usage line. It only counts after a manager approves it. */
export function MappingLineSheet({
  organizationId,
  service,
  products,
  groups,
  onClose,
  onSaved,
}: MappingLineSheetProps) {
  const { t } = useTranslation()
  const { branches } = useBranch()
  const permissions = usePermissions()
  const [targetKind, setTargetKind] = useState<'product' | 'group'>('product')
  const [targetId, setTargetId] = useState('')
  const [branchId, setBranchId] = useState('')
  const [variantId, setVariantId] = useState('')
  const [mode, setMode] = useState<QuantityMode>('fixed')
  const [quantity, setQuantity] = useState('')
  const [low, setLow] = useState('')
  const [high, setHigh] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [notes, setNotes] = useState('')
  const [errors, setErrors] = useState<{ target?: FieldError; amount?: FieldError }>({})
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  // Organization-wide managers may write defaults; branch lines need a grant for that branch.
  const canDefault = permissions.can(Perm.MAPPING_MANAGE)
  const allowedBranches = branches.filter((b) => permissions.can(Perm.MAPPING_MANAGE, b.id))
  const unit =
    (targetKind === 'product'
      ? products.find((p) => p.id === targetId)?.base_unit
      : groups.find((g) => g.id === targetId)?.base_unit) ?? null

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const target: FieldError = targetId ? null : { key: 'mapping.form.targetRequired' }
    let amount: FieldError = null
    if (mode === 'fixed' && (!POSITIVE.test(quantity.trim()) || Number(quantity) <= 0))
      amount = { key: 'mapping.form.amountInvalid' }
    if (
      mode === 'range' &&
      ((!POSITIVE.test(low.trim()) && low.trim() !== '0') || !POSITIVE.test(high.trim()) || Number(high) < Number(low))
    ) {
      amount = { key: 'mapping.form.rangeInvalid' }
    }
    setErrors({ target, amount })
    if (target || amount) return
    setSaving(true)
    setFailure(null)
    try {
      await mappingApi.create(organizationId, {
        service_id: service.id,
        variant_id: variantId || null,
        branch_id: branchId || null,
        product_id: targetKind === 'product' ? targetId : null,
        product_group_id: targetKind === 'group' ? targetId : null,
        quantity_mode: mode,
        quantity: mode === 'fixed' ? quantity.trim() : null,
        quantity_min: mode === 'range' ? low.trim() : null,
        quantity_max: mode === 'range' ? high.trim() : null,
        effective_from: from || null,
        effective_to: to || null,
        notes: notes.trim() || null,
      })
      onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t('mapping.form.title')}</SheetTitle>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-6" onSubmit={(e) => void submit(e)} noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label={t('mapping.form.targetKind')}
              value={targetKind}
              onChange={(e) => {
                setTargetKind(e.target.value as 'product' | 'group')
                setTargetId('')
              }}
            >
              <option value="product">{t('mapping.form.product')}</option>
              <option value="group">{t('mapping.form.group')}</option>
            </SelectField>
            <SelectField
              label={t('mapping.form.target')}
              value={targetId}
              error={errors.target}
              onChange={(e) => setTargetId(e.target.value)}
            >
              <option value="">{t('actions.choose')}</option>
              {(targetKind === 'product' ? products : groups).map((item) => (
                <option key={item.id} value={item.id}>
                  {'brand' in item && item.brand ? `${item.brand} ` : ''}
                  {item.name}
                </option>
              ))}
            </SelectField>
            <SelectField
              label={t('mapping.form.branch')}
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
            >
              {canDefault ? <option value="">{t('mapping.scopeDefault')}</option> : null}
              {(canDefault ? branches : allowedBranches).map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </SelectField>
            <SelectField
              label={t('mapping.form.option')}
              value={variantId}
              onChange={(e) => setVariantId(e.target.value)}
            >
              <option value="">{t('mapping.allOptions')}</option>
              {service.variants
                .filter((v) => v.status !== 'archived')
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label ?? t('variantTypes.standard')}
                  </option>
                ))}
            </SelectField>
          </div>
          <SelectField
            label={t('mapping.form.mode')}
            value={mode}
            onChange={(e) => setMode(e.target.value as QuantityMode)}
          >
            {MODES.map((m) => (
              <option key={m} value={m}>
                {t(`mapping.form.modes.${m}`)}
              </option>
            ))}
          </SelectField>
          {unit && (mode === 'fixed' || mode === 'range') ? (
            <p className="text-xs text-muted-foreground">{t('mapping.form.unitNote', { unit: t(`units.${unit}`) })}</p>
          ) : null}
          {mode === 'fixed' ? (
            <FormField
              label={t('mapping.form.quantity')}
              inputMode="decimal"
              value={quantity}
              error={errors.amount}
              onChange={(e) => setQuantity(e.target.value)}
            />
          ) : null}
          {mode === 'range' ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                label={t('mapping.form.min')}
                inputMode="decimal"
                value={low}
                onChange={(e) => setLow(e.target.value)}
              />
              <FormField
                label={t('mapping.form.max')}
                inputMode="decimal"
                value={high}
                error={errors.amount}
                onChange={(e) => setHigh(e.target.value)}
              />
            </div>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField
              label={t('mapping.form.effectiveFrom')}
              type="date"
              value={from}
              onChange={(e) => setFrom(e.target.value)}
            />
            <FormField
              label={t('mapping.form.effectiveTo')}
              type="date"
              value={to}
              onChange={(e) => setTo(e.target.value)}
            />
          </div>
          <FormField label={t('mapping.form.notes')} value={notes} onChange={(e) => setNotes(e.target.value)} />
          <FormError error={failure} />
          <div className="flex gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? t('actions.saving') : t('mapping.form.create')}
            </Button>
            <Button type="button" variant="outline" onClick={onClose}>
              {t('actions.cancel')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

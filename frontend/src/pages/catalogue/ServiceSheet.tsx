import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { usePermissions } from '@/features/permissions/usePermissions'
import type { FieldError } from '@/lib/forms'
import { Perm } from '@/lib/permissions'
import { catalogueApi } from '@/services/phase3Service'
import type {
  Audience,
  Service,
  ServiceCategory,
  ServiceStatus,
  ServiceVariant,
  VariantInput,
  VariantType,
} from '@/types/api'

const PRICE = /^\d{1,10}(\.\d{1,2})?$/
const AUDIENCES: Audience[] = ['all', 'women', 'men']
const VARIANT_TYPES: VariantType[] = ['standard', 'hair_length', 'area', 'quantity', 'other']
const STATUSES: ServiceStatus[] = ['draft', 'active', 'inactive', 'archived']

interface OptionDraft {
  label: string
  variantType: VariantType
  regularPrice: string
  memberPrice: string
  memberAvailable: boolean
  startingPrice: boolean
  duration: string
}

const emptyOption = (): OptionDraft => ({
  label: '',
  variantType: 'standard',
  regularPrice: '',
  memberPrice: '',
  memberAvailable: true,
  startingPrice: false,
  duration: '',
})

function priceError(value: string): FieldError {
  return value.trim() !== '' && !PRICE.test(value.trim()) ? { key: 'catalogue.form.priceInvalid' } : null
}

function minutesError(value: string): FieldError {
  const n = Number(value)
  return value.trim() !== '' && !(Number.isInteger(n) && n >= 1 && n <= 1440)
    ? { key: 'catalogue.form.durationInvalid' }
    : null
}

function toInput(option: OptionDraft, index: number): VariantInput {
  return {
    label: option.label.trim() || null,
    variant_type: option.variantType,
    sort_order: index + 1,
    regular_price: option.regularPrice.trim() || null,
    member_price: option.memberAvailable ? option.memberPrice.trim() || null : null,
    member_available: option.memberAvailable,
    is_starting_price: option.startingPrice,
    duration_minutes: option.duration.trim() ? Number(option.duration) : null,
  }
}

interface ServiceSheetProps {
  organizationId: string
  /** null = create a new service */
  service: Service | null
  categories: ServiceCategory[]
  onClose: () => void
  onSaved: () => void
}

/** Create a service with its priced options, or review/edit one. Read-only unless the user manages the catalogue. */
export function ServiceSheet({ organizationId, service, categories, onClose, onSaved }: ServiceSheetProps) {
  const { t } = useTranslation()
  const permissions = usePermissions()
  const canManage = permissions.can(Perm.CATALOGUE_MANAGE)
  const canSeeMapping = permissions.canAnywhere(Perm.MAPPING_READ)
  const creating = service === null
  const readOnly = !creating && !canManage

  const [name, setName] = useState(service?.name ?? '')
  const [categoryId, setCategoryId] = useState(service?.category_id ?? '')
  const [audience, setAudience] = useState<Audience>(service?.audience ?? 'all')
  const [duration, setDuration] = useState(service?.duration_minutes ? String(service.duration_minutes) : '')
  const [description, setDescription] = useState(service?.description ?? '')
  const [bestSeller, setBestSeller] = useState(service?.is_best_seller ?? false)
  const [status, setStatus] = useState<ServiceStatus>(service?.status ?? 'draft')
  const [options, setOptions] = useState<OptionDraft[]>([emptyOption()])
  const [errors, setErrors] = useState<{
    name?: FieldError
    duration?: FieldError
    options?: Record<number, FieldError>
  }>({})
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const run = async (action: () => Promise<unknown>) => {
    setSaving(true)
    setFailure(null)
    try {
      await action()
      onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setSaving(false)
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const nameError: FieldError = name.trim() ? null : { key: 'catalogue.form.nameRequired' }
    const durationError = minutesError(duration)
    const optionErrors: Record<number, FieldError> = {}
    if (creating) {
      options.forEach((option, index) => {
        const problem =
          priceError(option.regularPrice) ?? priceError(option.memberPrice) ?? minutesError(option.duration)
        if (problem) optionErrors[index] = problem
      })
    }
    setErrors({ name: nameError, duration: durationError, options: optionErrors })
    if (nameError || durationError || Object.keys(optionErrors).length > 0) return

    const base = {
      name: name.trim(),
      category_id: categoryId || null,
      audience,
      description: description.trim() || null,
      duration_minutes: duration.trim() ? Number(duration) : null,
      is_best_seller: bestSeller,
      status,
    }
    void run(() =>
      creating
        ? catalogueApi.createService(organizationId, { ...base, variants: options.map(toInput) })
        : catalogueApi.updateService(organizationId, service.id, base),
    )
  }

  const updateOption = (index: number, patch: Partial<OptionDraft>) =>
    setOptions((current) => current.map((option, i) => (i === index ? { ...option, ...patch } : option)))

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>{creating ? t('catalogue.form.newTitle') : service.name}</SheetTitle>
          <SheetDescription>
            {readOnly
              ? t('catalogue.form.readOnly')
              : creating
                ? t('catalogue.draftHint')
                : t('catalogue.form.editTitle')}
          </SheetDescription>
        </SheetHeader>

        <form className="space-y-4 px-4 pb-6" onSubmit={submit} noValidate>
          <FormField
            label={t('catalogue.form.name')}
            value={name}
            disabled={readOnly}
            error={errors.name}
            onChange={(e) => setName(e.target.value)}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label={t('catalogue.form.category')}
              value={categoryId}
              disabled={readOnly}
              onChange={(e) => setCategoryId(e.target.value)}
            >
              <option value="">{t('catalogue.uncategorised')}</option>
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </SelectField>
            <SelectField
              label={t('catalogue.form.audience')}
              value={audience}
              disabled={readOnly}
              onChange={(e) => setAudience(e.target.value as Audience)}
            >
              {AUDIENCES.map((a) => (
                <option key={a} value={a}>
                  {t(`audience.${a}`)}
                </option>
              ))}
            </SelectField>
            <FormField
              label={t('catalogue.form.duration')}
              inputMode="numeric"
              value={duration}
              disabled={readOnly}
              error={errors.duration}
              onChange={(e) => setDuration(e.target.value)}
            />
            <SelectField
              label={t('catalogue.form.status')}
              value={status}
              disabled={readOnly}
              help={t('catalogue.form.activeNeedsPrices')}
              onChange={(e) => setStatus(e.target.value as ServiceStatus)}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t(`status.${s}`)}
                </option>
              ))}
            </SelectField>
          </div>
          <p className="-mt-2 text-xs text-muted-foreground">{t('catalogue.form.durationHelp')}</p>
          <FormField
            label={t('catalogue.form.description')}
            value={description}
            disabled={readOnly}
            onChange={(e) => setDescription(e.target.value)}
          />
          <CheckField
            label={t('catalogue.form.bestSeller')}
            checked={bestSeller}
            disabled={readOnly}
            onChange={(e) => setBestSeller(e.target.checked)}
          />

          <section className="space-y-3">
            <h3 className="text-sm font-medium">{t('catalogue.form.options')}</h3>
            <p className="text-xs text-muted-foreground">{t('catalogue.form.priceHelp')}</p>
            {creating ? (
              <>
                {options.map((option, index) => (
                  <fieldset key={index} className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <FormField
                        label={t('catalogue.form.optionLabel')}
                        value={option.label}
                        onChange={(e) => updateOption(index, { label: e.target.value })}
                      />
                      <SelectField
                        label={t('catalogue.form.optionType')}
                        value={option.variantType}
                        onChange={(e) => updateOption(index, { variantType: e.target.value as VariantType })}
                      >
                        {VARIANT_TYPES.map((type) => (
                          <option key={type} value={type}>
                            {t(`variantTypes.${type}`)}
                          </option>
                        ))}
                      </SelectField>
                      <FormField
                        label={t('catalogue.form.regularPrice')}
                        inputMode="decimal"
                        value={option.regularPrice}
                        error={errors.options?.[index]}
                        onChange={(e) => updateOption(index, { regularPrice: e.target.value })}
                      />
                      <FormField
                        label={t('catalogue.form.memberPrice')}
                        inputMode="decimal"
                        value={option.memberPrice}
                        disabled={!option.memberAvailable}
                        onChange={(e) => updateOption(index, { memberPrice: e.target.value })}
                      />
                    </div>
                    <CheckField
                      label={t('catalogue.form.memberNotAvailable')}
                      checked={!option.memberAvailable}
                      onChange={(e) => updateOption(index, { memberAvailable: !e.target.checked, memberPrice: '' })}
                    />
                    <CheckField
                      label={t('catalogue.form.startingPrice')}
                      checked={option.startingPrice}
                      onChange={(e) => updateOption(index, { startingPrice: e.target.checked })}
                    />
                    {options.length > 1 ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setOptions(options.filter((_, i) => i !== index))}
                      >
                        {t('actions.remove')}
                      </Button>
                    ) : null}
                  </fieldset>
                ))}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setOptions([...options, emptyOption()])}
                >
                  {t('catalogue.form.addOption')}
                </Button>
              </>
            ) : (
              service.variants.map((variant) => (
                <VariantEditor
                  key={variant.id}
                  organizationId={organizationId}
                  service={service}
                  variant={variant}
                  readOnly={readOnly}
                  onSaved={onSaved}
                />
              ))
            )}
          </section>

          <FormError error={failure} />
          <div className="flex flex-wrap items-center gap-2">
            {!readOnly ? (
              <Button type="submit" disabled={saving}>
                {saving ? t('actions.saving') : creating ? t('catalogue.form.create') : t('actions.save')}
              </Button>
            ) : null}
            <Button type="button" variant="outline" onClick={onClose}>
              {t('actions.close')}
            </Button>
            {!creating && canSeeMapping ? (
              <Button variant="ghost" render={<Link to={`/catalogue/${service.id}/mapping`} />}>
                {t('catalogue.form.productUsage')}
              </Button>
            ) : null}
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

function VariantEditor({
  organizationId,
  service,
  variant,
  readOnly,
  onSaved,
}: {
  organizationId: string
  service: Service
  variant: ServiceVariant
  readOnly: boolean
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [regular, setRegular] = useState(variant.regular_price ?? '')
  const [member, setMember] = useState(variant.member_price ?? '')
  const [memberAvailable, setMemberAvailable] = useState(variant.member_available)
  const [problem, setProblem] = useState<FieldError>(null)
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const save = async () => {
    const invalid = priceError(regular) ?? priceError(member)
    setProblem(invalid)
    if (invalid) return
    setSaving(true)
    setFailure(null)
    try {
      await catalogueApi.updateVariant(organizationId, service.id, variant.id, {
        regular_price: regular.trim() || null,
        member_price: memberAvailable ? member.trim() || null : null,
        member_available: memberAvailable,
      })
      onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setSaving(false)
    }
  }

  return (
    <fieldset className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
      <legend className="flex items-center gap-2 px-1 text-sm font-medium">
        {variant.label ?? t('variantTypes.standard')}
        <StatusBadge status={variant.status} />
      </legend>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField
          label={t('catalogue.form.regularPrice')}
          inputMode="decimal"
          value={regular}
          disabled={readOnly}
          error={problem}
          onChange={(e) => setRegular(e.target.value)}
        />
        <FormField
          label={t('catalogue.form.memberPrice')}
          inputMode="decimal"
          value={member}
          disabled={readOnly || !memberAvailable}
          onChange={(e) => setMember(e.target.value)}
        />
      </div>
      <CheckField
        label={t('catalogue.form.memberNotAvailable')}
        checked={!memberAvailable}
        disabled={readOnly}
        onChange={(e) => {
          setMemberAvailable(!e.target.checked)
          if (e.target.checked) setMember('')
        }}
      />
      <FormError error={failure} />
      {!readOnly ? (
        <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => void save()}>
          {t('catalogue.form.saveOption')}
        </Button>
      ) : null}
    </fieldset>
  )
}

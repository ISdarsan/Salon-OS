import type { ParseKeys } from 'i18next'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { CustomerLookupPanel } from '@/components/access/CustomerLookupPanel'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useResource } from '@/hooks/useResource'
import { catalogueApi } from '@/services/phase3Service'
import { appointmentApi, customerApi } from '@/services/phase4Service'
import type { Availability, Customer, Service } from '@/types/api'

// --------------------------------------------------------------------------- customer
export type CustomerChoice =
  { kind: 'existing'; customer: Customer } | { kind: 'new'; fullName: string; phone: string } | null

interface CustomerPickerProps {
  organizationId: string
  value: CustomerChoice
  onChange: (value: CustomerChoice) => void
  /** The branch the appointment is for: lets a found customer be linked to it (branch-limited directory). */
  branchId?: string | null
}

/** Find an existing customer or enter a new one (a customer needs no login to be booked). */
export function CustomerPicker({ organizationId, value, onChange, branchId = null }: CustomerPickerProps) {
  const { t } = useTranslation()
  const [mode, setMode] = useState<'search' | 'new'>(value?.kind === 'new' ? 'new' : 'search')
  const [query, setQuery] = useState('')
  const trimmed = query.trim()
  const results = useResource(
    (signal) => customerApi.search(organizationId, trimmed, signal),
    [organizationId, trimmed],
    mode === 'search' && trimmed.length >= 2,
  )
  const selected = value?.kind === 'existing' ? value.customer : null

  return (
    <fieldset className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
      <legend className="px-1 text-sm font-medium">{t('pickers.customer')}</legend>
      {mode === 'search' ? (
        <>
          {selected ? (
            <p className="flex items-center justify-between gap-2 text-sm">
              <span>
                <strong>{selected.full_name}</strong>
                {selected.phone ? ` · ${selected.phone}` : ''}
              </span>
              <Button type="button" size="sm" variant="ghost" onClick={() => onChange(null)}>
                {t('pickers.changeCustomer')}
              </Button>
            </p>
          ) : (
            <>
              <div className="space-y-1.5">
                <label htmlFor="customer-search" className="text-sm font-medium">
                  {t('pickers.searchCustomer')}
                </label>
                <Input id="customer-search" value={query} onChange={(event) => setQuery(event.target.value)} />
              </div>
              {results.data && results.data.items.length > 0 ? (
                <ul className="divide-y rounded-lg border" aria-label={t('pickers.customerResults')}>
                  {results.data.items.map((customer) => (
                    <li key={customer.id}>
                      <button
                        type="button"
                        className="w-full px-3 py-2 text-left text-sm hover:bg-muted"
                        onClick={() => onChange({ kind: 'existing', customer })}
                      >
                        {customer.full_name}
                        {customer.phone ? ` · ${customer.phone}` : ''}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : trimmed.length >= 2 && results.data ? (
                <p className="text-sm text-muted-foreground">{t('pickers.noCustomers')}</p>
              ) : null}
            </>
          )}
          {!selected ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setMode('new')
                onChange({ kind: 'new', fullName: trimmed, phone: '' })
              }}
            >
              {t('pickers.newCustomer')}
            </Button>
          ) : null}
        </>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField
            label={t('pickers.customerName')}
            value={value?.kind === 'new' ? value.fullName : ''}
            onChange={(event) =>
              onChange({ kind: 'new', fullName: event.target.value, phone: value?.kind === 'new' ? value.phone : '' })
            }
          />
          <FormField
            label={t('pickers.customerPhone')}
            inputMode="tel"
            value={value?.kind === 'new' ? value.phone : ''}
            onChange={(event) =>
              onChange({
                kind: 'new',
                fullName: value?.kind === 'new' ? value.fullName : '',
                phone: event.target.value,
              })
            }
          />
          <CustomerLookupPanel
            organizationId={organizationId}
            branchId={branchId}
            phone={value?.kind === 'new' ? value.phone : ''}
            onUse={(match) => {
              onChange({
                kind: 'existing',
                customer: {
                  id: match.customer_id,
                  full_name: match.display_name,
                  phone: null,
                  email: null,
                  notes: null,
                  status: 'active',
                },
              })
              setMode('search')
            }}
          />
          <div className="sm:col-span-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setMode('search')
                onChange(null)
              }}
            >
              {t('pickers.useExisting')}
            </Button>
          </div>
        </div>
      )}
    </fieldset>
  )
}

// --------------------------------------------------------------------------- services
export interface ServiceSelection {
  serviceId: string
  variantId: string | null
}

interface ServicePickerProps {
  organizationId: string
  value: ServiceSelection[]
  onChange: (value: ServiceSelection[]) => void
}

/** Active services only. A missing duration is shown as "not set", never filled in. */
export function ServicePicker({ organizationId, value, onChange }: ServicePickerProps) {
  const { t } = useTranslation()
  const services = useResource(
    (signal) => catalogueApi.services(organizationId, { status: 'active', limit: 200 }, signal),
    [organizationId],
  )
  const chosen = (service: Service) => value.find((item) => item.serviceId === service.id)
  const toggle = (service: Service, on: boolean) =>
    onChange(
      on ? [...value, { serviceId: service.id, variantId: null }] : value.filter((v) => v.serviceId !== service.id),
    )
  const setVariant = (service: Service, variantId: string) =>
    onChange(value.map((v) => (v.serviceId === service.id ? { ...v, variantId: variantId || null } : v)))

  return (
    <fieldset className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
      <legend className="px-1 text-sm font-medium">{t('pickers.services')}</legend>
      {services.loading ? <p className="text-sm text-muted-foreground">{t('common.loading')}</p> : null}
      {services.error ? <p className="text-sm text-destructive">{t('pickers.servicesFailed')}</p> : null}
      {services.data && services.data.items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('pickers.noServices')}</p>
      ) : null}
      <ul className="max-h-56 space-y-1 overflow-y-auto">
        {services.data?.items.map((service) => {
          const selection = chosen(service)
          const activeVariants = service.variants.filter((variant) => variant.status === 'active' && variant.label)
          return (
            <li key={service.id} className="space-y-1">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 rounded border-input accent-primary"
                  checked={!!selection}
                  onChange={(event) => toggle(service, event.target.checked)}
                />
                <span>{service.name}</span>
                <span className="text-xs text-muted-foreground">
                  {service.duration_minutes
                    ? t('actions.minutes', { count: service.duration_minutes })
                    : t('pickers.durationNotSet')}
                </span>
              </label>
              {selection && activeVariants.length > 0 ? (
                <div className="pl-6">
                  <SelectField
                    label={t('pickers.option', { service: service.name })}
                    value={selection.variantId ?? ''}
                    onChange={(event) => setVariant(service, event.target.value)}
                  >
                    <option value="">{t('actions.notSet')}</option>
                    {activeVariants.map((variant) => (
                      <option key={variant.id} value={variant.id}>
                        {variant.label}
                      </option>
                    ))}
                  </SelectField>
                </div>
              ) : null}
            </li>
          )
        })}
      </ul>
    </fieldset>
  )
}

// --------------------------------------------------------------------------- stylist with availability
interface StylistChoiceProps {
  organizationId: string
  branchId: string
  /** Absolute instant being asked about; availability is shown only when it is known. */
  startsAt: string | null
  services: ServiceSelection[]
  value: string
  onChange: (staffId: string) => void
  label: string
  /** Customers cannot see availability; they just pick a person. */
  showAvailability?: boolean
  noneLabel?: string
}

function describeAvailability(
  entry: Availability['candidates'][number] | undefined,
  translate: (key: string) => string,
): string {
  if (!entry) return ''
  const reasons = entry.reasons
    .filter((reason) => reason !== 'duration_unknown')
    .map((reason) => translate(`availability.reasons.${reason}`))
    .join(', ')
  return `${translate(`availability.status.${entry.status}`)}${reasons ? ` (${reasons})` : ''}`
}

export function StylistChoice({
  organizationId,
  branchId,
  startsAt,
  services,
  value,
  onChange,
  label,
  showAvailability = true,
  noneLabel,
}: StylistChoiceProps) {
  const { t } = useTranslation()
  const translateKey = (key: string) => t(key as ParseKeys)
  const serviceKey = services.map((s) => `${s.serviceId}:${s.variantId ?? ''}`)
  const stylists = useResource(
    (signal) => appointmentApi.stylists(organizationId, branchId, signal),
    [organizationId, branchId],
  )
  const availability = useResource(
    (signal) =>
      appointmentApi.availability(
        organizationId,
        branchId,
        { starts_at: startsAt ?? '', services: serviceKey },
        signal,
      ),
    [organizationId, branchId, startsAt, serviceKey.join(',')],
    showAvailability && !!startsAt,
  )
  const byId = new Map(availability.data?.candidates.map((entry) => [entry.staff_id, entry]))
  const selected = value ? byId.get(value) : undefined

  return (
    <div className="space-y-2">
      <SelectField label={label} value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{noneLabel ?? t('pickers.anyStylist')}</option>
        {stylists.data?.map((stylist) => {
          const note = showAvailability ? describeAvailability(byId.get(stylist.id), translateKey) : ''
          return (
            <option key={stylist.id} value={stylist.id}>
              {stylist.name}
              {note ? ` — ${note}` : ''}
            </option>
          )
        })}
      </SelectField>
      {stylists.data && stylists.data.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('pickers.noStylists')}</p>
      ) : null}
      {showAvailability && availability.data && !availability.data.duration_known ? (
        <p className="text-sm text-muted-foreground">{t('availability.durationUnknown')}</p>
      ) : null}
      {selected?.status === 'unverified' ? (
        <p className="text-sm text-muted-foreground">{t('availability.unverifiedHelp')}</p>
      ) : null}
      {selected?.status === 'unavailable' ? (
        <p role="status" className="text-sm text-destructive">
          {t('availability.unavailableHelp')}
        </p>
      ) : null}
    </div>
  )
}

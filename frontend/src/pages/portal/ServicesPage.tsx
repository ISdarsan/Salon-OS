import { PageHeader } from '@/components/ui/page-header'
import { FilterBar } from '@/components/ui/surface'
import { Scissors } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { SelectField } from '@/components/forms/SelectField'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { portalApi } from '@/services/portalService'
import type { PortalServiceItem, PortalVariant } from '@/types/portal'
import {} from './portalUi'
import { usePortalMe } from './usePortalMe'

/** Browse published services and options. Unknown prices and durations are shown as "confirmed by the salon", never as 0. */
export function ServicesPage() {
  const { t } = useTranslation()
  useDocumentTitle('cportal.servicesTitle')
  const format = useFormatters()
  const { organizationId } = usePortalMe()
  const [branchId, setBranchId] = useState('')
  const [category, setCategory] = useState('')
  const [query, setQuery] = useState('')

  const branches = useResource(
    (signal) => portalApi.branches(organizationId, signal),
    [organizationId],
    !!organizationId,
  )
  const catalogue = useResource(
    (signal) => portalApi.catalogue(organizationId, branchId || undefined, signal),
    [organizationId, branchId],
    !!organizationId,
  )
  const stylists = useResource(
    (signal) => portalApi.stylists(organizationId, branchId, signal),
    [organizationId, branchId],
    !!organizationId && !!branchId,
  )

  const price = (variant: PortalVariant) =>
    variant.price === null
      ? t('cportal.priceNotPublished')
      : `${variant.price_is_starting ? `${t('cportal.priceFrom')} ` : ''}${format.currency(Number(variant.price))}`
  const duration = (service: PortalServiceItem) =>
    service.duration_minutes ? t('actions.minutes', { count: service.duration_minutes }) : t('cportal.durationByPhone')

  const visible = (items: PortalServiceItem[]) =>
    items.filter(
      (s) =>
        (!category || s.category_id === category) &&
        (!query.trim() || `${s.name} ${s.description ?? ''}`.toLowerCase().includes(query.trim().toLowerCase())),
    )

  return (
    <section className="space-y-5">
      <PageHeader title={t('cportal.servicesTitle')} description={t('cportal.servicesText')} />

      <FilterBar label={t('cportal.servicesTitle')}>
        <div className="space-y-1.5">
          <label htmlFor="svc-search" className="text-sm font-medium">
            {t('cportal.searchServices')}
          </label>
          <Input id="svc-search" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <SelectField label={t('cportal.filterCategory')} value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">{t('cportal.allCategories')}</option>
          {catalogue.data?.categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </SelectField>
        <SelectField label={t('cportal.filterBranch')} value={branchId} onChange={(e) => setBranchId(e.target.value)}>
          <option value="">{t('cportal.allBranches')}</option>
          {branches.data?.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </SelectField>
      </FilterBar>

      <DataBoundary
        resource={catalogue}
        isEmpty={(data) => visible(data.services).length === 0}
        emptyIcon={Scissors}
        emptyTitle={query || category ? t('cportal.noMatches') : t('cportal.noServicesTitle')}
        emptyDescription={t('cportal.noServicesDescription')}
        loadFailed={t('cportal.loadFailed')}
      >
        {(data) => (
          <ul className="grid gap-3 md:grid-cols-2">
            {visible(data.services).map((service, index) => (
              <li
                key={service.id}
                className="reveal lift space-y-3 rounded-2xl border bg-card p-5 shadow-card"
                style={{ ['--i' as string]: Math.min(index, 8) }}
              >
                <div className="space-y-1">
                  <h2 className="text-base font-semibold">{service.name}</h2>
                  {service.description ? <p className="text-sm text-muted-foreground">{service.description}</p> : null}
                  <p className="text-xs text-muted-foreground">{duration(service)}</p>
                </div>
                {service.variants.length > 0 ? (
                  <ul className="divide-y divide-border/60 rounded-xl bg-muted/60 text-sm">
                    {service.variants.map((variant) => (
                      <li key={variant.id} className="flex items-center justify-between gap-3 px-3 py-2">
                        <span>{variant.label ?? t('cportal.standardOption')}</span>
                        <span className="font-semibold tabular-nums">{price(variant)}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">{t('cportal.priceNotPublished')}</p>
                )}
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>

      {branchId ? (
        <section aria-labelledby="stylists-heading" className="space-y-2">
          <h2 id="stylists-heading" className="text-lg font-semibold">
            {t('cportal.ourStylists')}
          </h2>
          {stylists.data && stylists.data.length > 0 ? (
            <ul className="flex flex-wrap gap-2">
              {stylists.data.map((s) => (
                <li key={s.id} className="rounded-full border px-3 py-1 text-sm">
                  {s.name}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">{t('cportal.noStylists')}</p>
          )}
        </section>
      ) : null}

      <Button render={<Link to="/customer/book" />} size="lg">
        {t('cportal.bookNow')}
      </Button>
    </section>
  )
}

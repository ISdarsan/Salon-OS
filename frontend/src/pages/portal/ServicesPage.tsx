import { PageHeader } from '@/components/ui/page-header'
import { Scissors } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { SelectField } from '@/components/forms/SelectField'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { cn } from '@/lib/utils'
import { useFormatters } from '@/lib/format'
import { portalApi } from '@/services/portalService'
import type { PortalServiceItem, PortalVariant } from '@/types/portal'
import { usePortalMe } from './usePortalMe'

const UNCATEGORISED = '__none__'

/** Browse published services and options, as an editorial menu grouped by category, not a repeated card grid. */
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

  const matches = (s: PortalServiceItem) =>
    (!category || (category === UNCATEGORISED ? s.category_id === null : s.category_id === category)) &&
    (!query.trim() || `${s.name} ${s.description ?? ''}`.toLowerCase().includes(query.trim().toLowerCase()))

  /** One section per category, in the order the salon defined them; services without one close the menu. */
  const sections = useMemo(() => {
    const data = catalogue.data
    if (!data) return []
    const groups = data.categories.map((c) => ({
      id: c.id,
      name: c.name,
      items: data.services.filter((s) => s.category_id === c.id && matches(s)),
    }))
    const loose = data.services.filter((s) => s.category_id === null && matches(s))
    return loose.length > 0 ? [...groups, { id: UNCATEGORISED, name: t('cportal.otherServices'), items: loose }] : groups
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalogue.data, category, query])

  const totalVisible = sections.reduce((sum, section) => sum + section.items.length, 0)

  return (
    <section className="page-enter space-y-7">
      <PageHeader title={t('cportal.servicesTitle')} description={t('cportal.servicesText')} />

      <div className="flex flex-col gap-4 rounded-2xl border bg-card p-4 shadow-card md:flex-row md:items-end md:justify-between">
        <div className="min-w-0 flex-1">
          <label htmlFor="svc-search" className="text-sm font-medium">
            {t('cportal.searchServices')}
          </label>
          <Input id="svc-search" className="mt-1.5" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <div className="w-full md:w-56">
          <SelectField label={t('cportal.filterBranch')} value={branchId} onChange={(e) => setBranchId(e.target.value)}>
            <option value="">{t('cportal.allBranches')}</option>
            {branches.data?.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </SelectField>
        </div>
      </div>

      {catalogue.data && catalogue.data.categories.length > 0 ? (
        <div role="group" aria-label={t('cportal.filterCategory')} className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
          <button
            type="button"
            onClick={() => setCategory('')}
            className={cn(
              'press shrink-0 rounded-full border px-4 py-2 text-sm font-medium transition-colors',
              category === '' ? 'border-transparent bg-primary text-primary-foreground' : 'hover:bg-muted',
            )}
          >
            {t('cportal.allCategories')}
          </button>
          {catalogue.data.categories.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setCategory(c.id)}
              className={cn(
                'press shrink-0 rounded-full border px-4 py-2 text-sm font-medium transition-colors',
                category === c.id ? 'border-transparent bg-primary text-primary-foreground' : 'hover:bg-muted',
              )}
            >
              {c.name}
            </button>
          ))}
        </div>
      ) : null}

      <DataBoundary
        resource={catalogue}
        isEmpty={() => totalVisible === 0}
        emptyIcon={Scissors}
        emptyTitle={query || category ? t('cportal.noMatches') : t('cportal.noServicesTitle')}
        emptyDescription={t('cportal.noServicesDescription')}
        loadFailed={t('cportal.loadFailed')}
      >
        {() => {
          const populated = sections.filter((section) => section.items.length > 0)
          const showHeadings = populated.length > 1
          return (
            <div className="space-y-10">
              {populated.map((section, sIndex) => (
                <section key={section.id} aria-labelledby={showHeadings ? `cat-${section.id}` : undefined} className="reveal" style={{ ['--i' as string]: sIndex }}>
                  {showHeadings ? (
                    <div className="mb-3 flex items-baseline gap-4">
                      <h2 id={`cat-${section.id}`} className="hero-title shrink-0 text-2xl md:text-3xl">
                        {section.name}
                      </h2>
                      <span aria-hidden="true" className="h-px flex-1 bg-border" />
                    </div>
                  ) : null}
                  <ul className="divide-y rounded-2xl border bg-card shadow-card">
                    {section.items.map((service) => (
                      <li key={service.id} className="flex flex-col gap-3 p-5 sm:flex-row sm:items-start sm:justify-between sm:gap-6">
                        <div className="min-w-0 flex-1 space-y-1">
                          <p className="font-heading text-lg">{service.name}</p>
                          {service.description ? (
                            <p className="text-sm text-muted-foreground">{service.description}</p>
                          ) : null}
                          <p className="text-xs tracking-wide text-muted-foreground uppercase">{duration(service)}</p>
                        </div>
                        {service.variants.length > 1 ? (
                          <ul className="shrink-0 space-y-1 text-right sm:min-w-40">
                            {service.variants.map((variant) => (
                              <li key={variant.id} className="flex items-center justify-between gap-4 text-sm sm:justify-end">
                                <span className="text-muted-foreground sm:order-1">
                                  {variant.label ?? t('cportal.standardOption')}
                                </span>
                                <span className="font-semibold tabular-nums">{price(variant)}</span>
                              </li>
                            ))}
                          </ul>
                        ) : service.variants[0] ? (
                          <p className="shrink-0 text-right text-lg font-semibold tabular-nums">
                            {price(service.variants[0])}
                          </p>
                        ) : (
                          <p className="shrink-0 text-sm text-muted-foreground">{t('cportal.priceNotPublished')}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )
        }}
      </DataBoundary>

      {branchId && stylists.data && stylists.data.length > 0 ? (
        <section aria-labelledby="stylists-heading" className="reveal space-y-2">
          <h2 id="stylists-heading" className="hero-title text-xl">
            {t('cportal.ourStylists')}
          </h2>
          <ul className="flex flex-wrap gap-2">
            {stylists.data.map((s) => (
              <li key={s.id} className="rounded-full border bg-card px-3 py-1.5 text-sm shadow-xs">
                {s.name}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <div className="sticky bottom-4 flex justify-center md:static md:justify-start">
        <Button render={<Link to="/customer/book" />} size="lg" className="shadow-raised">
          {t('cportal.bookNow')}
        </Button>
      </div>
    </section>
  )
}

import { Scissors } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { SelectField } from '@/components/forms/SelectField'
import { Pager } from '@/components/Pager'
import { StatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { priceRange } from '@/lib/money'
import { Perm } from '@/lib/permissions'
import { catalogueApi } from '@/services/phase3Service'
import type { Audience, Service, ServiceStatus } from '@/types/api'
import { ServiceSheet } from './ServiceSheet'

const PAGE_SIZE = 25
const STATUSES: ServiceStatus[] = ['draft', 'active', 'inactive', 'archived']

/** The service catalogue as the signed-in user may see it (managers also see drafts). */
export function CataloguePage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.catalogue')
  const { current } = useOrganization()
  const permissions = usePermissions()
  const formatters = useFormatters()
  const organizationId = current?.id ?? ''
  const canManage = permissions.can(Perm.CATALOGUE_MANAGE)

  const [query, setQuery] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [status, setStatus] = useState('')
  const [audience, setAudience] = useState('')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Service | 'new' | null>(null)

  const categories = useResource(
    (signal) => catalogueApi.categories(organizationId, signal),
    [organizationId],
    !!organizationId,
  )
  const services = useResource(
    (signal) =>
      catalogueApi.services(
        organizationId,
        {
          q: query.trim() || undefined,
          category_id: categoryId || undefined,
          status: status || undefined,
          audience: audience || undefined,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
    [organizationId, query, categoryId, status, audience, offset],
    !!organizationId,
  )

  const categoryName = (id: string | null) =>
    id ? (categories.data?.find((c) => c.id === id)?.name ?? '') : t('catalogue.uncategorised')
  const filtering = Boolean(query || categoryId || status || audience)
  const reset = (apply: () => void) => {
    apply()
    setOffset(0)
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{t('catalogue.title')}</h1>
          <p className="text-muted-foreground">{t('catalogue.description')}</p>
        </div>
        {canManage ? <Button onClick={() => setSelected('new')}>{t('catalogue.newService')}</Button> : null}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1.5">
          <label htmlFor="catalogue-search" className="text-sm font-medium">
            {t('catalogue.search')}
          </label>
          <Input id="catalogue-search" value={query} onChange={(e) => reset(() => setQuery(e.target.value))} />
        </div>
        <SelectField
          label={t('catalogue.columns.category')}
          value={categoryId}
          onChange={(e) => reset(() => setCategoryId(e.target.value))}
        >
          <option value="">{t('catalogue.allCategories')}</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t('catalogue.columns.audience')}
          value={audience}
          onChange={(e) => reset(() => setAudience(e.target.value))}
        >
          <option value="">{t('catalogue.allAudiences')}</option>
          {(['all', 'women', 'men'] as Audience[]).map((a) => (
            <option key={a} value={a}>
              {t(`audience.${a}`)}
            </option>
          ))}
        </SelectField>
        {canManage ? (
          <SelectField
            label={t('catalogue.columns.status')}
            value={status}
            onChange={(e) => reset(() => setStatus(e.target.value))}
          >
            <option value="">{t('catalogue.allStatuses')}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </SelectField>
        ) : null}
      </div>

      {services.loading ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : services.error ? (
        <ErrorScreen
          fullScreen={false}
          error={services.error}
          description={t('catalogue.loadFailed')}
          onRetry={services.reload}
        />
      ) : !services.data || services.data.items.length === 0 ? (
        <EmptyState
          icon={Scissors}
          title={filtering ? t('catalogue.noMatches') : t('catalogue.emptyTitle')}
          description={filtering ? undefined : t('catalogue.emptyDescription')}
        />
      ) : (
        <>
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-sm">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  {(['name', 'audience', 'category', 'options', 'price', 'duration', 'status'] as const).map(
                    (column) => (
                      <th key={column} scope="col" className="px-4 py-2 font-medium">
                        {t(`catalogue.columns.${column}`)}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {services.data.items.map((service) => {
                  const range = priceRange(service.variants, (amount) => formatters.currency(amount))
                  const live = service.variants.filter((v) => v.status !== 'archived')
                  return (
                    <tr key={service.id} className="border-b last:border-0">
                      <th scope="row" className="px-4 py-3 font-medium">
                        <button
                          type="button"
                          className="text-left underline-offset-4 hover:underline"
                          onClick={() => setSelected(service)}
                        >
                          {service.name}
                        </button>
                        {service.is_best_seller ? (
                          <Badge variant="secondary" className="ml-2">
                            {t('catalogue.bestSeller')}
                          </Badge>
                        ) : null}
                      </th>
                      <td className="px-4 py-3">{t(`audience.${service.audience}`)}</td>
                      <td className="px-4 py-3">{categoryName(service.category_id)}</td>
                      <td className="px-4 py-3">{live.length}</td>
                      <td className="px-4 py-3">
                        {range ?? <Badge variant="destructive">{t('catalogue.priceMissing')}</Badge>}
                      </td>
                      <td className="px-4 py-3">
                        {service.missing_duration ? (
                          <span className="text-muted-foreground">{t('catalogue.durationMissing')}</span>
                        ) : (
                          t('actions.minutes', {
                            count:
                              service.duration_minutes ?? live.find((v) => v.duration_minutes)?.duration_minutes ?? 0,
                          })
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={service.status} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <Pager offset={offset} limit={PAGE_SIZE} total={services.data.total} onChange={setOffset} />
        </>
      )}

      {selected ? (
        <ServiceSheet
          key={selected === 'new' ? 'new' : selected.id}
          organizationId={organizationId}
          service={selected === 'new' ? null : selected}
          categories={categories.data ?? []}
          onClose={() => setSelected(null)}
          onSaved={() => {
            setSelected(null)
            services.reload()
          }}
        />
      ) : null}
    </section>
  )
}

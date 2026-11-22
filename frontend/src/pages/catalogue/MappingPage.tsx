import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { StatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { formatQuantity } from '@/lib/money'
import { Perm } from '@/lib/permissions'
import { mappingApi, productApi } from '@/services/phase3Service'
import type { MappingLine, Product, ProductGroup, Service } from '@/types/api'
import { MappingLineSheet } from './MappingLineSheet'

/** What one service consumes: reviewable lines, approval, and the lines that apply to a chosen branch/option. */
export function MappingPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.mapping')
  const { serviceId = '' } = useParams()
  const { current } = useOrganization()
  const { branches } = useBranch()
  const permissions = usePermissions()
  const formatters = useFormatters()
  const organizationId = current?.id ?? ''
  const enabled = !!organizationId && !!serviceId

  const [adding, setAdding] = useState(false)
  const [effBranch, setEffBranch] = useState('')
  const [effVariant, setEffVariant] = useState('')
  const [actionFailure, setActionFailure] = useState<unknown>(null)

  const service = useResource(
    (signal) => mappingApi.service(organizationId, serviceId, signal),
    [organizationId, serviceId],
    enabled,
  )
  const lines = useResource(
    (signal) => mappingApi.list(organizationId, { service_id: serviceId, limit: 200 }, signal),
    [organizationId, serviceId],
    enabled,
  )
  const products = useResource(
    (signal) => productApi.list(organizationId, { limit: 200 }, signal),
    [organizationId],
    enabled && permissions.canAnywhere(Perm.PRODUCT_READ),
  )
  const groups = useResource(
    (signal) => productApi.groups(organizationId, signal),
    [organizationId],
    enabled && permissions.canAnywhere(Perm.PRODUCT_READ),
  )
  const effective = useResource(
    (signal) =>
      mappingApi.effective(
        organizationId,
        serviceId,
        { branch_id: effBranch || undefined, variant_id: effVariant || undefined },
        signal,
      ),
    [organizationId, serviceId, effBranch, effVariant, lines.data],
    enabled,
  )

  const productList: Product[] = products.data?.items ?? []
  const groupList: ProductGroup[] = groups.data ?? []
  const componentName = (line: Pick<MappingLine, 'product_id' | 'product_group_id'>) =>
    line.product_id
      ? (productList.find((p) => p.id === line.product_id)?.name ?? '…')
      : (groupList.find((g) => g.id === line.product_group_id)?.name ?? '…')
  const branchName = (id: string | null) =>
    id ? (branches.find((b) => b.id === id)?.name ?? '…') : t('mapping.scopeDefault')
  const variantName = (svc: Service, id: string | null) =>
    id ? (svc.variants.find((v) => v.id === id)?.label ?? t('variantTypes.standard')) : t('mapping.allOptions')

  const canManageLine = (line: MappingLine) => permissions.can(Perm.MAPPING_MANAGE, line.branch_id)
  const act = async (action: () => Promise<unknown>) => {
    setActionFailure(null)
    try {
      await action()
      lines.reload()
    } catch (error) {
      setActionFailure(error)
    }
  }

  const amountText = (
    line: Pick<MappingLine, 'quantity_mode' | 'quantity' | 'quantity_min' | 'quantity_max' | 'unit'>,
  ) => {
    const formatted = formatQuantity(line.quantity_mode, line.quantity, line.quantity_min, line.quantity_max, line.unit)
    if (formatted.kind === 'actual') return t('mapping.staffEnter')
    if (formatted.kind === 'excluded') return t('mapping.notUsed')
    return formatted.text
  }

  if (service.loading || lines.loading) {
    return <Skeleton className="h-40 w-full" role="status" aria-label={t('common.loading')} />
  }
  if (service.error || lines.error || !service.data) {
    return (
      <ErrorScreen
        fullScreen={false}
        error={service.error ?? lines.error}
        description={t('mapping.loadFailed')}
        onRetry={() => {
          service.reload()
          lines.reload()
        }}
      />
    )
  }
  const svc = service.data
  const items = lines.data?.items ?? []

  return (
    <section className="space-y-6">
      <div className="space-y-1">
        <Link to="/catalogue" className="text-sm text-muted-foreground underline-offset-4 hover:underline">
          {t('mapping.back')}
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{svc.name}</h1>
            <p className="text-muted-foreground">{t('mapping.description')}</p>
          </div>
          {permissions.canAnywhere(Perm.MAPPING_MANAGE) ? (
            <Button onClick={() => setAdding(true)}>{t('mapping.addLine')}</Button>
          ) : null}
        </div>
      </div>

      <FormError error={actionFailure} />

      {items.length === 0 ? (
        <EmptyState icon={FlaskConical} title={t('mapping.emptyTitle')} description={t('mapping.emptyDescription')} />
      ) : (
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-muted-foreground">
              <tr>
                {(['component', 'scope', 'amount', 'period', 'status'] as const).map((c) => (
                  <th key={c} scope="col" className="px-4 py-2 font-medium">
                    {t(`mapping.columns.${c}`)}
                  </th>
                ))}
                <th scope="col" className="px-4 py-2" />
              </tr>
            </thead>
            <tbody>
              {items.map((line) => (
                <tr key={line.id} className="border-b align-top last:border-0">
                  <th scope="row" className="px-4 py-3 font-medium">
                    {componentName(line)}
                    {line.source_text ? (
                      <span className="block text-xs font-normal text-muted-foreground">
                        {t('mapping.originalWording', { text: line.source_text })}
                      </span>
                    ) : null}
                    {line.notes ? (
                      <span className="block text-xs font-normal text-muted-foreground">{line.notes}</span>
                    ) : null}
                  </th>
                  <td className="px-4 py-3">
                    {branchName(line.branch_id)}
                    <span className="block text-xs text-muted-foreground">{variantName(svc, line.variant_id)}</span>
                  </td>
                  <td className="px-4 py-3">{amountText(line)}</td>
                  <td className="px-4 py-3">
                    {t('mapping.from', { date: formatters.date(line.effective_from) })}
                    {line.effective_to ? (
                      <span className="block">{t('mapping.until', { date: formatters.date(line.effective_to) })}</span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={line.status} />
                  </td>
                  <td className="px-4 py-3">
                    {canManageLine(line) && line.status !== 'archived' ? (
                      <div className="flex gap-2">
                        {line.status === 'draft' ? (
                          <Button size="sm" onClick={() => void act(() => mappingApi.approve(organizationId, line.id))}>
                            {t('mapping.approve')}
                          </Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void act(() => mappingApi.archive(organizationId, line.id))}
                        >
                          {t('mapping.archive')}
                        </Button>
                      </div>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {items.some((l) => l.status === 'draft') ? (
        <p className="text-sm text-muted-foreground">{t('mapping.draftNotice')}</p>
      ) : null}

      <section className="space-y-3 rounded-2xl border bg-card p-5 shadow-card" aria-labelledby="effective-heading">
        <div>
          <h2 id="effective-heading" className="text-base font-medium">
            {t('mapping.effective.title')}
          </h2>
          <p className="text-sm text-muted-foreground">{t('mapping.effective.help')}</p>
        </div>
        <div className="grid max-w-xl gap-4 sm:grid-cols-2">
          <SelectField
            label={t('mapping.effective.branch')}
            value={effBranch}
            onChange={(e) => setEffBranch(e.target.value)}
          >
            <option value="">{t('mapping.effective.organization')}</option>
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </SelectField>
          <SelectField
            label={t('mapping.effective.option')}
            value={effVariant}
            onChange={(e) => setEffVariant(e.target.value)}
          >
            <option value="">{t('mapping.allOptions')}</option>
            {svc.variants
              .filter((v) => v.status !== 'archived')
              .map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label ?? t('variantTypes.standard')}
                </option>
              ))}
          </SelectField>
        </div>
        {effective.data && effective.data.components.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('mapping.effective.none')}</p>
        ) : (
          <ul className="divide-y rounded-lg border">
            {effective.data?.components.map((component) => (
              <li
                key={component.line_id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm"
              >
                <span className="font-medium">{componentName(component)}</span>
                <span className="flex items-center gap-2">
                  {amountText(component)}
                  {component.needs_entry ? <Badge variant="outline">{t('mapping.effective.needsEntry')}</Badge> : null}
                  <Badge variant="secondary">
                    {component.scope === 'branch'
                      ? t('mapping.effective.fromBranch')
                      : t('mapping.effective.fromDefault')}
                  </Badge>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {adding ? (
        <MappingLineSheet
          organizationId={organizationId}
          service={svc}
          products={productList.filter((p) => p.status === 'active')}
          groups={groupList.filter((g) => g.status === 'active')}
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false)
            lines.reload()
          }}
        />
      ) : null}
    </section>
  )
}

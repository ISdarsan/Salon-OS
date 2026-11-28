import { PageHeader } from '@/components/ui/page-header'
import { FlaskConical } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Pager } from '@/components/Pager'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import type { FieldError } from '@/lib/forms'
import { trimDecimal } from '@/lib/money'
import { Perm } from '@/lib/permissions'
import { productApi } from '@/services/phase3Service'
import type { Product, ProductGroup, Unit } from '@/types/api'

const PAGE_SIZE = 25
const UNITS: Unit[] = ['g', 'ml', 'piece', 'kit']
const POSITIVE = /^\d{1,9}(\.\d{1,3})?$/

type Tab = 'products' | 'groups'

export function ProductsPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.products')
  const { current } = useOrganization()
  const canManage = usePermissions().can(Perm.PRODUCT_MANAGE)
  const organizationId = current?.id ?? ''

  const [tab, setTab] = useState<Tab>('products')
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [editing, setEditing] = useState<ProductGroup | null>(null)
  const [sheet, setSheet] = useState<Tab | null>(null)

  const products = useResource(
    (signal) => productApi.list(organizationId, { q: query.trim() || undefined, limit: PAGE_SIZE, offset }, signal),
    [organizationId, query, offset],
    !!organizationId && tab === 'products',
  )
  const groups = useResource(
    (signal) => productApi.groups(organizationId, signal),
    [organizationId],
    !!organizationId && tab === 'groups',
  )
  // Active products for building groups.
  const allProducts = useResource(
    (signal) => productApi.list(organizationId, { status: 'active', limit: 200 }, signal),
    [organizationId, sheet],
    !!organizationId && (sheet === 'groups' || editing !== null),
  )

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeader title={t('products.title')} description={t('products.description')} />
        {canManage ? (
          <Button onClick={() => setSheet(tab)}>
            {tab === 'products' ? t('products.newProduct') : t('products.newGroup')}
          </Button>
        ) : null}
      </div>

      <div role="tablist" className="flex gap-2 border-b">
        {(['products', 'groups'] as const).map((id) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === id ? 'border-primary' : 'border-transparent text-muted-foreground'}`}
            onClick={() => setTab(id)}
          >
            {id === 'products' ? t('products.tabProducts') : t('products.tabGroups')}
          </button>
        ))}
      </div>

      {tab === 'products' ? (
        <>
          <div className="max-w-sm space-y-1.5">
            <label htmlFor="product-search" className="text-sm font-medium">
              {t('products.search')}
            </label>
            <Input
              id="product-search"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setOffset(0)
              }}
            />
          </div>
          {products.loading ? (
            <Skeleton className="h-24 w-full" role="status" aria-label={t('common.loading')} />
          ) : products.error ? (
            <ErrorScreen
              fullScreen={false}
              error={products.error}
              description={t('products.loadFailed')}
              onRetry={products.reload}
            />
          ) : !products.data || products.data.items.length === 0 ? (
            <EmptyState
              icon={FlaskConical}
              title={t('products.emptyTitle')}
              description={t('products.emptyDescription')}
            />
          ) : (
            <>
              <div className="overflow-x-auto rounded-xl border">
                <table className="w-full text-left text-sm">
                  <thead className="border-b bg-muted/40 text-muted-foreground">
                    <tr>
                      {(['name', 'brand', 'kind', 'unit', 'packSize', 'status'] as const).map((c) => (
                        <th key={c} scope="col" className="px-4 py-2 font-medium">
                          {t(`products.columns.${c}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {products.data.items.map((product: Product) => (
                      <tr key={product.id} className="border-b last:border-0">
                        <th scope="row" className="px-4 py-3 font-medium">
                          {product.name}
                          {product.shade_code ? ` (${product.shade_code})` : ''}
                        </th>
                        <td className="px-4 py-3">{product.brand ?? '—'}</td>
                        <td className="px-4 py-3">{t(`products.kinds.${product.kind}`)}</td>
                        <td className="px-4 py-3">{t(`units.${product.base_unit}`)}</td>
                        <td className="px-4 py-3">
                          {product.pack_size ? `${trimDecimal(product.pack_size)} ${product.base_unit}` : '—'}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={product.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager offset={offset} limit={PAGE_SIZE} total={products.data.total} onChange={setOffset} />
            </>
          )}
        </>
      ) : groups.loading ? (
        <Skeleton className="h-24 w-full" role="status" aria-label={t('common.loading')} />
      ) : groups.error ? (
        <ErrorScreen
          fullScreen={false}
          error={groups.error}
          description={t('products.loadFailed')}
          onRetry={groups.reload}
        />
      ) : !groups.data || groups.data.length === 0 ? (
        <EmptyState icon={FlaskConical} title={t('products.emptyTitle')} description={t('products.emptyGroups')} />
      ) : (
        <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card">
          {groups.data.map((group) => (
            <li key={group.id} className="flex items-center justify-between gap-3 px-4 py-3">
              <div>
                <p className="font-medium">{group.name}</p>
                <p className="text-sm text-muted-foreground">
                  {t('products.members', { count: group.product_ids.length })} · {t(`units.${group.base_unit}`)}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <StatusBadge status={group.status} />
                {canManage ? (
                  <Button variant="outline" size="sm" onClick={() => setEditing(group)}>
                    {t('products.form.editMembers')}
                  </Button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}

      {sheet === 'products' ? (
        <ProductSheet
          organizationId={organizationId}
          onClose={() => setSheet(null)}
          onSaved={() => {
            setSheet(null)
            products.reload()
          }}
        />
      ) : null}
      {editing ? (
        <GroupSheet
          organizationId={organizationId}
          products={allProducts.data?.items ?? []}
          group={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            groups.reload()
          }}
        />
      ) : null}
      {sheet === 'groups' ? (
        <GroupSheet
          organizationId={organizationId}
          products={allProducts.data?.items ?? []}
          onClose={() => setSheet(null)}
          onSaved={() => {
            setSheet(null)
            groups.reload()
          }}
        />
      ) : null}
    </section>
  )
}

function ProductSheet({
  organizationId,
  onClose,
  onSaved,
}: {
  organizationId: string
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [brand, setBrand] = useState('')
  const [kind, setKind] = useState<'consumable' | 'retail'>('consumable')
  const [unit, setUnit] = useState<Unit>('g')
  const [pack, setPack] = useState('')
  const [status, setStatus] = useState('draft')
  const [errors, setErrors] = useState<{ name?: FieldError; pack?: FieldError }>({})
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const nameError: FieldError = name.trim() ? null : { key: 'products.form.nameRequired' }
    const packError: FieldError =
      pack.trim() && (!POSITIVE.test(pack.trim()) || Number(pack) <= 0) ? { key: 'products.form.packInvalid' } : null
    setErrors({ name: nameError, pack: packError })
    if (nameError || packError) return
    setSaving(true)
    setFailure(null)
    try {
      await productApi.create(organizationId, {
        name: name.trim(),
        brand: brand.trim() || null,
        kind,
        base_unit: unit,
        pack_size: pack.trim() || null,
        status,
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
          <SheetTitle>{t('products.form.productTitle')}</SheetTitle>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-6" onSubmit={(e) => void submit(e)} noValidate>
          <FormField
            label={t('products.form.name')}
            value={name}
            error={errors.name}
            onChange={(e) => setName(e.target.value)}
          />
          <FormField label={t('products.form.brand')} value={brand} onChange={(e) => setBrand(e.target.value)} />
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label={t('products.form.kind')}
              value={kind}
              onChange={(e) => setKind(e.target.value as 'consumable' | 'retail')}
            >
              <option value="consumable">{t('products.kinds.consumable')}</option>
              <option value="retail">{t('products.kinds.retail')}</option>
            </SelectField>
            <SelectField label={t('products.form.unit')} value={unit} onChange={(e) => setUnit(e.target.value as Unit)}>
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {t(`units.${u}`)}
                </option>
              ))}
            </SelectField>
            <FormField
              label={t('products.form.packSize')}
              inputMode="decimal"
              value={pack}
              error={errors.pack}
              onChange={(e) => setPack(e.target.value)}
            />
            <SelectField label={t('products.form.status')} value={status} onChange={(e) => setStatus(e.target.value)}>
              {(['draft', 'active', 'inactive'] as const).map((s) => (
                <option key={s} value={s}>
                  {t(`status.${s}`)}
                </option>
              ))}
            </SelectField>
          </div>
          <FormError error={failure} />
          <div className="flex gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? t('actions.saving') : t('products.form.create')}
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

function GroupSheet({
  organizationId,
  products,
  group,
  onClose,
  onSaved,
}: {
  organizationId: string
  products: Product[]
  /** When given, only the group's products are edited (name, unit and status stay as they are). */
  group?: ProductGroup
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [name, setName] = useState(group?.name ?? '')
  const [unit, setUnit] = useState<Unit>((group?.base_unit as Unit | undefined) ?? 'g')
  const [status, setStatus] = useState<string>(group?.status ?? 'draft')
  const [members, setMembers] = useState<string[]>(group?.product_ids ?? [])
  const [nameError, setNameError] = useState<FieldError>(null)
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const candidates = products.filter((p) => p.base_unit === unit)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const problem: FieldError = name.trim() ? null : { key: 'products.form.nameRequired' }
    setNameError(problem)
    if (problem) return
    setSaving(true)
    setFailure(null)
    try {
      if (group) await productApi.setGroupMembers(organizationId, group.id, members)
      else
        await productApi.createGroup(organizationId, {
          name: name.trim(),
          base_unit: unit,
          status,
          product_ids: members,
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
          <SheetTitle>
            {group ? `${t('products.form.editMembersTitle')}: ${group.name}` : t('products.form.groupTitle')}
          </SheetTitle>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-6" onSubmit={(e) => void submit(e)} noValidate>
          {group ? null : (
            <FormField
              label={t('products.form.name')}
              value={name}
              error={nameError}
              onChange={(e) => setName(e.target.value)}
            />
          )}
          <div className={group ? 'hidden' : 'grid gap-4 sm:grid-cols-2'}>
            <SelectField
              label={t('products.form.unit')}
              value={unit}
              onChange={(e) => {
                setUnit(e.target.value as Unit)
                setMembers([])
              }}
            >
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {t(`units.${u}`)}
                </option>
              ))}
            </SelectField>
            <SelectField label={t('products.form.status')} value={status} onChange={(e) => setStatus(e.target.value)}>
              {(['draft', 'active', 'inactive'] as const).map((s) => (
                <option key={s} value={s}>
                  {t(`status.${s}`)}
                </option>
              ))}
            </SelectField>
          </div>
          <fieldset className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
            <legend className="px-1 text-sm font-medium">{t('products.form.members')}</legend>
            <p className="text-xs text-muted-foreground">{t('products.form.membersHelp')}</p>
            {candidates.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('products.form.noneInUnit')}</p>
            ) : null}
            {candidates.map((p) => (
              <CheckField
                key={p.id}
                label={`${p.brand ? `${p.brand} ` : ''}${p.name}`}
                checked={members.includes(p.id)}
                onChange={(e) =>
                  setMembers(e.target.checked ? [...members, p.id] : members.filter((id) => id !== p.id))
                }
              />
            ))}
          </fieldset>
          <FormError error={failure} />
          <div className="flex gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? t('actions.saving') : group ? t('products.form.saveMembers') : t('products.form.create')}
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

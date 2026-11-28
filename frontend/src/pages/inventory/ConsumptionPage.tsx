import { useRef, useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { NeedBranch, PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { UNIT_CHOICES, isPositiveQuantity, qty } from '@/lib/units'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'
import type { Component, ConsumptionEntryInput, EntryUnit, PendingItem } from '@/types/inventory'

interface Draft {
  product: string
  quantity: string
  unit: EntryUnit | ''
  skip: boolean
  note: string
}

function ConfirmPanel({ org, item, onDone }: { org: string; item: PendingItem; onDone: () => void }) {
  const { t } = useInv()
  const target = item.appointment_service_id
    ? { appointment_service_id: item.appointment_service_id }
    : { invoice_line_id: item.invoice_line_id ?? '' }
  const preview = useResource(
    (signal) => inventoryApi.preview(org, target, signal),
    [org, JSON.stringify(target)],
    true,
  )
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const action = useAction()

  const draftOf = (c: Component): Draft =>
    drafts[c.mapping_id] ?? {
      product: c.options.length === 1 ? (c.options[0]?.product_id ?? '') : '',
      quantity: '',
      unit: (c.unit as EntryUnit | null) ?? '',
      skip: false,
      note: '',
    }
  const patch = (c: Component, change: Partial<Draft>) =>
    setDrafts({ ...drafts, [c.mapping_id]: { ...draftOf(c), ...change } })

  const entries = (components: Component[]): ConsumptionEntryInput[] | null => {
    const out: ConsumptionEntryInput[] = []
    for (const c of components) {
      const d = draftOf(c)
      if (d.skip) {
        if (d.note.trim().length < 1) return null
        out.push({ mapping_id: c.mapping_id, skip: true, note: d.note.trim() })
        continue
      }
      const needsProduct = c.options.length > 1
      if (needsProduct && !d.product) return null
      const entered = d.quantity.trim() !== ''
      if (c.needs_entry && !entered) return null
      if (entered && (!isPositiveQuantity(d.quantity) || !d.unit)) return null
      out.push({
        mapping_id: c.mapping_id,
        ...(needsProduct ? { product_id: d.product } : {}),
        ...(entered ? { quantity: d.quantity.trim(), unit: d.unit as EntryUnit } : {}),
        ...(d.note.trim() ? { note: d.note.trim() } : {}),
      })
    }
    return out
  }

  const submit = (event: FormEvent, components: Component[]) => {
    event.preventDefault()
    const built = entries(components)
    if (!built) return
    const body = { ...target, entries: built }
    const json = JSON.stringify(body)
    if (keyRef.current?.body !== json) keyRef.current = { body: json, key: newIdempotencyKey() }
    void action.run(async () => {
      await inventoryApi.confirm(org, body, keyRef.current?.key ?? '')
      keyRef.current = null
      onDone()
    })
  }

  return (
    <DataBoundary resource={preview} isEmpty={() => false} emptyTitle="" loadFailed={t('inventory.common.loadFailed')}>
      {(p) =>
        p.components.length === 0 ? (
          <p role="status" className="rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
            {p.message ?? t('inventory.consume.noMapping')}
          </p>
        ) : (
          <form
            onSubmit={(event) => submit(event, p.components)}
            className="space-y-4 rounded-2xl border bg-card p-5 shadow-card"
          >
            <h3 className="font-medium">
              {p.service_name}
              {p.variant_label ? ` — ${p.variant_label}` : ''}
            </h3>
            {p.message ? <p className="text-sm text-muted-foreground">{p.message}</p> : null}
            {p.components.map((c) => {
              const d = draftOf(c)
              const baseUnit = c.options[0]?.base_unit
              return (
                <div key={c.mapping_id} className="space-y-2 rounded-xl bg-muted/50 p-3 ring-1 ring-border">
                  <p className="font-medium">{c.component_name}</p>
                  <p className="text-xs text-muted-foreground">
                    {c.quantity_mode === 'fixed' && c.quantity
                      ? t('inventory.consume.fixed', { q: qty(c.quantity), u: c.unit ?? '' })
                      : c.quantity_mode === 'range'
                        ? t('inventory.consume.range', {
                            min: qty(c.quantity_min),
                            max: qty(c.quantity_max),
                            u: c.unit ?? '',
                          })
                        : t('inventory.consume.enter')}
                    {c.source_text ? ` (${c.source_text})` : ''}
                  </p>
                  {c.options.length > 1 ? (
                    <SelectField
                      label={t('inventory.consume.whichProduct')}
                      value={d.product}
                      onChange={(event) => patch(c, { product: event.target.value })}
                    >
                      <option value="">{t('inventory.lines.chooseProduct')}</option>
                      {c.options.map((o) => (
                        <option key={o.product_id} value={o.product_id}>
                          {o.name} ({qty(o.stock)} {o.base_unit})
                        </option>
                      ))}
                    </SelectField>
                  ) : null}
                  {!d.skip ? (
                    <div className="grid gap-2 sm:grid-cols-2">
                      <FormField
                        label={c.needs_entry ? t('inventory.consume.actual') : t('inventory.consume.actualOptional')}
                        inputMode="decimal"
                        value={d.quantity}
                        onChange={(event) => patch(c, { quantity: event.target.value })}
                      />
                      <SelectField
                        label={t('inventory.lines.unit')}
                        value={d.unit}
                        onChange={(event) => patch(c, { unit: event.target.value as EntryUnit })}
                      >
                        {!d.unit ? <option value="">—</option> : null}
                        {(baseUnit
                          ? UNIT_CHOICES[baseUnit]
                          : (['g', 'kg', 'ml', 'l', 'piece', 'kit'] as EntryUnit[])
                        ).map((u) => (
                          <option key={u} value={u}>
                            {u}
                          </option>
                        ))}
                      </SelectField>
                    </div>
                  ) : null}
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={d.skip}
                      onChange={(event) => patch(c, { skip: event.target.checked })}
                    />
                    {t('inventory.consume.skip')}
                  </label>
                  {d.skip ? (
                    <FormField
                      label={t('inventory.consume.skipWhy')}
                      value={d.note}
                      onChange={(event) => patch(c, { note: event.target.value })}
                    />
                  ) : null}
                </div>
              )
            })}
            <FormError error={action.failure} />
            <Button type="submit" disabled={action.busy || entries(p.components) === null}>
              {t('inventory.consume.confirm')}
            </Button>
            <p className="text-xs text-muted-foreground">{t('inventory.consume.help')}</p>
          </form>
        )
      }
    </DataBoundary>
  )
}

function ConsumptionBody({ branchId }: { branchId: string }) {
  const { t, lang } = useInv()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const pending = useResource((signal) => inventoryApi.pending(org, branchId, signal), [org, branchId], !!org)
  const history = useResource(
    (signal) => inventoryApi.consumptions(org, { branch_id: branchId, limit: 20 }, signal),
    [org, branchId],
    !!org,
  )
  const [open, setOpen] = useState<string | null>(null)
  const reverse = useAction()
  const done = () => {
    setOpen(null)
    pending.reload()
    history.reload()
  }
  return (
    <div className="space-y-8">
      <section className="space-y-2">
        <h2 className="text-lg font-semibold">{t('inventory.consume.queue')}</h2>
        <DataBoundary
          resource={pending}
          isEmpty={(d) => d.items.length === 0}
          emptyTitle={t('inventory.consume.emptyQueue')}
          loadFailed={t('inventory.common.loadFailed')}
        >
          {(d) => (
            <>
              <p className="text-xs text-muted-foreground">{t('inventory.consume.trigger', { trigger: d.trigger })}</p>
              <ul className="space-y-3">
                {d.items.map((item) => {
                  const id = item.appointment_service_id ?? item.invoice_line_id ?? ''
                  return (
                    <li key={id} className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
                        <span>
                          <span className="font-medium">{item.service_name}</span>
                          {item.variant_label ? ` — ${item.variant_label}` : ''}
                          <span className="block text-xs text-muted-foreground">
                            {item.service_date} · {item.staff_name ?? '—'} · {item.reference}
                          </span>
                        </span>
                        <span className="flex items-center gap-2">
                          {!item.has_approved_mapping ? (
                            <Badge variant="outline">{t('inventory.consume.noMappingBadge')}</Badge>
                          ) : null}
                          <Button size="sm" variant="outline" onClick={() => setOpen(open === id ? null : id)}>
                            {open === id ? t('inventory.common.close') : t('inventory.consume.record')}
                          </Button>
                        </span>
                      </div>
                      {open === id ? <ConfirmPanel org={org} item={item} onDone={done} /> : null}
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </DataBoundary>
      </section>
      <section className="space-y-2">
        <h2 className="text-lg font-semibold">{t('inventory.consume.history')}</h2>
        <FormError error={reverse.failure} />
        <DataBoundary
          resource={history}
          isEmpty={(d) => d.items.length === 0}
          emptyTitle={t('inventory.consume.emptyHistory')}
          loadFailed={t('inventory.common.loadFailed')}
        >
          {(d) => (
            <SimpleTable
              columns={[
                t('inventory.cols.when'),
                t('inventory.cols.service'),
                t('inventory.cols.used'),
                t('inventory.cols.by'),
                '',
              ]}
            >
              {d.items.map((c) => (
                <tr key={c.id} className="border-b last:border-0">
                  <Td>{formatDateTime(c.confirmed_at, lang)}</Td>
                  <Td>
                    {c.service_name}
                    {c.status === 'reversed' ? <Badge variant="outline">{t('inventory.detail.reversed')}</Badge> : null}
                  </Td>
                  <Td>
                    {c.lines.map((ln) => `${ln.product_name}: ${qty(ln.quantity)} ${ln.unit}`).join('; ')}
                    {c.warnings.map((w) => (
                      <span key={w} className="block text-xs text-destructive">
                        {w}
                      </span>
                    ))}
                  </Td>
                  <Td>{c.confirmed_by_name ?? '—'}</Td>
                  <Td>
                    {c.status === 'confirmed' ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          const why = window.prompt(t('inventory.entry.reversePrompt'))
                          if (why && why.trim().length >= 3) {
                            void reverse.run(async () => {
                              await inventoryApi.reverseConsumption(org, c.id, why.trim())
                              done()
                            })
                          }
                        }}
                      >
                        {t('inventory.entry.reverse')}
                      </Button>
                    ) : null}
                  </Td>
                </tr>
              ))}
            </SimpleTable>
          )}
        </DataBoundary>
      </section>
    </div>
  )
}

/** Service usage: a person confirms what was actually used. Nothing is deducted without this step. */
export function ConsumptionPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.consumption')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.consume.title')} description={t('inventory.consume.description')} />
      <NeedBranch>{(branchId) => <ConsumptionBody key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

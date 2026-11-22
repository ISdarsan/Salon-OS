import { useRef, useState, type FormEvent } from 'react'
import { FormShell } from '@/components/inventory/FormShell'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { LinesEditor } from '@/components/inventory/LinesEditor'
import { buildLines, newRow, type Row } from '@/lib/inventoryRows'
import { NeedBranch, PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useBranchProducts } from '@/components/inventory/useProducts'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { qty } from '@/lib/units'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'
import type { DirectType } from '@/types/inventory'

type Choice = DirectType | 'increase' | 'decrease'

function EntryForm({ branchId, choices }: { branchId: string; choices: Choice[] }) {
  const { t, lang } = useInv()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const products = useBranchProducts(branchId)
  const recent = useResource(
    (signal) => inventoryApi.movements(org, { branch_id: branchId, limit: 15 }, signal),
    [org, branchId],
    !!org,
  )
  const [choice, setChoice] = useState<Choice>(choices[0] ?? 'outward')
  const [reason, setReason] = useState('')
  const [rows, setRows] = useState<Row[]>([newRow()])
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const action = useAction()
  const reverse = useAction()
  const lines = buildLines(rows, true, false)
  const isOpening = choice === 'opening'
  const reasonOk = isOpening || reason.trim().length >= 3

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!lines || !reasonOk) return
    const direction = choice === 'increase' || choice === 'decrease' ? choice : undefined
    const body = {
      movement_type: (direction ? 'adjustment' : choice) as DirectType,
      ...(direction ? { direction } : {}),
      ...(reason.trim() ? { reason: reason.trim() } : {}),
      lines: lines.map((line) => ({
        product_id: line.product_id,
        quantity: line.quantity,
        unit: line.unit,
        ...(line.batch ? { batch: line.batch } : {}),
      })),
    }
    const json = JSON.stringify(body)
    if (keyRef.current?.body !== json) keyRef.current = { body: json, key: newIdempotencyKey() }
    void action.run(async () => {
      await inventoryApi.entry(org, branchId, body, keyRef.current?.key ?? '')
      setRows([newRow()])
      setReason('')
      keyRef.current = null
      products.reload()
      recent.reload()
    })
  }

  return (
    <div className="space-y-6">
      <FormShell
        onSubmit={submit}
        details={
          <div className="grid gap-3 md:grid-cols-2">
            <SelectField
              label={t('inventory.entry.type')}
              value={choice}
              onChange={(event) => setChoice(event.target.value as Choice)}
            >
              {choices.map((c) => (
                <option key={c} value={c}>
                  {t(`inventory.entryType.${c}`)}
                </option>
              ))}
            </SelectField>
            <FormField
              label={t(isOpening ? 'inventory.entry.note' : 'inventory.entry.reason')}
              value={reason}
              maxLength={1000}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
        }
        lines={
          <LinesEditor
            rows={rows}
            onChange={setRows}
            products={products.data?.items ?? []}
            batch={choice === 'opening' || choice === 'increase'}
          />
        }
        aside={
          <>
            <p className="text-xs text-muted-foreground">{t('inventory.entry.negativeNote')}</p>
            <FormError error={action.failure} />
            {action.done ? <p role="status">{t('inventory.entry.done')}</p> : null}
            <Button type="submit" disabled={action.busy || !lines || !reasonOk}>
              {t('inventory.entry.record')}
            </Button>
          </>
        }
      />
      <section className="space-y-2">
        <h2 className="text-lg font-semibold">{t('inventory.entry.recent')}</h2>
        <FormError error={reverse.failure} />
        {(recent.data?.items ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('inventory.overview.noMovements')}</p>
        ) : (
          <SimpleTable
            columns={[
              t('inventory.cols.when'),
              t('inventory.cols.product'),
              t('inventory.cols.type'),
              t('inventory.cols.quantity'),
              t('inventory.cols.reason'),
              '',
            ]}
          >
            {(recent.data?.items ?? []).map((m) => (
              <tr key={m.id} className="border-b last:border-0">
                <Td>{formatDateTime(m.occurred_at, lang)}</Td>
                <Td>{m.product_name}</Td>
                <Td>
                  <Badge variant="outline">{m.movement_type}</Badge>
                </Td>
                <Td right>
                  {qty(m.quantity)} {m.unit}
                </Td>
                <Td>{m.reason ?? '—'}</Td>
                <Td>
                  {m.reversed || m.movement_type === 'reversal' || m.reference_type ? null : (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        const why = window.prompt(t('inventory.entry.reversePrompt'))
                        if (why && why.trim().length >= 3) {
                          void reverse.run(async () => {
                            await inventoryApi.reverse(org, m.id, why.trim(), newIdempotencyKey())
                            recent.reload()
                            products.reload()
                          })
                        }
                      }}
                    >
                      {t('inventory.entry.reverse')}
                    </Button>
                  )}
                </Td>
              </tr>
            ))}
          </SimpleTable>
        )}
      </section>
    </div>
  )
}

function EntryPage({ choices, kind }: { choices: Choice[]; kind: 'outward' | 'adjust' }) {
  const { t } = useInv()
  useDocumentTitle(kind === 'outward' ? 'inventory.nav.outward' : 'inventory.nav.adjustments')
  return (
    <section className="space-y-5">
      <PageHeader
        title={t(kind === 'outward' ? 'inventory.outward.title' : 'inventory.adjust.title')}
        description={t(kind === 'outward' ? 'inventory.outward.description' : 'inventory.adjust.description')}
      />
      <NeedBranch>{(branchId) => <EntryForm key={branchId} branchId={branchId} choices={choices} />}</NeedBranch>
    </section>
  )
}

export const OutwardPage = () => (
  <EntryPage kind="outward" choices={['outward', 'wastage', 'damage', 'expiry_writeoff']} />
)
export const AdjustmentsPage = () => <EntryPage kind="adjust" choices={['opening', 'increase', 'decrease']} />

import { ArrowLeftRight } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormShell } from '@/components/inventory/FormShell'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { LinesEditor } from '@/components/inventory/LinesEditor'
import { buildLines, newRow, type Row } from '@/lib/inventoryRows'
import { NeedBranch, PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useBranchProducts } from '@/components/inventory/useProducts'
import { useInv } from '@/components/inventory/useInv'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateTime } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { qty } from '@/lib/units'
import { inventoryApi, newIdempotencyKey } from '@/services/inventoryService'
import type { Transfer } from '@/types/inventory'

function NewTransfer({ branchId, onCreated }: { branchId: string; onCreated: () => void }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const products = useBranchProducts(branchId)
  const destinations = useResource((signal) => inventoryApi.branches(org, signal), [org], !!org)
  const [to, setTo] = useState('')
  const [notes, setNotes] = useState('')
  const [rows, setRows] = useState<Row[]>([newRow()])
  const keyRef = useRef<{ body: string; key: string } | null>(null)
  const action = useAction()
  const lines = buildLines(rows, false, false)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!lines || !to) return
    const body = { to_branch_id: to, ...(notes.trim() ? { notes: notes.trim() } : {}), lines }
    const json = JSON.stringify(body)
    if (keyRef.current?.body !== json) keyRef.current = { body: json, key: newIdempotencyKey() }
    void action.run(async () => {
      await inventoryApi.createTransfer(org, branchId, body, keyRef.current?.key ?? '')
      setRows([newRow()])
      setNotes('')
      keyRef.current = null
      onCreated()
    })
  }
  return (
    <FormShell
      onSubmit={submit}
      title={t('inventory.transfers.new')}
      details={
        <div className="grid gap-3 md:grid-cols-2">
          <SelectField label={t('inventory.transfers.to')} value={to} onChange={(event) => setTo(event.target.value)}>
            <option value="">{t('inventory.transfers.chooseBranch')}</option>
            {(destinations.data ?? [])
              .filter((b) => b.id !== branchId)
              .map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
          </SelectField>
          <FormField
            label={t('inventory.entry.note')}
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
          />
        </div>
      }
      lines={<LinesEditor rows={rows} onChange={setRows} products={products.data?.items ?? []} />}
      aside={
        <>
          <p className="text-xs text-muted-foreground">{t('inventory.transfers.help')}</p>
          <FormError error={action.failure} />
          <Button type="submit" disabled={action.busy || !lines || !to}>
            {t('inventory.transfers.request')}
          </Button>
        </>
      }
    />
  )
}

function ReceiveForm({ transfer, org, onDone }: { transfer: Transfer; org: string; onDone: () => void }) {
  const { t } = useInv()
  const [received, setReceived] = useState<Record<string, string>>(
    Object.fromEntries(transfer.lines.map((l) => [l.id, qty(l.dispatched_quantity)])),
  )
  const action = useAction()
  const valid = transfer.lines.every(
    (l) => /^\d+(\.\d{1,3})?$/.test(received[l.id] ?? '') && Number(received[l.id]) <= Number(l.dispatched_quantity),
  )
  return (
    <div className="mt-2 space-y-2 rounded-lg bg-muted/40 p-3">
      <p className="text-sm font-medium">{t('inventory.transfers.confirmReceived')}</p>
      {transfer.lines.map((l) => (
        <FormField
          key={l.id}
          label={`${l.product_name} (${t('inventory.transfers.sent')} ${qty(l.dispatched_quantity)} ${l.base_unit})`}
          inputMode="decimal"
          value={received[l.id] ?? ''}
          onChange={(event) => setReceived({ ...received, [l.id]: event.target.value })}
        />
      ))}
      <FormError error={action.failure} />
      <Button
        size="sm"
        disabled={action.busy || !valid}
        onClick={() =>
          void action.run(async () => {
            await inventoryApi.receiveTransfer(
              org,
              transfer.id,
              transfer.lines.map((l) => ({ line_id: l.id, received_quantity: received[l.id] ?? '0' })),
            )
            onDone()
          })
        }
      >
        {t('inventory.transfers.receive')}
      </Button>
    </div>
  )
}

function TransferList({ branchId }: { branchId: string }) {
  const { t, lang } = useInv()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const list = useResource(
    (signal) => inventoryApi.transfers(org, { branch_id: branchId, limit: 50 }, signal),
    [org, branchId],
    !!org,
  )
  const [receiving, setReceiving] = useState<string | null>(null)
  const act = useAction()
  const canMove = permissions.can(Perm.INVENTORY_TRANSFER, branchId)
  return (
    <div className="space-y-6">
      {canMove ? <NewTransfer branchId={branchId} onCreated={list.reload} /> : null}
      <FormError error={act.failure} />
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={ArrowLeftRight}
        emptyTitle={t('inventory.transfers.emptyTitle')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(page) => (
          <ul className="space-y-3">
            {page.items.map((tr) => {
              const outgoing = tr.from_branch_id === branchId
              return (
                <li key={tr.id} className="rounded-2xl border bg-card p-4 shadow-card text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">
                      {tr.from_branch_name ?? '?'} → {tr.to_branch_name ?? '?'}
                    </span>
                    <span className="flex items-center gap-2">
                      {tr.has_discrepancy ? (
                        <Badge variant="destructive">{t('inventory.transfers.discrepancy')}</Badge>
                      ) : null}
                      <Badge variant="outline">{t(`inventory.transferStatus.${tr.status}`)}</Badge>
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">{formatDateTime(tr.requested_at, lang)}</p>
                  <ul className="mt-1 list-disc pl-5">
                    {tr.lines.map((l) => (
                      <li key={l.id}>
                        {l.product_name}: {qty(l.quantity)} {l.base_unit}
                        {l.received_quantity !== null
                          ? ` — ${t('inventory.transfers.received')} ${qty(l.received_quantity)}`
                          : ''}
                        {l.shortfall && Number(l.shortfall) > 0
                          ? ` (${t('inventory.transfers.short')} ${qty(l.shortfall)})`
                          : ''}
                      </li>
                    ))}
                  </ul>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {tr.status === 'requested' && outgoing && canMove ? (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            void act.run(async () => {
                              await inventoryApi.dispatchTransfer(org, tr.id)
                              list.reload()
                            })
                          }
                        >
                          {t('inventory.transfers.dispatch')}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            const why = window.prompt(t('inventory.purchasing.cancelPrompt'))
                            if (why && why.trim().length >= 3)
                              void act.run(async () => {
                                await inventoryApi.cancelTransfer(org, tr.id, why.trim())
                                list.reload()
                              })
                          }}
                        >
                          {t('inventory.purchasing.cancel')}
                        </Button>
                      </>
                    ) : null}
                    {tr.status === 'dispatched' && !outgoing && canMove ? (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setReceiving(receiving === tr.id ? null : tr.id)}
                      >
                        {t('inventory.transfers.receive')}
                      </Button>
                    ) : null}
                  </div>
                  {receiving === tr.id ? (
                    <ReceiveForm
                      transfer={tr}
                      org={org}
                      onDone={() => {
                        setReceiving(null)
                        list.reload()
                      }}
                    />
                  ) : null}
                </li>
              )
            })}
          </ul>
        )}
      </DataBoundary>
    </div>
  )
}

/** Branch-to-branch transfers: stock leaves the source on dispatch and arrives only when the destination confirms. */
export function TransfersPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.transfers')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.transfers.title')} description={t('inventory.transfers.description')} />
      <NeedBranch>{(branchId) => <TransferList key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

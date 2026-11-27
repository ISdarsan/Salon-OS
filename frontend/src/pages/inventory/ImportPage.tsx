import { ShieldCheck } from 'lucide-react'
import { useState, type ChangeEvent } from 'react'
import { FormError } from '@/components/FormError'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { NeedBranch, PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { useInv } from '@/components/inventory/useInv'
import { Button } from '@/components/ui/button'
import { DataBoundary } from '@/components/DataBoundary'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'
import type { ImportInspect, ImportMapping, ImportPreview } from '@/types/inventory'

function ImportFlow({ branchId }: { branchId: string }) {
  const { t } = useInv()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const org = current?.id ?? ''
  const [file, setFile] = useState<File | null>(null)
  const [info, setInfo] = useState<ImportInspect | null>(null)
  const [sheet, setSheet] = useState('')
  const [headerRow, setHeaderRow] = useState('1')
  const [nameColumn, setNameColumn] = useState('A')
  const [quantityColumn, setQuantityColumn] = useState('B')
  const [unitColumn, setUnitColumn] = useState('')
  const [assume, setAssume] = useState(false)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [asOf, setAsOf] = useState('')
  const [note, setNote] = useState('')
  const [result, setResult] = useState<string | null>(null)
  const inspect = useAction()
  const run = useAction()
  const approve = useAction()
  const canApprove = permissions.can(Perm.INVENTORY_IMPORT_APPROVE, branchId)
  const reject = useAction()
  const recent = useResource((signal) => inventoryApi.imports(org, branchId, signal), [org, branchId, result], !!org)

  const choose = (event: ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files?.[0] ?? null
    setFile(picked)
    setInfo(null)
    setPreview(null)
    setResult(null)
    if (picked) {
      void inspect.run(async () => {
        const found = await inventoryApi.inspectFile(org, branchId, picked)
        setInfo(found)
        setSheet(found.sheets[0]?.name ?? '')
      })
    }
  }
  const mapping = (): ImportMapping => ({
    ...(sheet ? { sheet } : {}),
    header_row: Number(headerRow) || 1,
    name_column: nameColumn.trim(),
    quantity_column: quantityColumn.trim(),
    ...(unitColumn.trim() ? { unit_column: unitColumn.trim() } : {}),
    assume_product_base_unit: assume,
  })
  const selected = info?.sheets.find((s) => s.name === sheet)
  return (
    <div className="max-w-5xl space-y-5">
      <p className="flex items-start gap-3 rounded-2xl border border-[var(--copper)]/30 bg-[var(--copper)]/8 p-4 text-sm">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-[var(--copper)]" aria-hidden="true" />
        {t('inventory.import.safety')}
      </p>
      <label className="block space-y-2 rounded-2xl border-2 border-dashed bg-card p-6 text-sm font-medium shadow-card transition-colors duration-200 hover:border-primary/50">
        {t('inventory.import.file')}
        <input type="file" accept=".xlsx,.csv" onChange={choose} className="block w-full text-sm" />
      </label>
      <FormError error={inspect.failure} />
      {info && selected ? (
        <section className="pop-in space-y-3 rounded-2xl border bg-card p-5 shadow-card">
          <p className="text-sm text-muted-foreground">{info.units_note}</p>
          <div className="grid gap-3 md:grid-cols-5">
            <SelectField
              label={t('inventory.import.sheet')}
              value={sheet}
              onChange={(event) => setSheet(event.target.value)}
            >
              {info.sheets.map((s) => (
                <option key={s.name} value={s.name}>
                  {s.name}
                </option>
              ))}
            </SelectField>
            <FormField
              label={t('inventory.import.headerRow')}
              inputMode="numeric"
              value={headerRow}
              onChange={(event) => setHeaderRow(event.target.value)}
            />
            <FormField
              label={t('inventory.import.nameColumn')}
              value={nameColumn}
              onChange={(event) => setNameColumn(event.target.value)}
            />
            <FormField
              label={t('inventory.import.quantityColumn')}
              value={quantityColumn}
              onChange={(event) => setQuantityColumn(event.target.value)}
            />
            <FormField
              label={t('inventory.import.unitColumn')}
              value={unitColumn}
              onChange={(event) => setUnitColumn(event.target.value)}
            />
          </div>
          {!unitColumn.trim() ? (
            <CheckField
              label={t('inventory.import.assumeUnit')}
              checked={assume}
              onChange={(event) => setAssume(event.target.checked)}
            />
          ) : null}
          <div className="overflow-x-auto rounded-lg border text-xs">
            <table className="w-full">
              <tbody>
                {selected.sample.map((row) => (
                  <tr key={row.row} className="border-b last:border-0">
                    <th className="px-2 py-1 text-left text-muted-foreground">{row.row}</th>
                    {row.cells.slice(0, 8).map((cell, index) => (
                      <td key={index} className="px-2 py-1">
                        {cell ?? ''}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <FormError error={run.failure} />
          <Button
            disabled={run.busy || !file}
            onClick={() =>
              void run.run(async () => {
                if (!file) return
                setPreview(await inventoryApi.previewFile(org, branchId, file, mapping()))
                setResult(null)
              })
            }
          >
            {t('inventory.import.preview')}
          </Button>
        </section>
      ) : null}
      {preview ? (
        <section className="pop-in space-y-4 rounded-2xl border bg-card p-5 shadow-card">
          <h2 className="text-lg font-semibold">{t('inventory.import.report')}</h2>
          <p>
            {t('inventory.import.counts', {
              clean: preview.batch.summary.clean,
              excluded: preview.batch.summary.excluded,
            })}
          </p>
          {preview.batch.summary.same_file_already_approved ? (
            <p role="alert" className="text-destructive">
              {t('inventory.import.alreadyApproved')}
            </p>
          ) : null}
          <h3 className="font-medium">{t('inventory.import.cleanRows')}</h3>
          <SimpleTable columns={[t('inventory.import.row'), t('inventory.cols.product'), t('inventory.cols.quantity')]}>
            {preview.clean_rows.map((r) => (
              <tr key={r.row} className="border-b last:border-0">
                <Td>{r.row}</Td>
                <Td>{r.product_name}</Td>
                <Td right>
                  {qty(r.base_quantity)} {r.base_unit}
                </Td>
              </tr>
            ))}
          </SimpleTable>
          <h3 className="font-medium">{t('inventory.import.excludedRows')}</h3>
          <SimpleTable columns={[t('inventory.import.row'), t('inventory.import.source'), t('inventory.import.why')]}>
            {preview.excluded_rows.map((r) => (
              <tr key={r.row} className="border-b last:border-0">
                <Td>{r.row}</Td>
                <Td>
                  {r.name} {r.quantity_raw ? `(${r.quantity_raw})` : ''}
                </Td>
                <Td>
                  {r.reasons.join(', ')}
                  {r.notes.length ? ` — ${r.notes.join('; ')}` : ''}
                </Td>
              </tr>
            ))}
          </SimpleTable>
          {canApprove && preview.batch.status === 'previewed' && preview.clean_rows.length > 0 ? (
            <div className="space-y-3 rounded-xl bg-muted/50 p-4 ring-1 ring-border">
              <p className="text-sm">{t('inventory.import.approveHelp')}</p>
              <div className="grid gap-3 md:grid-cols-2">
                <FormField
                  label={t('inventory.import.asOf')}
                  type="date"
                  value={asOf}
                  onChange={(event) => setAsOf(event.target.value)}
                />
                <FormField
                  label={t('inventory.import.approveNote')}
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                />
              </div>
              <FormError error={approve.failure} />
              <Button
                disabled={approve.busy || !asOf || note.trim().length < 3}
                onClick={() =>
                  void approve.run(async () => {
                    const done = await inventoryApi.approveImport(org, preview.batch.id, {
                      as_of_date: asOf,
                      note: note.trim(),
                    })
                    setResult(t('inventory.import.approved', { date: done.as_of_date ?? '' }))
                    setPreview(null)
                  })
                }
              >
                {t('inventory.import.approve')}
              </Button>
              <FormError error={reject.failure} />
              <Button
                variant="outline"
                disabled={reject.busy || approve.busy}
                onClick={() =>
                  void reject.run(async () => {
                    await inventoryApi.rejectImport(org, preview.batch.id)
                    setResult(t('inventory.import.rejected'))
                    setPreview(null)
                  })
                }
              >
                {t('inventory.import.reject')}
              </Button>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">{t('inventory.import.needsApprover')}</p>
          )}
        </section>
      ) : null}
      {result ? <p role="status">{result}</p> : null}
      <section className="space-y-2" aria-labelledby="import-recent">
        <h2 id="import-recent" className="text-base font-medium">
          {t('inventory.import.recent')}
        </h2>
        <DataBoundary
          resource={recent}
          isEmpty={(page) => page.items.length === 0}
          emptyTitle={t('inventory.import.recentEmpty')}
          loadFailed={t('inventory.import.recentEmpty')}
        >
          {(page) => (
            <SimpleTable
              columns={[t('inventory.import.colFile'), t('inventory.import.colStatus'), t('inventory.import.colRows')]}
            >
              {page.items.map((batch) => (
                <tr key={batch.id} className="border-t">
                  <Td>{batch.source_filename}</Td>
                  <Td>{t(`inventory.import.status.${batch.status}`)}</Td>
                  <Td>
                    {batch.summary.clean} / {batch.summary.excluded}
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

/** Stock-sheet import: upload, map columns, review the validation report, and let an authorized person approve. */
export function ImportPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.import')
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.import.title')} description={t('inventory.import.description')} />
      <NeedBranch>{(branchId) => <ImportFlow key={branchId} branchId={branchId} />}</NeedBranch>
    </section>
  )
}

import { BarChart3 } from 'lucide-react'
import { useState } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormField } from '@/components/forms/FormField'
import { PageHeader, SimpleTable, Td } from '@/components/inventory/ui'
import { useInv } from '@/components/inventory/useInv'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { qty } from '@/lib/units'
import { inventoryApi } from '@/services/inventoryService'

const iso = (d: Date) => d.toISOString().slice(0, 10)

/** Movements by product and type for a period; the branch comparison is on the overview. */
export function ReportsPage() {
  const { t } = useInv()
  useDocumentTitle('inventory.nav.reports')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const org = current?.id ?? ''
  const [from, setFrom] = useState(() => iso(new Date(Date.now() - 30 * 86400000)))
  const [to, setTo] = useState(() => iso(new Date()))
  const report = useResource(
    (signal) =>
      inventoryApi.movementReport(
        org,
        { date_from: from, date_to: to, ...(selectedBranchId ? { branch_id: selectedBranchId } : {}) },
        signal,
      ),
    [org, from, to, selectedBranchId],
    !!org && !!from && !!to && from <= to,
  )
  return (
    <section className="space-y-5">
      <PageHeader title={t('inventory.reports.title')} description={t('inventory.reports.description')} />
      <div className="grid max-w-md gap-3 sm:grid-cols-2">
        <FormField
          label={t('inventory.reports.from')}
          type="date"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
        <FormField
          label={t('inventory.reports.to')}
          type="date"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </div>
      <DataBoundary
        resource={report}
        isEmpty={(d) => d.rows.length === 0}
        emptyIcon={BarChart3}
        emptyTitle={t('inventory.reports.emptyTitle')}
        loadFailed={t('inventory.common.loadFailed')}
      >
        {(d) => (
          <SimpleTable
            columns={[
              t('inventory.cols.product'),
              t('inventory.cols.type'),
              t('inventory.cols.quantity'),
              t('inventory.reports.movements'),
            ]}
          >
            {d.rows.map((r) => (
              <tr key={`${r.branch_id}-${r.product_id}-${r.movement_type}`} className="border-b last:border-0">
                <Td>{r.product_name}</Td>
                <Td>{r.movement_type}</Td>
                <Td right>
                  {qty(r.quantity)} {r.unit}
                </Td>
                <Td right>{r.movements}</Td>
              </tr>
            ))}
          </SimpleTable>
        )}
      </DataBoundary>
    </section>
  )
}

import type { ReactNode } from 'react'
import { useBranch } from '@/features/branch/useBranch'
import { useInv } from './useInv'

/** Branch-scoped screens need one branch chosen in the header. */
export function NeedBranch({ children }: { children: (branchId: string) => ReactNode }) {
  const { t } = useInv()
  const { selectedBranchId } = useBranch()
  if (!selectedBranchId) {
    return (
      <p role="status" className="text-muted-foreground">
        {t('inventory.common.chooseBranch')}
      </p>
    )
  }
  return <>{children(selectedBranchId)}</>
}

export function PageHeader({ title, description }: { title: string; description?: string }) {
  return (
    <div className="space-y-1">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {description ? <p className="max-w-2xl text-muted-foreground">{description}</p> : null}
    </div>
  )
}

export function SimpleTable({ columns, children }: { columns: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-xl border">
      <table className="w-full text-left text-sm">
        <thead className="border-b bg-muted/40 text-muted-foreground">
          <tr>
            {columns.map((column) => (
              <th key={column} scope="col" className="px-3 py-2 font-medium">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

export function Td({ children, right }: { children?: ReactNode; right?: boolean }) {
  return <td className={`px-3 py-2 align-top ${right ? 'text-right tabular-nums' : ''}`}>{children}</td>
}

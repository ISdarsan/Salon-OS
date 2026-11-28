import { Building2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { EmptyState } from '@/components/feedback/EmptyState'
import { cn } from '@/lib/utils'
import { useBranch } from '@/features/branch/useBranch'
import { useInv } from './useInv'

/** Branch-scoped screens need one branch chosen in the header. */
export function NeedBranch({ children }: { children: (branchId: string) => ReactNode }) {
  const { t } = useInv()
  const { selectedBranchId } = useBranch()
  if (!selectedBranchId) {
    return (
      <div role="status">
        <EmptyState icon={Building2} title={t('inventory.common.chooseBranch')} />
      </div>
    )
  }
  return <>{children(selectedBranchId)}</>
}

export { PageHeader } from '@/components/ui/page-header'

export function SimpleTable({
  columns,
  children,
  className,
}: {
  columns: string[]
  children: ReactNode
  className?: string
}) {
  return (
    <div className={cn('overflow-x-auto', className)}>
      <table className="w-full text-left text-sm">
        <thead>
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

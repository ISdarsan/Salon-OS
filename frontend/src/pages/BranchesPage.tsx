import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { useBranch } from '@/features/branch/useBranch'
import type { Branch } from '@/types/api'

function statusLabel(t: ReturnType<typeof useTranslation>['t'], status: Branch['status']): string {
  switch (status) {
    case 'active':
      return t('branches.status_active')
    case 'inactive':
      return t('branches.status_inactive')
    case 'archived':
      return t('branches.status_archived')
    default:
      return status
  }
}

/** Branches the signed-in user may see, exactly as returned by the backend. */
export function BranchesPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.branches')
  const { branches, loadState, selectedBranchId, reload } = useBranch()

  return (
    <section className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('branches.title')}</h1>
        <p className="text-muted-foreground">{t('branches.description')}</p>
      </div>

      {loadState === 'loading' || loadState === 'idle' ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : loadState === 'error' ? (
        <ErrorScreen fullScreen={false} onRetry={reload} description={t('branchSwitcher.loadFailed')} />
      ) : branches.length === 0 ? (
        <EmptyState icon={Building2} title={t('branches.emptyTitle')} description={t('branches.emptyDescription')} />
      ) : (
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-muted-foreground">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.title')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.code')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.city')}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t('branches.status')}
                </th>
              </tr>
            </thead>
            <tbody>
              {branches.map((branch) => (
                <tr key={branch.id} className="border-b last:border-0">
                  <th scope="row" className="px-4 py-3 font-medium">
                    {branch.name}
                    {branch.id === selectedBranchId ? (
                      <Badge variant="secondary" className="ml-2">
                        {t('branches.selected')}
                      </Badge>
                    ) : null}
                  </th>
                  <td className="px-4 py-3">{branch.branch_code}</td>
                  <td className="px-4 py-3">{branch.city ?? '—'}</td>
                  <td className="px-4 py-3">{statusLabel(t, branch.status)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

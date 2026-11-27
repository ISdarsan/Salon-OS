import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { Skeleton } from '@/components/ui/skeleton'
import { ApiError } from '@/services/apiClient'
import type { ResourceState } from '@/hooks/useResource'

interface DataBoundaryProps<T> {
  resource: ResourceState<T>
  isEmpty: (data: T) => boolean
  emptyIcon?: LucideIcon
  emptyTitle: string
  emptyDescription?: string
  loadFailed: string
  /** A 404 is an expected state here (nothing exists for this person yet): show the empty state, not an error. */
  notFoundAsEmpty?: boolean
  children: (data: T) => ReactNode
}

/** Loading, error, empty and data states in one place so every screen handles all four honestly. */
export function DataBoundary<T>({
  resource,
  isEmpty,
  emptyIcon,
  emptyTitle,
  emptyDescription,
  loadFailed,
  notFoundAsEmpty = false,
  children,
}: DataBoundaryProps<T>) {
  const { t } = useTranslation()
  if (resource.loading) {
    return (
      <div className="space-y-2" role="status" aria-label={t('common.loading')}>
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-2/3" />
      </div>
    )
  }
  const expectedMissing = notFoundAsEmpty && resource.error instanceof ApiError && resource.error.status === 404
  if (resource.error && !expectedMissing) {
    return <ErrorScreen fullScreen={false} error={resource.error} description={loadFailed} onRetry={resource.reload} />
  }
  if (expectedMissing || resource.data === null || isEmpty(resource.data)) {
    return (
      <EmptyState
        {...(emptyIcon ? { icon: emptyIcon } : {})}
        title={emptyTitle}
        {...(emptyDescription ? { description: emptyDescription } : {})}
      />
    )
  }
  return <>{children(resource.data)}</>
}

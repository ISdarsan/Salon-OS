import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyState } from '@/components/feedback/EmptyState'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { Skeleton } from '@/components/ui/skeleton'
import type { ResourceState } from '@/hooks/useResource'

interface DataBoundaryProps<T> {
  resource: ResourceState<T>
  isEmpty: (data: T) => boolean
  emptyIcon?: LucideIcon
  emptyTitle: string
  emptyDescription?: string
  loadFailed: string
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
  if (resource.error) {
    return <ErrorScreen fullScreen={false} error={resource.error} description={loadFailed} onRetry={resource.reload} />
  }
  if (resource.data === null || isEmpty(resource.data)) {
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

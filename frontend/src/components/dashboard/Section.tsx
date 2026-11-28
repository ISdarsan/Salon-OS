import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Skeleton } from '@/components/ui/skeleton'
import type { ResourceState } from '@/hooks/useResource'

export interface AlertRow {
  key: string
  text: string
  to: string
}

/** Loading, error and data in one place. A failed section says so; it never shows a made-up number. */
export function Section<T>({
  resource,
  children,
  rows = 3,
}: {
  resource: ResourceState<T>
  children: (data: T) => ReactNode
  rows?: number
}) {
  const { t } = useTranslation()
  if (resource.loading) {
    return (
      <div role="status" aria-label={t('common.loading')} className="space-y-2">
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} className="h-9 w-full" />
        ))}
      </div>
    )
  }
  if (resource.error || resource.data === null) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        {t('dashboard.loadFailed')}{' '}
        <button type="button" onClick={resource.reload} className="min-h-0 text-primary underline underline-offset-4">
          {t('common.retry')}
        </button>
      </p>
    )
  }
  return <>{children(resource.data)}</>
}

import { useTranslation } from 'react-i18next'
import { Skeleton } from '@/components/ui/skeleton'

/** Full-area loading state used while the session or other critical data loads. */
export function LoadingScreen() {
  const { t } = useTranslation()
  return (
    <div role="status" aria-live="polite" className="flex min-h-svh flex-col items-center justify-center gap-4 p-6">
      <div className="w-full max-w-xs space-y-3" aria-hidden="true">
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
      </div>
      <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
    </div>
  )
}

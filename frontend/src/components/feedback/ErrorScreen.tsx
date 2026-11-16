import { TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/button'
import { errorMessageKey } from '@/lib/errors'

interface ErrorScreenProps {
  error?: unknown
  title?: string
  description?: string
  onRetry?: () => void
  children?: ReactNode
  /** Fill the viewport (true) or sit inline inside a page (false). */
  fullScreen?: boolean
}

export function ErrorScreen({ error, title, description, onRetry, children, fullScreen = true }: ErrorScreenProps) {
  const { t } = useTranslation()
  return (
    <div
      role="alert"
      className={`flex flex-col items-center justify-center gap-3 p-6 text-center ${fullScreen ? 'min-h-svh' : 'py-12'}`}
    >
      <TriangleAlert className="size-8 text-destructive" aria-hidden="true" />
      <h1 className="text-xl font-semibold">{title ?? t('pages.error.title')}</h1>
      <p className="max-w-md text-sm text-muted-foreground">
        {description ?? (error ? t(errorMessageKey(error)) : t('pages.error.description'))}
      </p>
      {onRetry ? (
        <Button variant="outline" onClick={onRetry}>
          {t('common.retry')}
        </Button>
      ) : null}
      {children}
    </div>
  )
}

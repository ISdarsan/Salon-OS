import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { paths } from '@/routes/paths'

export function NotFoundPage() {
  const { t } = useTranslation()
  useDocumentTitle('pages.notFound.title')
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-3 p-6 text-center">
      <p className="text-sm font-medium text-muted-foreground">404</p>
      <h1 className="text-2xl font-semibold tracking-tight">{t('pages.notFound.title')}</h1>
      <p className="max-w-md text-muted-foreground">{t('pages.notFound.description')}</p>
      <Button render={<Link to={paths.home} />}>{t('common.backToHome')}</Button>
    </div>
  )
}

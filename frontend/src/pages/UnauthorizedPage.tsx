import { ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { Button } from '@/components/ui/button'
import { paths } from '@/routes/paths'

/** Signed in, but the role does not include this area (HTTP 403 equivalent). */
export function UnauthorizedPage() {
  const { t } = useTranslation()
  useDocumentTitle('pages.unauthorized.title')
  return (
    <EmptyState
      icon={ShieldAlert}
      title={t('pages.unauthorized.title')}
      description={t('pages.unauthorized.description')}
      action={<Button render={<Link to={paths.home} />}>{t('common.backToHome')}</Button>}
    />
  )
}

import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/useAuth'

/** Signed in, but no salon has granted this account any access yet. */
export function NoAccessPage() {
  const { t } = useTranslation()
  useDocumentTitle('pages.noAccess.title')
  const { signOut } = useAuth()
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-3 p-6 text-center">
      <h1 className="text-2xl font-semibold tracking-tight">{t('pages.noAccess.title')}</h1>
      <p className="max-w-md text-muted-foreground">{t('pages.noAccess.description')}</p>
      <Button variant="outline" onClick={() => void signOut()}>
        {t('common.signOut')}
      </Button>
    </div>
  )
}

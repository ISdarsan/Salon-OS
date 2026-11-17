import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { FormField } from '@/components/forms/FormField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/useAuth'
import { useSession } from '@/features/session/useSession'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { portalApi } from '@/services/portalService'

/**
 * Signed in, but no salon has granted this account any access yet. A person can join a salon as a CUSTOMER only if that
 * salon switched self-registration on; the server answers with the same message whether the salon is unknown or closed.
 */
export function NoAccessPage() {
  const { t } = useTranslation()
  useDocumentTitle('pages.noAccess.title')
  const { signOut } = useAuth()
  const { reload } = useSession()
  const [slug, setSlug] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const join = async (event: FormEvent) => {
    event.preventDefault()
    if (!slug.trim()) return
    setBusy(true)
    setFailure(null)
    try {
      await portalApi.enroll(slug.trim())
      reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 p-6 text-center">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{t('pages.noAccess.title')}</h1>
        <p className="max-w-md text-muted-foreground">{t('pages.noAccess.description')}</p>
      </div>
      <form
        className="w-full max-w-sm space-y-3 rounded-2xl border p-5 text-left"
        onSubmit={(event) => void join(event)}
        noValidate
      >
        <h2 className="text-base font-medium">{t('cportal.join.title')}</h2>
        <p className="text-sm text-muted-foreground">{t('cportal.join.help')}</p>
        <FormField
          label={t('cportal.join.code')}
          value={slug}
          onChange={(e) => setSlug(e.target.value)}
          autoComplete="off"
        />
        <FormError error={failure} />
        <Button type="submit" disabled={busy || !slug.trim()}>
          {busy ? t('actions.saving') : t('cportal.join.submit')}
        </Button>
      </form>
      <Button variant="outline" onClick={() => void signOut()}>
        {t('common.signOut')}
      </Button>
    </div>
  )
}

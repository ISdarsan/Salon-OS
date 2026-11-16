import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { Link } from 'react-router-dom'
import { FormField } from '@/components/forms/FormField'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader } from '@/components/ui/card'
import { useAuth } from '@/features/auth/useAuth'
import { AuthLayout } from '@/layouts/AuthLayout'
import { errorMessageKey } from '@/lib/errors'
import { collectErrors, validateEmail, validatePasswordRequired } from '@/lib/forms'

export function LoginPage() {
  const { t } = useTranslation()
  useDocumentTitle('auth.signIn')
  const { signIn, status } = useAuth()
  const [values, setValues] = useState({ email: '', password: '' })
  const [errors, setErrors] = useState<ReturnType<typeof collectErrors<typeof values>>>({})
  const [submitError, setSubmitError] = useState<unknown>(null)
  const [submitting, setSubmitting] = useState(false)

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault()
    const found = collectErrors(values, { email: validateEmail, password: validatePasswordRequired })
    setErrors(found)
    setSubmitError(null)
    if (Object.keys(found).length > 0) return
    setSubmitting(true)
    try {
      await signIn(values.email.trim(), values.password)
      // On success the auth state changes and the public-only guard redirects.
    } catch (error) {
      setSubmitError(error)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout>
      <Card>
        <CardHeader>
          <h1 className="text-xl leading-snug font-semibold">{t('auth.signInTitle')}</h1>
          <CardDescription>{t('auth.signInDescription')}</CardDescription>
        </CardHeader>
        <CardContent>
          {status === 'unconfigured' ? (
            <div role="alert" className="space-y-1 text-sm">
              <p className="font-medium">{t('auth.notConfigured')}</p>
              <p className="text-muted-foreground">{t('auth.notConfiguredHint')}</p>
            </div>
          ) : (
            <form className="space-y-4" onSubmit={(event) => void onSubmit(event)} noValidate>
              <FormField
                label={t('auth.email')}
                type="email"
                autoComplete="email"
                value={values.email}
                onChange={(event) => setValues({ ...values, email: event.target.value })}
                error={errors.email}
              />
              <FormField
                label={t('auth.password')}
                type="password"
                autoComplete="current-password"
                value={values.password}
                onChange={(event) => setValues({ ...values, password: event.target.value })}
                error={errors.password}
              />
              {submitError ? (
                <p role="alert" className="text-sm text-destructive">
                  {t(errorMessageKey(submitError))}
                </p>
              ) : null}
              <Button type="submit" className="w-full" disabled={submitting}>
                {submitting ? t('auth.signingIn') : t('auth.signIn')}
              </Button>
              <p className="text-center text-sm text-muted-foreground">
                {t('auth.noAccount')}{' '}
                <Link to="/register" className="font-medium text-foreground underline underline-offset-4">
                  {t('auth.signUp')}
                </Link>
              </p>
            </form>
          )}
        </CardContent>
      </Card>
    </AuthLayout>
  )
}

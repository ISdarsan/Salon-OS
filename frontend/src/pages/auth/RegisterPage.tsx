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
import { collectErrors, validateEmail, validateNewPassword, validateRequired } from '@/lib/forms'

export function RegisterPage() {
  const { t } = useTranslation()
  useDocumentTitle('auth.signUp')
  const { signUp, status } = useAuth()
  const [values, setValues] = useState({ fullName: '', email: '', password: '' })
  const [errors, setErrors] = useState<ReturnType<typeof collectErrors<typeof values>>>({})
  const [submitError, setSubmitError] = useState<unknown>(null)
  const [submitting, setSubmitting] = useState(false)
  const [needsConfirmation, setNeedsConfirmation] = useState(false)

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault()
    const found = collectErrors(values, {
      fullName: validateRequired('auth.validation.nameRequired'),
      email: validateEmail,
      password: validateNewPassword,
    })
    setErrors(found)
    setSubmitError(null)
    if (Object.keys(found).length > 0) return
    setSubmitting(true)
    try {
      const result = await signUp(values.email.trim(), values.password, values.fullName.trim())
      setNeedsConfirmation(result.needsEmailConfirmation)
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
          <h1 className="text-xl leading-snug font-semibold">{t('auth.signUpTitle')}</h1>
          <CardDescription>{t('auth.signUpDescription')}</CardDescription>
        </CardHeader>
        <CardContent>
          {status === 'unconfigured' ? (
            <div role="alert" className="space-y-1 text-sm">
              <p className="font-medium">{t('auth.notConfigured')}</p>
              <p className="text-muted-foreground">{t('auth.notConfiguredHint')}</p>
            </div>
          ) : needsConfirmation ? (
            <p role="status" className="text-sm">
              {t('auth.checkEmail')}
            </p>
          ) : (
            <form className="space-y-4" onSubmit={(event) => void onSubmit(event)} noValidate>
              <FormField
                label={t('auth.fullName')}
                autoComplete="name"
                value={values.fullName}
                onChange={(event) => setValues({ ...values, fullName: event.target.value })}
                error={errors.fullName}
              />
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
                autoComplete="new-password"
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
                {submitting ? t('auth.signingUp') : t('auth.signUp')}
              </Button>
              <p className="text-center text-sm text-muted-foreground">
                {t('auth.haveAccount')}{' '}
                <Link to="/login" className="font-medium text-foreground underline underline-offset-4">
                  {t('auth.signIn')}
                </Link>
              </p>
            </form>
          )}
        </CardContent>
      </Card>
    </AuthLayout>
  )
}

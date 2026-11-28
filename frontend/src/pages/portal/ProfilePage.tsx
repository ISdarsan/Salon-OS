import { PageHeader } from '@/components/ui/page-header'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormField } from '@/components/forms/FormField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { portalApi } from '@/services/portalService'
import type { PortalProfile } from '@/types/portal'
import { LinkPendingNotice } from './portalUi'
import { usePortalMe } from './usePortalMe'

const PHONE = /^[0-9+()\-\s]{5,32}$/

/** Name and phone are editable. The sign-in e-mail is shown read-only: it belongs to the account, not the salon record. */
export function ProfilePage() {
  const { t } = useTranslation()
  useDocumentTitle('cportal.nav.profile')
  const { organizationId, me } = usePortalMe()
  const profile = useResource(
    (signal) => portalApi.profile(organizationId, signal),
    [organizationId, me.data?.state],
    !!organizationId && me.data?.state !== 'link_pending',
  )
  return (
    <section className="mx-auto max-w-3xl space-y-5">
      <PageHeader title={t('cportal.nav.profile')} description={t('cportal.profileText')} />
      <LinkPendingNotice me={me.data} />
      {me.data?.state === 'link_pending' ? null : (
        <DataBoundary resource={profile} isEmpty={() => false} emptyTitle="" loadFailed={t('cportal.loadFailed')}>
          {(data) => (
            <div className="grid gap-5 md:grid-cols-[15rem_minmax(0,1fr)] md:items-start">
              <div
                aria-hidden="true"
                className="pop-in flex flex-col items-center gap-3 rounded-2xl bg-sidebar p-6 text-center text-sidebar-accent-foreground shadow-raised"
              >
                <span className="grid size-16 place-items-center rounded-full bg-sidebar-primary text-2xl font-semibold text-sidebar-primary-foreground">
                  {data.full_name.trim().charAt(0).toUpperCase()}
                </span>
                <p className="hero-title text-xl leading-tight">{data.full_name}</p>
              </div>
              <ProfileForm organizationId={organizationId} profile={data} />
            </div>
          )}
        </DataBoundary>
      )}
      <p className="text-sm">
        <Link to="/customer/privacy" className="underline-offset-4 hover:underline">
          {t('cportal.privacyLink')}
        </Link>
      </p>
    </section>
  )
}

function ProfileForm({ organizationId, profile }: { organizationId: string; profile: PortalProfile }) {
  const { t } = useTranslation()
  const [name, setName] = useState(profile.full_name)
  const [phone, setPhone] = useState(profile.phone ?? '')
  const [errors, setErrors] = useState<{ name?: boolean; phone?: boolean }>({})
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [saved, setSaved] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const next = { name: !name.trim(), phone: !!phone.trim() && !PHONE.test(phone.trim()) }
    setErrors(next)
    if (next.name || next.phone) return
    setBusy(true)
    setFailure(null)
    setSaved(false)
    try {
      await portalApi.updateProfile(organizationId, { full_name: name.trim(), phone: phone.trim() || null })
      setSaved(true)
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      className="space-y-4 rounded-2xl border bg-card p-5 shadow-card"
      onSubmit={(event) => void submit(event)}
      noValidate
    >
      <div className="space-y-1">
        <p className="text-sm font-medium">{t('cportal.accountEmail')}</p>
        <p className="text-sm">{profile.account_email ?? '—'}</p>
        <p className="text-xs text-muted-foreground">{t('cportal.accountEmailHelp')}</p>
      </div>
      <FormField
        label={t('cportal.fullName')}
        value={name}
        onChange={(e) => setName(e.target.value)}
        error={errors.name ? { key: 'cportal.nameRequired' } : null}
      />
      <FormField
        label={t('cportal.phone')}
        inputMode="tel"
        value={phone}
        onChange={(e) => setPhone(e.target.value)}
        error={errors.phone ? { key: 'cportal.phoneInvalid' } : null}
      />
      <FormError error={failure} />
      {saved ? (
        <p role="status" className="text-sm font-medium">
          {t('cportal.profileSaved')}
        </p>
      ) : null}
      <Button type="submit" disabled={busy}>
        {busy ? t('actions.saving') : t('actions.save')}
      </Button>
    </form>
  )
}

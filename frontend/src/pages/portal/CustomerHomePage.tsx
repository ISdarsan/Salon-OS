import { CalendarPlus, Scissors } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { portalApi } from '@/services/portalService'
import { AppointmentCard, LinkPendingNotice } from './portalUi'
import { usePortalMe } from './usePortalMe'

export function CustomerHomePage() {
  const { t } = useTranslation()
  useDocumentTitle('cportal.nav.home')
  const { organizationId, me } = usePortalMe()
  const linked = me.data?.state === 'linked'
  const upcoming = useResource(
    (signal) => portalApi.appointments(organizationId, 'upcoming', signal),
    [organizationId],
    !!organizationId && linked,
  )
  const next = upcoming.data?.items[0]

  return (
    <section className="space-y-6">
      <div className="reveal relative overflow-hidden rounded-3xl bg-primary p-6 text-primary-foreground shadow-raised md:p-10">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-32 -right-24 size-[26rem] rounded-full border border-primary-foreground/15"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-16 -right-8 size-[17rem] rounded-full border border-primary-foreground/10"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-28 -left-10 size-72 rounded-full bg-[var(--copper)]/25 blur-3xl"
        />
        <div className="relative max-w-xl space-y-3">
          <h1 className="hero-title text-4xl leading-[1.05] md:text-5xl">
            {me.data?.customer_name ? t('cportal.welcomeName', { name: me.data.customer_name }) : t('cportal.welcome')}
          </h1>
          <p className="text-base text-primary-foreground/80">{t('cportal.welcomeText')}</p>
          <div className="flex flex-wrap gap-3 pt-3">
            <Link
              to="/customer/book"
              className="press lift inline-flex h-14 items-center gap-2.5 rounded-xl bg-[var(--copper)] px-5 text-base font-semibold text-white focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none"
            >
              <CalendarPlus className="size-5" aria-hidden="true" />
              {t('cportal.bookNow')}
            </Link>
            <Link
              to="/customer/services"
              className="press inline-flex h-14 items-center gap-2.5 rounded-xl bg-primary-foreground/12 px-5 text-base font-medium transition-colors hover:bg-primary-foreground/20 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none"
            >
              <Scissors className="size-5" aria-hidden="true" />
              {t('cportal.browseServices')}
            </Link>
          </div>
        </div>
      </div>

      <LinkPendingNotice me={me.data} />

      <section aria-labelledby="next-heading" className="space-y-3">
        <h2 id="next-heading" className="text-lg font-semibold tracking-tight">
          {t('cportal.nextAppointment')}
        </h2>
        {next ? (
          <ul>
            <AppointmentCard appointment={next} organizationId={organizationId} onChanged={upcoming.reload} />
          </ul>
        ) : (
          <EmptyState
            icon={CalendarPlus}
            title={t('cportal.noUpcomingTitle')}
            description={t('cportal.noUpcomingDescription')}
          />
        )}
      </section>

      <p className="text-sm text-muted-foreground">
        <Link to="/customer/privacy" className="underline-offset-4 hover:underline">
          {t('cportal.privacyLink')}
        </Link>
      </p>
    </section>
  )
}

import { CalendarPlus, Scissors } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { Button } from '@/components/ui/button'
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
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">
          {me.data?.customer_name ? t('cportal.welcomeName', { name: me.data.customer_name }) : t('cportal.welcome')}
        </h1>
        <p className="text-muted-foreground">{t('cportal.welcomeText')}</p>
      </div>

      <LinkPendingNotice me={me.data} />

      <div className="grid gap-3 sm:grid-cols-2">
        <Button render={<Link to="/customer/book" />} size="lg" className="h-14 justify-start gap-3 text-base">
          <CalendarPlus className="size-5" aria-hidden="true" />
          {t('cportal.bookNow')}
        </Button>
        <Button
          render={<Link to="/customer/services" />}
          size="lg"
          variant="outline"
          className="h-14 justify-start gap-3 text-base"
        >
          <Scissors className="size-5" aria-hidden="true" />
          {t('cportal.browseServices')}
        </Button>
      </div>

      <section aria-labelledby="next-heading" className="space-y-3">
        <h2 id="next-heading" className="text-lg font-semibold">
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

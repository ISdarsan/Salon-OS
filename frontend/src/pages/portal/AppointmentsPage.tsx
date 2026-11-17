import { CalendarCheck, History } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { portalApi } from '@/services/portalService'
import { AppointmentCard, LinkPendingNotice } from './portalUi'
import { usePortalMe } from './usePortalMe'

function AppointmentList({ scope }: { scope: 'upcoming' | 'history' }) {
  const { t } = useTranslation()
  useDocumentTitle(scope === 'upcoming' ? 'cportal.nav.appointments' : 'cportal.nav.history')
  const { organizationId, me } = usePortalMe()
  const list = useResource(
    (signal) => portalApi.appointments(organizationId, scope, signal),
    [organizationId, scope],
    !!organizationId,
  )
  const upcoming = scope === 'upcoming'
  return (
    <section className="space-y-5">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">
          {upcoming ? t('cportal.nav.appointments') : t('cportal.nav.history')}
        </h1>
        <p className="text-muted-foreground">{upcoming ? t('cportal.appointmentsText') : t('cportal.historyText')}</p>
      </div>
      <LinkPendingNotice me={me.data} />
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={upcoming ? CalendarCheck : History}
        emptyTitle={upcoming ? t('cportal.noUpcomingTitle') : t('cportal.noHistoryTitle')}
        emptyDescription={upcoming ? t('cportal.noUpcomingDescription') : t('cportal.noHistoryDescription')}
        loadFailed={t('cportal.loadFailed')}
      >
        {(page) => (
          <ul className="grid gap-3 md:grid-cols-2">
            {page.items.map((appointment) => (
              <AppointmentCard
                key={appointment.id}
                appointment={appointment}
                organizationId={organizationId}
                onChanged={list.reload}
              />
            ))}
          </ul>
        )}
      </DataBoundary>
      {upcoming ? <Button render={<Link to="/customer/book" />}>{t('cportal.bookNow')}</Button> : null}
    </section>
  )
}

export function AppointmentsPage() {
  return <AppointmentList scope="upcoming" />
}

export function HistoryPage() {
  return <AppointmentList scope="history" />
}

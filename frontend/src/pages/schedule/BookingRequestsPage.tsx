import { Inbox } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import { addDays, dateKey, dayStart, formatDayIn, formatTimeIn } from '@/lib/datetime'
import { appointmentApi } from '@/services/phase4Service'

/** Pending requests waiting for a receptionist or manager to confirm or decline them. */
export function BookingRequestsPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.bookings')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const { timeZone } = useSchedulingZone()
  const organizationId = current?.id ?? ''
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const [today] = useState(() => dateKey(new Date(), timeZone))
  const requests = useResource(
    (signal) =>
      appointmentApi.list(
        organizationId,
        {
          status: 'PENDING',
          from: dayStart(today, timeZone).toISOString(),
          to: dayStart(addDays(today, 60), timeZone).toISOString(),
          limit: 200,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
        },
        signal,
      ),
    [organizationId, selectedBranchId, today, timeZone],
    !!organizationId,
  )
  const selected = requests.data?.items.find((a) => a.id === selectedId) ?? null

  return (
    <section className="space-y-5">
      <PageHeader title={t('requests.title')} description={t('requests.description')} />
      <DataBoundary
        resource={requests}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Inbox}
        emptyTitle={t('requests.emptyTitle')}
        emptyDescription={t('requests.emptyDescription')}
        loadFailed={t('requests.loadFailed')}
      >
        {(page) => (
          <ul className="grid gap-3 lg:grid-cols-2">
            {page.items.map((item, index) => {
              const zone = item.timezone ?? timeZone
              const when = new Date(item.starts_at)
              return (
                <li
                  key={item.id}
                  className="reveal lift flex gap-4 rounded-2xl border bg-card p-4 shadow-card"
                  style={{ ['--i' as string]: Math.min(index, 8) }}
                >
                  <div
                    aria-hidden="true"
                    className="flex size-16 shrink-0 flex-col items-center justify-center rounded-xl bg-sidebar text-sidebar-accent-foreground"
                  >
                    <span className="text-[0.65rem] font-medium tracking-widest text-sidebar-primary uppercase">
                      {new Intl.DateTimeFormat(i18n.language, { month: 'short', timeZone: zone }).format(when)}
                    </span>
                    <span className="text-2xl leading-none font-semibold tabular-nums">
                      {new Intl.DateTimeFormat(i18n.language, { day: 'numeric', timeZone: zone }).format(when)}
                    </span>
                  </div>
                  <div className="flex min-w-0 flex-1 flex-col gap-3">
                    <div className="space-y-1 text-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-base font-semibold">
                          {item.customer?.full_name ?? t('calendar.unknownCustomer')}
                        </p>
                        <AppointmentStatusBadge status={item.status} />
                      </div>
                      <p className="font-medium tabular-nums">
                        {formatDayIn(item.starts_at, zone, i18n.language)},{' '}
                        {formatTimeIn(item.starts_at, zone, i18n.language)}
                      </p>
                      <p className="text-muted-foreground">{item.services.map((s) => s.name).join(', ')}</p>
                      <p className="text-muted-foreground">
                        {item.requested_staff
                          ? t('requests.preferred', { name: item.requested_staff.name })
                          : t('requests.noPreference')}
                        {' · '}
                        {t(`source.${item.source}`)}
                      </p>
                      {item.customer_note ? (
                        <p className="rounded-lg bg-muted/70 px-3 py-2 italic">“{item.customer_note}”</p>
                      ) : null}
                    </div>
                    <div className="mt-auto">
                      <Button onClick={() => setSelectedId(item.id)}>{t('requests.review')}</Button>
                    </div>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </DataBoundary>
      {selected ? (
        <AppointmentSheet
          key={selected.id}
          organizationId={organizationId}
          appointment={selected}
          onClose={() => setSelectedId(null)}
          onChanged={requests.reload}
        />
      ) : null}
    </section>
  )
}

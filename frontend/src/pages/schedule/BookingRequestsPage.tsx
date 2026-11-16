import { Inbox } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { Button } from '@/components/ui/button'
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
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('requests.title')}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('requests.description')}</p>
      </div>
      <DataBoundary
        resource={requests}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Inbox}
        emptyTitle={t('requests.emptyTitle')}
        emptyDescription={t('requests.emptyDescription')}
        loadFailed={t('requests.loadFailed')}
      >
        {(page) => (
          <ul className="space-y-2">
            {page.items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4">
                <div className="space-y-1 text-sm">
                  <p className="font-medium">{item.customer?.full_name ?? t('calendar.unknownCustomer')}</p>
                  <p>
                    {formatDayIn(item.starts_at, item.timezone ?? timeZone, i18n.language)},{' '}
                    {formatTimeIn(item.starts_at, item.timezone ?? timeZone, i18n.language)}
                  </p>
                  <p className="text-muted-foreground">{item.services.map((s) => s.name).join(', ')}</p>
                  <p className="text-muted-foreground">
                    {item.requested_staff
                      ? t('requests.preferred', { name: item.requested_staff.name })
                      : t('requests.noPreference')}
                    {' · '}
                    {t(`source.${item.source}`)}
                  </p>
                  {item.customer_note ? <p className="italic">“{item.customer_note}”</p> : null}
                </div>
                <div className="flex items-center gap-2">
                  <AppointmentStatusBadge status={item.status} />
                  <Button onClick={() => setSelectedId(item.id)}>{t('requests.review')}</Button>
                </div>
              </li>
            ))}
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

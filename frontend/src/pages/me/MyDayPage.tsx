import { CalendarCheck } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import { addDays, dateKey, dayStart, formatDayIn, formatTimeIn, shortTime } from '@/lib/datetime'
import { appointmentApi, attendanceApi, scheduleApi } from '@/services/phase4Service'

/** A staff member's own upcoming appointments and weekly schedule. Mobile-first: one column, large tap targets. */
export function MyDayPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.myDay')
  const { current } = useOrganization()
  const { branches } = useBranch()
  const organizationId = current?.id ?? ''
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const me = useResource((signal) => attendanceApi.me(organizationId, signal), [organizationId], !!organizationId)
  const branchId = me.data?.branch_ids[0] ?? null
  const zone = useSchedulingZone(branches.find((b) => b.id === branchId)?.timezone ?? null)
  const [today] = useState(() => dateKey(new Date(), zone.timeZone))

  const appointments = useResource(
    (signal) =>
      appointmentApi.list(
        organizationId,
        {
          from: dayStart(today, zone.timeZone).toISOString(),
          to: dayStart(addDays(today, 8), zone.timeZone).toISOString(),
          limit: 200,
        },
        signal,
      ),
    [organizationId, today, zone.timeZone],
    !!organizationId && !!me.data,
  )
  const schedule = useResource(
    (signal) => scheduleApi.overview(organizationId, branchId ?? '', signal),
    [organizationId, branchId],
    !!organizationId && !!branchId,
  )
  const selected = appointments.data?.items.find((a) => a.id === selectedId) ?? null
  const mine = schedule.data?.[0]

  return (
    <section className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('myDay.title')}</h1>
        <p className="text-muted-foreground">{t('myDay.description')}</p>
      </div>

      <DataBoundary resource={me} isEmpty={() => false} emptyTitle="" loadFailed={t('myDay.noStaffRecord')}>
        {() => (
          <>
            <section aria-labelledby="my-appointments" className="space-y-2">
              <h2 id="my-appointments" className="text-base font-medium">
                {t('myDay.upcoming')}
              </h2>
              <DataBoundary
                resource={appointments}
                isEmpty={(page) => page.items.length === 0}
                emptyIcon={CalendarCheck}
                emptyTitle={t('myDay.emptyTitle')}
                emptyDescription={t('myDay.emptyDescription')}
                loadFailed={t('calendar.loadFailed')}
              >
                {(page) => (
                  <ul className="space-y-2">
                    {page.items.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          onClick={() => setSelectedId(item.id)}
                          className="flex min-h-14 w-full flex-col gap-1 rounded-xl border bg-card px-4 py-3 text-left text-sm hover:bg-muted"
                        >
                          <span className="flex items-center justify-between gap-2">
                            <span className="font-medium">
                              {formatDayIn(item.starts_at, zone.timeZone, i18n.language)},{' '}
                              {formatTimeIn(item.starts_at, zone.timeZone, i18n.language)}
                            </span>
                            <AppointmentStatusBadge status={item.status} />
                          </span>
                          <span>{item.customer?.full_name}</span>
                          <span className="text-muted-foreground">{item.services.map((s) => s.name).join(', ')}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </DataBoundary>
            </section>

            <section aria-labelledby="my-schedule" className="space-y-2">
              <h2 id="my-schedule" className="text-base font-medium">
                {t('myDay.schedule')}
              </h2>
              {mine && mine.rows.filter((r) => r.effective_to === null).length > 0 ? (
                <ul className="divide-y rounded-xl border text-sm">
                  {mine.rows
                    .filter((r) => r.effective_to === null)
                    .map((row) => (
                      <li key={row.id} className="flex justify-between px-4 py-2">
                        <span>{t(`weekdays.d${row.weekday}` as never)}</span>
                        <span>
                          {shortTime(row.start_time)}–{shortTime(row.end_time)}
                        </span>
                      </li>
                    ))}
                </ul>
              ) : (
                <p className="rounded-xl border p-4 text-sm text-muted-foreground">{t('myDay.noSchedule')}</p>
              )}
            </section>
          </>
        )}
      </DataBoundary>

      {selected ? (
        <AppointmentSheet
          key={selected.id}
          organizationId={organizationId}
          appointment={selected}
          onClose={() => setSelectedId(null)}
          onChanged={appointments.reload}
        />
      ) : null}
    </section>
  )
}

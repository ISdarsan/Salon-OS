import { CalendarCheck } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { PageHeader } from '@/components/ui/page-header'
import { SectionHeading } from '@/components/ui/surface'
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
      <PageHeader title={t('myDay.title')} description={t('myDay.description')} />

      <DataBoundary
        resource={me}
        isEmpty={() => false}
        notFoundAsEmpty
        emptyTitle={t('myDay.noStaffTitle')}
        emptyDescription={t('myDay.noStaffRecord')}
        loadFailed={t('errors.generic')}
      >
        {() => (
          <>
            <section aria-labelledby="my-appointments" className="space-y-3">
              <SectionHeading>
                <span id="my-appointments">{t('myDay.upcoming')}</span>
              </SectionHeading>
              <DataBoundary
                resource={appointments}
                isEmpty={(page) => page.items.length === 0}
                emptyIcon={CalendarCheck}
                emptyTitle={t('myDay.emptyTitle')}
                emptyDescription={t('myDay.emptyDescription')}
                loadFailed={t('calendar.loadFailed')}
              >
                {(page) => (
                  <ul className="grid gap-3 lg:grid-cols-2">
                    {page.items.map((item, index) => (
                      <li key={item.id} className="reveal" style={{ ['--i' as string]: Math.min(index, 6) }}>
                        <button
                          type="button"
                          onClick={() => setSelectedId(item.id)}
                          className="lift press flex min-h-20 w-full items-stretch gap-4 rounded-2xl border bg-card p-3 text-left text-sm shadow-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                        >
                          <span className="flex w-20 shrink-0 flex-col items-center justify-center rounded-xl bg-accent px-1 py-2 text-center text-accent-foreground">
                            <span className="text-[0.62rem] font-semibold tracking-wider uppercase">
                              {formatDayIn(item.starts_at, zone.timeZone, i18n.language)}
                            </span>
                            <span className="text-lg leading-tight font-semibold tabular-nums">
                              {formatTimeIn(item.starts_at, zone.timeZone, i18n.language)}
                            </span>
                          </span>
                          <span className="flex min-w-0 flex-1 flex-col justify-center gap-1">
                            <span className="flex items-center justify-between gap-2">
                              <span className="truncate text-base font-medium">{item.customer?.full_name}</span>
                              <AppointmentStatusBadge status={item.status} />
                            </span>
                            <span className="truncate text-muted-foreground">
                              {item.services.map((s) => s.name).join(', ')}
                            </span>
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </DataBoundary>
            </section>

            <section aria-labelledby="my-schedule" className="space-y-3">
              <SectionHeading>
                <span id="my-schedule">{t('myDay.schedule')}</span>
              </SectionHeading>
              {mine && mine.rows.filter((r) => r.effective_to === null).length > 0 ? (
                <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {mine.rows
                    .filter((r) => r.effective_to === null)
                    .map((row, index) => (
                      <li
                        key={row.id}
                        className="reveal rounded-2xl border bg-card p-4 shadow-card"
                        style={{ ['--i' as string]: Math.min(index, 6) }}
                      >
                        <p className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                          {t(`weekdays.d${row.weekday}` as never)}
                        </p>
                        <p className="mt-1 text-lg font-semibold tabular-nums">
                          {shortTime(row.start_time)}–{shortTime(row.end_time)}
                        </p>
                      </li>
                    ))}
                </ul>
              ) : (
                <p className="rounded-2xl border border-dashed p-5 text-sm text-muted-foreground">
                  {t('myDay.noSchedule')}
                </p>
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

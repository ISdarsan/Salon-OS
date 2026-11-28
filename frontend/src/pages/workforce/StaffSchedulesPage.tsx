import { PageHeader } from '@/components/ui/page-header'
import { CalendarClock } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { EmptyState } from '@/components/feedback/EmptyState'
import { FormField } from '@/components/forms/FormField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { shortTime } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { scheduleApi } from '@/services/phase4Service'
import type { StaffSchedule } from '@/types/api'
import { ScheduleSheet } from './ScheduleSheet'

function summary(person: StaffSchedule, dayName: (weekday: number) => string): string {
  const live = person.rows.filter((row) => row.effective_to === null)
  return live
    .map((row) => {
      const brk = row.breaks[0]
      return `${dayName(row.weekday)} ${shortTime(row.start_time)}–${shortTime(row.end_time)}${
        brk ? ` (${shortTime(brk.start_time)}–${shortTime(brk.end_time)})` : ''
      }`
    })
    .join(' · ')
}

/** Who works when, per branch. People with no schedule are flagged, never given default hours. */
export function StaffSchedulesPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.staffSchedules')
  const { current } = useOrganization()
  const { selectedBranch, selectedBranchId, reload: reloadBranches } = useBranch()
  const permissions = usePermissions()
  const organizationId = current?.id ?? ''
  const canManage = selectedBranchId ? permissions.can(Perm.SCHEDULE_MANAGE, selectedBranchId) : false
  const canSetZone = permissions.can(Perm.BRANCH_MANAGE)
  const [editing, setEditing] = useState<string | null>(null)
  const [zone, setZone] = useState('')
  const [zoneFailure, setZoneFailure] = useState<unknown>(null)

  const overview = useResource(
    (signal) => scheduleApi.overview(organizationId, selectedBranchId ?? '', signal),
    [organizationId, selectedBranchId],
    !!organizationId && !!selectedBranchId,
  )
  const person = overview.data?.find((p) => p.staff_id === editing) ?? null
  const dayName = (weekday: number): string => String(t(`weekdays.d${weekday}` as never))

  const saveZone = async (event: FormEvent) => {
    event.preventDefault()
    if (!selectedBranchId) return
    setZoneFailure(null)
    try {
      await scheduleApi.setTimezone(organizationId, selectedBranchId, zone.trim() || null)
      reloadBranches()
    } catch (error) {
      setZoneFailure(error)
    }
  }

  return (
    <section className="space-y-5">
      <PageHeader title={t('schedules.title')} description={t('schedules.description')} />

      {!selectedBranchId ? (
        <EmptyState
          icon={CalendarClock}
          title={t('schedules.pickBranchTitle')}
          description={t('schedules.pickBranchDescription')}
        />
      ) : (
        <>
          <div className="space-y-2 rounded-2xl border bg-card p-4 shadow-card">
            <h2 className="text-base font-medium">{t('schedules.timezone')}</h2>
            <p className="text-sm text-muted-foreground">
              {selectedBranch?.timezone
                ? t('schedules.timezoneIs', { zone: selectedBranch.timezone })
                : t('schedules.timezoneMissing')}
            </p>
            {canSetZone ? (
              <form className="flex max-w-md items-end gap-2" onSubmit={(event) => void saveZone(event)}>
                <div className="flex-1">
                  <FormField
                    label={t('schedules.timezoneLabel')}
                    value={zone}
                    placeholder="Region/City"
                    onChange={(event) => setZone(event.target.value)}
                  />
                </div>
                <Button type="submit" variant="outline">
                  {t('actions.save')}
                </Button>
              </form>
            ) : null}
            <FormError error={zoneFailure} />
          </div>

          <DataBoundary
            resource={overview}
            isEmpty={(rows) => rows.length === 0}
            emptyIcon={CalendarClock}
            emptyTitle={t('schedules.emptyTitle')}
            emptyDescription={t('schedules.emptyDescription')}
            loadFailed={t('schedules.loadFailed')}
          >
            {(rows) => (
              <ul className="grid gap-3 xl:grid-cols-2">
                {rows.map((row, index) => {
                  const live = row.rows.filter((r) => r.effective_to === null)
                  const text = row.schedule_configured ? summary(row, dayName) || t('schedules.noWorkingDays') : ''
                  return (
                    <li
                      key={row.staff_id}
                      className="reveal lift relative rounded-2xl border bg-card p-4 shadow-card"
                      style={{ ['--i' as string]: Math.min(index, 8) }}
                    >
                      <div className="flex items-center gap-3">
                        <span
                          aria-hidden="true"
                          className="grid size-10 shrink-0 place-items-center rounded-full bg-sidebar text-sm font-semibold text-sidebar-accent-foreground"
                        >
                          {row.name.trim().charAt(0).toUpperCase()}
                        </span>
                        <div className="min-w-0 flex-1">
                          <button
                            type="button"
                            className="text-left font-semibold after:absolute after:inset-0 after:rounded-2xl focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
                            onClick={() => setEditing(row.staff_id)}
                          >
                            {row.name}
                          </button>
                          <p className="text-xs text-muted-foreground">
                            {t('schedules.columns.overrides')}: {row.overrides.length}
                          </p>
                        </div>
                        {!row.schedule_configured ? (
                          <span className="rounded-full bg-[var(--copper)]/15 px-2.5 py-1 text-xs font-medium text-[var(--copper)]">
                            {t('schedules.notConfiguredShort')}
                          </span>
                        ) : null}
                      </div>
                      {row.schedule_configured ? (
                        <>
                          <p className="sr-only">{text}</p>
                          <div aria-hidden="true" className="mt-4 grid grid-cols-7 gap-1.5">
                            {[1, 2, 3, 4, 5, 6, 7].map((weekday) => {
                              const day = live.find((r) => r.weekday === weekday)
                              return (
                                <div
                                  key={weekday}
                                  className={
                                    day
                                      ? 'rounded-lg bg-primary/10 px-1 py-2 text-center text-primary'
                                      : 'rounded-lg bg-muted/60 px-1 py-2 text-center text-muted-foreground/70'
                                  }
                                >
                                  <p className="text-[0.65rem] font-semibold tracking-wider uppercase">
                                    {dayName(weekday).slice(0, 3)}
                                  </p>
                                  <p className="mt-1 text-[0.7rem] leading-tight tabular-nums">
                                    {day ? (
                                      <>
                                        {shortTime(day.start_time)}
                                        <br />
                                        {shortTime(day.end_time)}
                                      </>
                                    ) : (
                                      '–'
                                    )}
                                  </p>
                                </div>
                              )
                            })}
                          </div>
                        </>
                      ) : (
                        <p className="mt-3 text-sm text-muted-foreground">{t('schedules.notConfigured')}</p>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </DataBoundary>
        </>
      )}

      {person && selectedBranchId ? (
        <ScheduleSheet
          key={person.staff_id}
          organizationId={organizationId}
          branchId={selectedBranchId}
          person={person}
          canManage={canManage}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            overview.reload()
          }}
        />
      ) : null}
    </section>
  )
}

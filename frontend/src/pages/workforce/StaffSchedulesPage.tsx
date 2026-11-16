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
  const dayName = (weekday: number) => t(`weekdays.d${weekday}` as never)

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
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('schedules.title')}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('schedules.description')}</p>
      </div>

      {!selectedBranchId ? (
        <EmptyState
          icon={CalendarClock}
          title={t('schedules.pickBranchTitle')}
          description={t('schedules.pickBranchDescription')}
        />
      ) : (
        <>
          <div className="space-y-2 rounded-xl border p-4">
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
              <div className="overflow-x-auto rounded-xl border">
                <table className="w-full text-left text-sm">
                  <thead className="border-b bg-muted/40 text-muted-foreground">
                    <tr>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('schedules.columns.person')}
                      </th>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('schedules.columns.pattern')}
                      </th>
                      <th scope="col" className="px-4 py-2 font-medium">
                        {t('schedules.columns.overrides')}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.staff_id} className="border-b last:border-0">
                        <th scope="row" className="px-4 py-3 font-medium">
                          <button
                            type="button"
                            className="text-left underline-offset-4 hover:underline"
                            onClick={() => setEditing(row.staff_id)}
                          >
                            {row.name}
                          </button>
                        </th>
                        <td className="px-4 py-3">
                          {row.schedule_configured ? (
                            summary(row, dayName) || t('schedules.noWorkingDays')
                          ) : (
                            <span className="text-muted-foreground">{t('schedules.notConfiguredShort')}</span>
                          )}
                        </td>
                        <td className="px-4 py-3">{row.overrides.length}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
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

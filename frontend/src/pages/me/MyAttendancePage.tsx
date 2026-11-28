import { Clock } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { ON_DARK } from '@/components/dashboard/stats'
import { PageHeader } from '@/components/ui/page-header'
import { cn } from '@/lib/utils'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { deviceTimeZone, formatDateKey, formatTimeIn } from '@/lib/datetime'
import { attendanceApi } from '@/services/phase4Service'

/**
 * Punch in / out for the signed-in staff member. The browser is NOT asked for its location: presence is not
 * verified yet (a later, separately approved enhancement), and the screen says so.
 */
export function MyAttendancePage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.myAttendance')
  const { current } = useOrganization()
  const { branches, selectedBranchId } = useBranch()
  const organizationId = current?.id ?? ''
  const [chosen, setChosen] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const me = useResource((signal) => attendanceApi.me(organizationId, signal), [organizationId], !!organizationId)
  const open = useResource((signal) => attendanceApi.open(organizationId, signal), [organizationId], !!organizationId)
  const history = useResource(
    (signal) => attendanceApi.list(organizationId, { limit: 20 }, signal),
    [organizationId],
    !!organizationId,
  )

  const myBranches = branches.filter((b) => me.data?.branch_ids.includes(b.id))
  const branchId =
    chosen ||
    open.data?.branch_id ||
    (selectedBranchId && me.data?.branch_ids.includes(selectedBranchId) ? selectedBranchId : '') ||
    myBranches[0]?.id ||
    ''
  const branch = branches.find((b) => b.id === branchId)

  const act = async (kind: 'in' | 'out') => {
    setBusy(true)
    setFailure(null)
    try {
      await (kind === 'in'
        ? attendanceApi.punchIn(organizationId, branchId)
        : attendanceApi.punchOut(organizationId, branchId))
      open.reload()
      history.reload()
    } catch (error) {
      setFailure(error)
      open.reload()
    } finally {
      setBusy(false)
    }
  }

  const zone = (value: string | null) => value ?? deviceTimeZone()

  return (
    <section className="mx-auto max-w-xl space-y-6">
      <PageHeader title={t('myAttendance.title')} description={t('myAttendance.description')} />

      <DataBoundary
        resource={me}
        isEmpty={() => false}
        notFoundAsEmpty
        emptyTitle={t('myDay.noStaffTitle')}
        emptyDescription={t('myDay.noStaffRecord')}
        loadFailed={t('errors.generic')}
      >
        {() => (
          <div
            className={cn(
              'reveal relative space-y-5 overflow-hidden rounded-3xl bg-sidebar p-6 text-sidebar-foreground shadow-raised',
              ON_DARK,
            )}
          >
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -top-24 -right-24 size-64 rounded-full border border-sidebar-primary/20"
            />
            {myBranches.length > 1 && !open.data ? (
              <SelectField
                label={t('myAttendance.branch')}
                value={branchId}
                onChange={(e) => setChosen(e.target.value)}
              >
                {myBranches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </SelectField>
            ) : (
              <p className="text-sm text-muted-foreground">{branch?.name}</p>
            )}
            {open.data ? (
              <>
                <p role="status" className="flex items-center gap-2.5 text-lg font-medium">
                  <span aria-hidden="true" className="relative flex size-2.5">
                    <span className="absolute inline-flex size-full animate-ping rounded-full bg-sidebar-primary/60" />
                    <span className="relative inline-flex size-2.5 rounded-full bg-sidebar-primary" />
                  </span>
                  {t('myAttendance.punchedInAt', {
                    time: formatTimeIn(open.data.punched_in_at ?? '', zone(open.data.timezone), i18n.language),
                  })}
                </p>
                <Button size="lg" className="h-14 w-full text-base" disabled={busy} onClick={() => void act('out')}>
                  {t('myAttendance.punchOut')}
                </Button>
              </>
            ) : (
              <>
                <p role="status" className="flex items-center gap-2.5 text-lg font-medium">
                  <span aria-hidden="true" className="size-2.5 rounded-full bg-muted-foreground/50" />
                  {t('myAttendance.notPunchedIn')}
                </p>
                <Button
                  size="lg"
                  className="h-14 w-full text-base"
                  disabled={busy || !branchId}
                  onClick={() => void act('in')}
                >
                  {t('myAttendance.punchIn')}
                </Button>
              </>
            )}
            <FormError error={failure} />
            <p className="text-xs text-muted-foreground">{t('myAttendance.notVerified')}</p>
          </div>
        )}
      </DataBoundary>

      {me.data ? (
        <section aria-labelledby="attendance-history" className="space-y-3">
          <h2 id="attendance-history" className="text-base font-semibold tracking-tight">
            {t('myAttendance.history')}
          </h2>
          <DataBoundary
            resource={history}
            isEmpty={(page) => page.items.length === 0}
            emptyIcon={Clock}
            emptyTitle={t('myAttendance.emptyTitle')}
            loadFailed={t('attendance.loadFailed')}
          >
            {(page) => (
              <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card text-sm">
                {page.items.map((row) => (
                  <li key={row.id} className="flex flex-wrap justify-between gap-2 px-4 py-3">
                    <span>{formatDateKey(row.attendance_date, i18n.language, { year: undefined })}</span>
                    <span>
                      {row.punched_in_at ? formatTimeIn(row.punched_in_at, zone(row.timezone), i18n.language) : '—'} –{' '}
                      {row.punched_out_at
                        ? formatTimeIn(row.punched_out_at, zone(row.timezone), i18n.language)
                        : row.punched_in_at
                          ? t('attendance.open')
                          : '—'}
                    </span>
                    <span className="text-muted-foreground">{t(`attendanceStatus.${row.status}`)}</span>
                  </li>
                ))}
              </ul>
            )}
          </DataBoundary>
        </section>
      ) : null}
    </section>
  )
}

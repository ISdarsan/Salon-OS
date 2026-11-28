import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { SelectField } from '@/components/forms/SelectField'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { BookingSheet } from '@/components/scheduling/BookingSheet'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import {
  addDays,
  addMonths,
  dateKey,
  dayStart,
  formatDateKey,
  formatTimeIn,
  startOfMonth,
  startOfWeek,
} from '@/lib/datetime'
import { cn } from '@/lib/utils'
import { PageHeader } from '@/components/ui/page-header'
import { Perm } from '@/lib/permissions'
import { appointmentApi } from '@/services/phase4Service'
import type { Appointment } from '@/types/api'

type View = 'day' | 'week' | 'month'
const VIEWS: View[] = ['day', 'week', 'month']
const STATUSES = ['PENDING', 'CONFIRMED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED', 'NO_SHOW'] as const
const LIMIT = 500

function rangeFor(view: View, anchor: string): { start: string; end: string } {
  if (view === 'day') return { start: anchor, end: addDays(anchor, 1) }
  if (view === 'week') {
    const start = startOfWeek(anchor)
    return { start, end: addDays(start, 7) }
  }
  const start = startOfWeek(startOfMonth(anchor))
  return { start, end: addDays(start, 42) }
}

/** The day/week/month calendar. All data comes from the backend; nothing is demo data. */
export function SchedulePage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.schedule')
  const { current } = useOrganization()
  const { selectedBranchId, selectedBranch } = useBranch()
  const permissions = usePermissions()
  const { timeZone, isDeviceZone } = useSchedulingZone()
  const organizationId = current?.id ?? ''

  const [view, setView] = useState<View>('day')
  const [anchor, setAnchor] = useState(() => dateKey(new Date(), timeZone))
  const [staffId, setStaffId] = useState('')
  const [status, setStatus] = useState('')
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [creating, setCreating] = useState<'appointment' | 'walk-in' | null>(null)

  const range = rangeFor(view, anchor)
  const from = dayStart(range.start, timeZone).toISOString()
  const to = dayStart(range.end, timeZone).toISOString()

  const stylists = useResource(
    (signal) => appointmentApi.stylists(organizationId, selectedBranchId ?? '', signal),
    [organizationId, selectedBranchId],
    !!organizationId && !!selectedBranchId && permissions.canAnywhere(Perm.APPOINTMENT_CREATE),
  )
  const appointments = useResource(
    (signal) =>
      appointmentApi.list(
        organizationId,
        {
          from,
          to,
          limit: LIMIT,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
          ...(staffId ? { staff_id: staffId } : {}),
          ...(status ? { status } : {}),
          ...(query.trim() ? { q: query.trim() } : {}),
        },
        signal,
      ),
    [organizationId, from, to, selectedBranchId, staffId, status, query],
    !!organizationId,
  )

  const byDay = useMemo(() => {
    const groups = new Map<string, Appointment[]>()
    for (const item of appointments.data?.items ?? []) {
      const key = dateKey(item.starts_at, timeZone)
      groups.set(key, [...(groups.get(key) ?? []), item])
    }
    return groups
  }, [appointments.data, timeZone])
  const selected = appointments.data?.items.find((a) => a.id === selectedId) ?? null

  const step = (direction: 1 | -1) =>
    setAnchor((current) =>
      view === 'month' ? addMonths(current, direction) : addDays(current, direction * (view === 'week' ? 7 : 1)),
    )
  const label =
    view === 'day'
      ? formatDateKey(anchor, i18n.language)
      : view === 'week'
        ? `${formatDateKey(range.start, i18n.language, { year: undefined })} – ${formatDateKey(addDays(range.end, -1), i18n.language)}`
        : formatDateKey(anchor, i18n.language, { weekday: undefined, day: undefined })

  const chip = (item: Appointment, compact = false) => (
    <button
      key={item.id}
      type="button"
      onClick={() => setSelectedId(item.id)}
      className={cn(
        'w-full rounded-lg border bg-card text-left transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
        compact ? 'px-2 py-1 text-xs' : 'space-y-1 px-3 py-2 text-sm',
      )}
    >
      <span className="flex flex-wrap items-center justify-between gap-1">
        <span className="font-medium">
          {formatTimeIn(item.starts_at, timeZone, i18n.language)}
          {!compact && item.ends_at ? ` – ${formatTimeIn(item.ends_at, timeZone, i18n.language)}` : ''}
        </span>
        <AppointmentStatusBadge status={item.status} />
      </span>
      <span className="block truncate">{item.customer?.full_name ?? t('calendar.unknownCustomer')}</span>
      {!compact ? (
        <span className="block text-muted-foreground">
          {item.services.map((s) => s.name).join(', ')} · {item.staff?.name ?? t('calendar.unassigned')}
          {item.needs_manual_scheduling ? ` · ${t('calendar.endNotSet')}` : ''}
        </span>
      ) : null}
    </button>
  )

  const days = Array.from({ length: view === 'month' ? 42 : view === 'week' ? 7 : 1 }, (_, i) =>
    addDays(range.start, i),
  )

  return (
    <section className="space-y-5">
      <PageHeader
        title={t('calendar.title')}
        description={
          selectedBranch ? t('calendar.forBranch', { name: selectedBranch.name }) : t('calendar.allBranches')
        }
        actions={
          permissions.canAnywhere(Perm.APPOINTMENT_CREATE) ? (
            <>
              <Button onClick={() => setCreating('appointment')}>{t('calendar.newAppointment')}</Button>
              <Button variant="outline" onClick={() => setCreating('walk-in')}>
                {t('calendar.newWalkIn')}
              </Button>
            </>
          ) : undefined
        }
      />

      {isDeviceZone ? (
        <p role="note" className="rounded-xl border border-[var(--copper)]/40 bg-[var(--copper)]/10 p-3 text-sm">
          {t('calendar.deviceZone')}
        </p>
      ) : (
        <p className="text-xs text-muted-foreground">{t('calendar.timesIn', { zone: timeZone })}</p>
      )}

      <div className="space-y-4 rounded-2xl border bg-card p-4 shadow-card">
        <div className="flex flex-wrap items-end gap-3">
          <div role="group" aria-label={t('calendar.view')} className="flex rounded-xl bg-muted p-1">
            {VIEWS.map((option) => (
              <Button
                key={option}
                size="sm"
                variant={view === option ? 'default' : 'ghost'}
                aria-pressed={view === option}
                onClick={() => setView(option)}
              >
                {t(`calendar.views.${option}`)}
              </Button>
            ))}
          </div>
          <div className="flex items-center gap-1">
            <Button size="icon" variant="outline" aria-label={t('calendar.previous')} onClick={() => step(-1)}>
              <ChevronLeft className="size-4" aria-hidden="true" />
            </Button>
            <Button size="sm" variant="outline" onClick={() => setAnchor(dateKey(new Date(), timeZone))}>
              {t('calendar.today')}
            </Button>
            <Button size="icon" variant="outline" aria-label={t('calendar.next')} onClick={() => step(1)}>
              <ChevronRight className="size-4" aria-hidden="true" />
            </Button>
          </div>
          <p className="min-w-40 text-sm font-medium" aria-live="polite">
            {label}
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <SelectField
            label={t('calendar.filterStylist')}
            value={staffId}
            disabled={!selectedBranchId || !stylists.data}
            onChange={(event) => setStaffId(event.target.value)}
            help={selectedBranchId ? undefined : t('calendar.pickBranchForStylists')}
          >
            <option value="">{t('calendar.everyone')}</option>
            {stylists.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
          <SelectField
            label={t('calendar.filterStatus')}
            value={status}
            onChange={(event) => setStatus(event.target.value)}
          >
            <option value="">{t('calendar.allStatuses')}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`apptStatus.${s}`)}
              </option>
            ))}
          </SelectField>
          <div className="space-y-1.5">
            <label htmlFor="calendar-search" className="text-sm font-medium">
              {t('calendar.search')}
            </label>
            <Input id="calendar-search" value={query} onChange={(event) => setQuery(event.target.value)} />
          </div>
        </div>
      </div>

      <DataBoundary
        resource={appointments}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={CalendarDays}
        emptyTitle={query || status || staffId ? t('calendar.noMatches') : t('calendar.emptyTitle')}
        emptyDescription={t('calendar.emptyDescription')}
        loadFailed={t('calendar.loadFailed')}
      >
        {(page) => (
          <div className="space-y-3">
            {page.total > page.items.length ? (
              <p role="status" className="text-sm text-muted-foreground">
                {t('calendar.truncated', { shown: page.items.length, total: page.total })}
              </p>
            ) : null}
            {view === 'day' ? (
              <ol className="space-y-2" aria-label={label}>
                {page.items.map((item) => (
                  <li key={item.id}>{chip(item)}</li>
                ))}
              </ol>
            ) : (
              <div
                className={cn('grid gap-2', view === 'week' ? 'sm:grid-cols-7' : 'grid-cols-1 sm:grid-cols-7')}
                role="grid"
                aria-label={label}
              >
                {days.map((day) => {
                  const items = byDay.get(day) ?? []
                  const inMonth = view !== 'month' || day.slice(0, 7) === anchor.slice(0, 7)
                  const shown = view === 'month' ? items.slice(0, 3) : items
                  return (
                    <div
                      key={day}
                      role="gridcell"
                      className={cn('min-h-20 space-y-1 rounded-lg border p-2', !inMonth && 'opacity-50')}
                    >
                      <button
                        type="button"
                        className="text-xs font-medium underline-offset-4 hover:underline"
                        onClick={() => {
                          setAnchor(day)
                          setView('day')
                        }}
                      >
                        {formatDateKey(day, i18n.language, {
                          year: undefined,
                          month: view === 'month' ? undefined : 'short',
                        })}
                      </button>
                      {shown.map((item) => chip(item, true))}
                      {items.length > shown.length ? (
                        <p className="text-xs text-muted-foreground">
                          {t('calendar.more', { count: items.length - shown.length })}
                        </p>
                      ) : null}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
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
      {creating ? (
        <BookingSheet
          organizationId={organizationId}
          mode={creating}
          onClose={() => setCreating(null)}
          onSaved={() => {
            setCreating(null)
            appointments.reload()
          }}
        />
      ) : null}
    </section>
  )
}

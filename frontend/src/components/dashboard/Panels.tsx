import { Users } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { geometry } from '@/components/reports/format'
import type { ResourceState } from '@/hooks/useResource'
import { formatTimeIn } from '@/lib/datetime'
import { rupees } from '@/lib/decimal'
import { cn } from '@/lib/utils'
import type { TodaySummary } from '@/services/phase4Service'
import type { Appointment, Attendance } from '@/types/api'
import type { ReportResult } from '@/types/reports'

/* ------------------------------------------------------------------ team */

interface TeamRow {
  id: string
  name: string
  status: Attendance['status'] | null
  out: boolean
  total: number
  done: number
}

function presenceLabel(row: TeamRow, t: (key: never) => string): { text: string; tone: 'live' | 'warn' | 'quiet' } {
  const tr = t as unknown as (key: string) => string
  switch (row.status) {
    case 'PRESENT':
      return row.out
        ? { text: tr('dashboard.sig.punchedOut'), tone: 'quiet' }
        : { text: tr('dashboard.sig.onShift'), tone: 'live' }
    case 'LATE':
      return {
        text: `${tr('dashboard.sig.late')}${row.out ? ` · ${tr('dashboard.sig.punchedOut')}` : ''}`,
        tone: 'warn',
      }
    case 'HALF_DAY':
      return { text: tr('dashboard.sig.halfDay'), tone: 'quiet' }
    case 'ABSENT':
      return { text: tr('dashboard.sig.absent'), tone: 'quiet' }
    case 'ON_LEAVE':
      return { text: tr('dashboard.sig.onLeave'), tone: 'quiet' }
    case 'PENDING_REVIEW':
      return { text: tr('dashboard.sig.review'), tone: 'warn' }
    default:
      return { text: tr('dashboard.sig.noRecord'), tone: 'quiet' }
  }
}

export function TeamList({
  attendance,
  appointments,
  showPresence,
  showWorkload,
}: {
  attendance: Attendance[]
  appointments: Appointment[]
  showPresence: boolean
  /** Workload is only meaningful when this person can read EVERY appointment; otherwise it would count their own only. */
  showWorkload: boolean
}) {
  const { t } = useTranslation()
  const rows = new Map<string, TeamRow>()
  for (const record of attendance) {
    rows.set(record.staff_id, {
      id: record.staff_id,
      name: record.staff_name ?? '—',
      status: record.status,
      out: record.punched_out_at !== null,
      total: 0,
      done: 0,
    })
  }
  for (const a of showWorkload ? appointments : []) {
    if (!a.staff || a.status === 'CANCELLED' || a.status === 'NO_SHOW') continue
    const row = rows.get(a.staff.id) ?? {
      id: a.staff.id,
      name: a.staff.name,
      status: null,
      out: false,
      total: 0,
      done: 0,
    }
    row.total += 1
    if (a.status === 'COMPLETED') row.done += 1
    rows.set(a.staff.id, row)
  }
  const onShift = (r: TeamRow) => (r.status === 'PRESENT' || r.status === 'LATE') && !r.out
  const list = [...rows.values()].sort((a, b) => Number(onShift(b)) - Number(onShift(a)) || b.total - a.total)
  const max = Math.max(1, ...list.map((r) => r.total))
  if (list.length === 0)
    return (
      <div className="flex flex-col items-center gap-2 py-6 text-center">
        <span className="float grid size-12 place-items-center rounded-full bg-accent text-accent-foreground">
          <Users className="size-5" aria-hidden="true" />
        </span>
        <p className="max-w-[16rem] text-sm text-muted-foreground">{t('dashboard.sig.teamEmpty')}</p>
      </div>
    )
  return (
    <ul className="divide-y">
      {list.slice(0, 8).map((row) => {
        const presence = presenceLabel(row, t as never)
        return (
          <li key={row.id} className="space-y-1.5 py-2.5 first:pt-0 last:pb-0">
            <div className="flex items-center gap-2.5">
              <span
                aria-hidden="true"
                className="grid size-8 shrink-0 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-foreground"
              >
                {Array.from(row.name.trim())[0]?.toUpperCase() ?? '·'}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{row.name}</p>
                {showPresence ? (
                  <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <span
                      aria-hidden="true"
                      className={cn(
                        'size-1.5 rounded-full',
                        presence.tone === 'live' && 'bg-primary',
                        presence.tone === 'warn' && 'bg-[var(--copper)]',
                        presence.tone === 'quiet' && 'bg-muted-foreground/50',
                      )}
                    />
                    {presence.text}
                  </p>
                ) : null}
              </div>
              {showWorkload ? (
                <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                  {row.total > 0 ? t('dashboard.sig.booked', { count: row.total }) : t('dashboard.sig.noBookings')}
                </span>
              ) : null}
            </div>
            {showWorkload ? (
              <div className="flex h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                <div className="bg-primary" style={{ width: `${(row.done / max) * 100}%` }} />
                <div className="bg-primary/35" style={{ width: `${((row.total - row.done) / max) * 100}%` }} />
              </div>
            ) : null}
          </li>
        )
      })}
    </ul>
  )
}

/** What plain Staff see instead of the team view: their own shift and their own workload, nothing about colleagues. */
export function PersonalPanel({
  shift,
  appointments,
  canPunch,
}: {
  shift: ResourceState<Attendance | null>
  appointments: Appointment[]
  canPunch: boolean
}) {
  const { t, i18n } = useTranslation()
  const mine = appointments.filter((a) => a.status !== 'CANCELLED' && a.status !== 'NO_SHOW')
  const done = mine.filter((a) => a.status === 'COMPLETED').length
  return (
    <div className="space-y-4">
      {canPunch ? (
        <div className="space-y-1">
          {shift.loading ? (
            <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
          ) : shift.error ? (
            <p role="status" className="text-sm text-muted-foreground">
              {t('dashboard.loadFailed')}
            </p>
          ) : shift.data?.punched_in_at ? (
            <p className="flex items-center gap-2 text-sm font-medium">
              <span aria-hidden="true" className="size-2 rounded-full bg-primary" />
              {t('dashboard.sig.shiftSince', {
                time: formatTimeIn(shift.data.punched_in_at, shift.data.timezone ?? 'UTC', i18n.language),
              })}
            </p>
          ) : (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <span aria-hidden="true" className="size-2 rounded-full bg-muted-foreground/50" />
              {t('dashboard.sig.notPunched')}
            </p>
          )}
          <Link to="/my/attendance" className="inline-block text-sm text-primary underline-offset-4 hover:underline">
            {t('dashboard.sig.punchLink')} →
          </Link>
        </div>
      ) : null}
      {mine.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('dashboard.noneToday')}</p>
      ) : (
        <div className="space-y-1.5">
          <p className="text-sm font-medium tabular-nums">
            {t('dashboard.sig.yourWorkload', { done, total: mine.length })}
          </p>
          <div className="flex h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden="true">
            <div className="bg-primary" style={{ width: `${(done / mine.length) * 100}%` }} />
          </div>
        </div>
      )}
    </div>
  )
}

/** The dot-and-label language `TeamList` uses, reused so today's presence reads the same way whoever is looking. */
const STATE_TONE: Record<TodaySummary['people'][number]['state'], 'live' | 'warn' | 'quiet'> = {
  present: 'live',
  approved_leave: 'quiet',
  not_marked_yet: 'warn',
}

/**
 * Who is in today, from the dedicated Today endpoint (attendance, leave and schedule already reconciled server-side).
 * Used by the Owner (every branch), HR (every branch) and the Manager (their own branch only) — the branch name is
 * shown on each row only when more than one branch is in view, never invented when the person cannot see others.
 */
export function TodayAttendance({ counts, people, branchScoped }: { counts: TodaySummary['counts']; people: TodaySummary['people']; branchScoped: boolean }) {
  const { t } = useTranslation()
  const stats: Array<{ key: keyof TodaySummary['counts']; tone: 'live' | 'warn' | 'quiet'; label: string }> = [
    { key: 'scheduled', tone: 'quiet', label: t('dashboard.todayScheduled') },
    { key: 'present', tone: 'live', label: t('dashboard.todayPresent') },
    { key: 'approved_leave', tone: 'quiet', label: t('dashboard.todayLeave') },
    { key: 'not_marked_yet', tone: 'warn', label: t('dashboard.todayNotMarked') },
  ]
  return (
    <div className="space-y-4">
      <dl className="flex flex-wrap gap-x-5 gap-y-2">
        {stats.map((stat) => (
          <div key={stat.key} className="flex items-center gap-1.5 text-sm">
            <span
              aria-hidden="true"
              className={cn(
                'size-1.5 rounded-full',
                stat.tone === 'live' && 'bg-primary',
                stat.tone === 'warn' && counts[stat.key] > 0 && 'bg-[var(--copper)]',
                stat.tone === 'warn' && counts[stat.key] === 0 && 'bg-muted-foreground/50',
                stat.tone === 'quiet' && 'bg-muted-foreground/50',
              )}
            />
            <dt className="text-muted-foreground">{stat.label}</dt>
            <dd className="font-semibold tabular-nums">{counts[stat.key]}</dd>
          </div>
        ))}
      </dl>
      {people.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('dashboard.sig.teamEmpty')}</p>
      ) : (
        <ul className="divide-y">
          {people.map((person) => (
            <li key={`${person.branch_id}-${person.staff_id}`} className="flex items-center gap-2.5 py-2.5 first:pt-0 last:pb-0">
              <span
                aria-hidden="true"
                className="grid size-8 shrink-0 place-items-center rounded-full bg-accent text-xs font-semibold text-accent-foreground"
              >
                {Array.from(person.name.trim())[0]?.toUpperCase() ?? '·'}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{person.name}</p>
                {!branchScoped ? <p className="truncate text-xs text-muted-foreground">{person.branch_name}</p> : null}
              </div>
              <p className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
                <span
                  aria-hidden="true"
                  className={cn(
                    'size-1.5 rounded-full',
                    STATE_TONE[person.state] === 'live' && 'bg-primary',
                    STATE_TONE[person.state] === 'warn' && 'bg-[var(--copper)]',
                    STATE_TONE[person.state] === 'quiet' && 'bg-muted-foreground/50',
                  )}
                />
                {t(`dashboard.todayState.${person.state}`)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ branches */

/** Ten pips: how many are filled is geometry (share of the leading branch); the figure beside it is exact. */
export function BranchLedger({ result }: { result: ReportResult }) {
  const { t, i18n } = useTranslation()
  const rows = result.tables.find((tbl) => tbl.key === 'by_branch')?.rows ?? []
  const max = Math.max(1, ...rows.map((r) => geometry(r.net_revenue_ex_gst)))
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">{t('dashboard.noBranches')}</p>
  return (
    <ul className="space-y-3">
      {rows.map((row) => {
        const filled = Math.round((geometry(row.net_revenue_ex_gst) / max) * 10)
        return (
          <li key={row.branch} className="space-y-1.5">
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="truncate font-medium">{row.branch}</span>
              <span className="tabular-nums">{rupees(row.net_revenue_ex_gst, i18n.language)}</span>
            </div>
            <div className="flex gap-1" aria-hidden="true">
              {Array.from({ length: 10 }, (_, i) => (
                <span key={i} className={cn('h-2 flex-1 rounded-[3px]', i < filled ? 'bg-primary' : 'bg-muted')} />
              ))}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

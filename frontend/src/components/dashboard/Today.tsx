import { CalendarClock } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useVisibleNav } from '@/hooks/useVisibleNav'
import { formatTimeIn } from '@/lib/datetime'
import { cn } from '@/lib/utils'
import type { Appointment } from '@/types/api'

/** An empty day is a normal state: it says so calmly and offers the next useful step. */
export function EmptyToday({ personal = false }: { personal?: boolean }) {
  const { t } = useTranslation()
  const nav = useVisibleNav().flatMap((group) => group.items)
  const walkIn = nav.find((item) => item.id === 'walk-ins')
  const calendar = nav.find((item) => item.id === 'schedule')
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-8 text-center">
      <span className="float relative grid size-16 place-items-center rounded-full bg-accent text-accent-foreground">
        <span aria-hidden="true" className="absolute inset-0 rounded-full border border-primary/20" />
        <span aria-hidden="true" className="absolute -inset-2 rounded-full border border-dashed border-primary/15" />
        <CalendarClock className="size-7" aria-hidden="true" />
      </span>
      <div className="space-y-1">
        <p className="font-medium">{t('dashboard.sig.emptyTitle')}</p>
        <p className="mx-auto max-w-xs text-sm text-muted-foreground">
          {personal ? t('dashboard.sig.emptyOwnBody') : t('dashboard.sig.emptyBody')}
        </p>
      </div>
      {!personal && (walkIn || calendar) ? (
        <p className="flex flex-wrap justify-center gap-x-5 gap-y-1 pt-1 text-sm font-medium">
          {walkIn ? (
            <Link to={walkIn.to} className="text-primary underline-offset-4 hover:underline">
              {t('dashboard.sig.addWalkIn')} →
            </Link>
          ) : null}
          {calendar ? (
            <Link to={calendar.to} className="text-primary underline-offset-4 hover:underline">
              {t('dashboard.sig.openCalendar')} →
            </Link>
          ) : null}
        </p>
      ) : null}
    </div>
  )
}

function Row({ a, tone }: { a: Appointment; tone: 'live' | 'next' | 'done' }) {
  const { t, i18n } = useTranslation()
  return (
    <li className="relative">
      <span
        aria-hidden="true"
        className={cn(
          'absolute top-3.5 -left-[1.68rem] size-3 rounded-full ring-4 ring-card',
          tone === 'live' && 'bg-[var(--copper)] shadow-[0_0_0_3px_oklch(0.6_0.13_50/0.2)]',
          tone === 'next' && 'bg-primary',
          tone === 'done' && 'bg-muted-foreground/40',
        )}
      />
      <div
        className={cn(
          'flex items-center gap-3 rounded-xl px-3 py-2.5 transition-colors duration-200',
          tone === 'live' ? 'bg-[var(--copper)]/10' : 'hover:bg-muted/70',
          tone === 'done' && 'opacity-75',
        )}
      >
        <time dateTime={a.starts_at} className="w-16 shrink-0 text-sm font-semibold tabular-nums">
          {formatTimeIn(a.starts_at, a.timezone ?? 'UTC', i18n.language)}
        </time>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium">
            {a.customer?.full_name ?? t('dashboard.walkIn')}
            {a.status === 'PENDING' ? (
              <span className="ml-2 text-xs font-normal text-[var(--copper)]">{t('apptStatus.PENDING')}</span>
            ) : null}
          </p>
          <p className="truncate text-xs text-muted-foreground">
            {a.services.map((s) => s.name).join(', ')}
            {a.staff ? ` · ${a.staff.name}` : ''}
          </p>
        </div>
      </div>
    </li>
  )
}

function Group({
  label,
  rows,
  tone,
  max,
}: {
  label: string
  rows: Appointment[]
  tone: 'live' | 'next' | 'done'
  max: number
}) {
  const { t } = useTranslation()
  if (rows.length === 0) return null
  return (
    <div className="space-y-1.5">
      <h3 className="flex items-center gap-2 text-[0.7rem] font-semibold tracking-[0.12em] text-muted-foreground uppercase">
        {label}
        <span className="rounded-full bg-muted px-1.5 py-0.5 text-[0.65rem] tabular-nums">{rows.length}</span>
      </h3>
      <ol className="ml-2.5 space-y-0.5 border-l border-dashed pl-6">
        {rows.slice(0, max).map((a) => (
          <Row key={a.id} a={a} tone={tone} />
        ))}
      </ol>
      {rows.length > max ? (
        <Link to="/schedule" className="ml-9 inline-block text-xs text-primary underline-offset-4 hover:underline">
          {t('dashboard.sig.more', { count: rows.length - max })}
        </Link>
      ) : null}
    </div>
  )
}

/** Today as a timeline: who is in the chair now, what is coming, and what is done. Cancelled ones are set aside. */
export function TodayTimeline({ appointments, personal = false }: { appointments: Appointment[]; personal?: boolean }) {
  const { t } = useTranslation()
  if (appointments.length === 0) return <EmptyToday personal={personal} />
  const live = appointments.filter((a) => a.status !== 'CANCELLED' && a.status !== 'NO_SHOW')
  const byTime = (a: Appointment, b: Appointment) => a.starts_at.localeCompare(b.starts_at)
  const inService = live.filter((a) => a.status === 'IN_PROGRESS').sort(byTime)
  const upcoming = live.filter((a) => a.status === 'PENDING' || a.status === 'CONFIRMED').sort(byTime)
  const done = live.filter((a) => a.status === 'COMPLETED').sort(byTime)
  const setAside = appointments.length - live.length
  if (live.length === 0) return <EmptyToday personal={personal} />
  return (
    <div className="space-y-5">
      <Group label={t('dashboard.sig.inService')} rows={inService} tone="live" max={4} />
      <Group label={t('dashboard.sig.upcoming')} rows={upcoming} tone="next" max={5} />
      <Group label={t('dashboard.sig.done')} rows={done} tone="done" max={3} />
      {setAside > 0 ? (
        <p className="text-xs text-muted-foreground">{t('dashboard.sig.setAside', { count: setAside })}</p>
      ) : null}
    </div>
  )
}

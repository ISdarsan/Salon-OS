import { ArrowUpRight, CircleCheck, LayoutDashboard } from 'lucide-react'
import type { ReactNode } from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { Hero } from '@/components/dashboard/Hero'
import { CollectionMeter, RevenueTrend } from '@/components/dashboard/Money'
import { BranchLedger, PersonalPanel, TeamList } from '@/components/dashboard/Panels'
import { Section } from '@/components/dashboard/Section'
import { TodayTimeline } from '@/components/dashboard/Today'
import { useAlerts } from '@/features/dashboard/useAlerts'
import { useDashboardData } from '@/features/dashboard/useDashboardData'
import { useGreeting } from '@/features/dashboard/useGreeting'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import type { ResourceState } from '@/hooks/useResource'
import { useVisibleNav } from '@/hooks/useVisibleNav'
import type { RoleKey } from '@/lib/permissions'
import { cn } from '@/lib/utils'

const QUICK = ['pos', 'walk-ins', 'schedule', 'bookings', 'my-day', 'attendance', 'reports'] as const

function Panel({
  title,
  action,
  children,
  className,
  order = 0,
}: {
  title: string
  action?: ReactNode
  children: ReactNode
  className?: string
  /** Position in the entrance sequence: later panels arrive a beat after earlier ones. */
  order?: number
}) {
  return (
    <section
      className={cn('reveal min-w-0 rounded-2xl border bg-card p-5 shadow-card', className)}
      style={{ ['--i' as string]: order }}
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold tracking-tight">
          <span aria-hidden="true" className="h-4 w-1 rounded-full bg-[var(--copper)]" />
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  )
}

/**
 * The landing page. A charcoal hero gives the day its focal point (greeting, a one-line read of the day, actions and
 * vitals); below it come today's timeline, the team, money and branches. Every section appears only for someone who may
 * see its data, and every figure is real. Nothing is drawn for data that is missing.
 */
export function Dashboard({ role }: { role: RoleKey }) {
  const { t, i18n } = useTranslation()
  const data = useDashboardData()
  const alerts = useAlerts(data)
  const greeting = useGreeting()
  const { current } = useOrganization()
  const { selectedBranch } = useBranch()
  const nav = useVisibleNav().flatMap((group) => group.items)
  const quick = QUICK.flatMap((id) => nav.filter((item) => item.id === id)).slice(0, 4)
  const language = i18n.language
  const [now] = useState(() => new Date())
  const dateLine = new Intl.DateTimeFormat(language === 'ml' ? 'ml-IN' : 'en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
  }).format(now)

  // The team panel reads two sources (attendance and today's bookings); each is used only where it is permitted.
  const team: ResourceState<true> = {
    data: true,
    loading: (data.canAttendance && data.attendance.loading) || (data.canSchedule && data.todays.loading),
    error: (data.canAttendance ? data.attendance.error : null) ?? (data.canSchedule ? data.todays.error : null),
    reload: () => {
      data.attendance.reload()
      data.todays.reload()
    },
  }
  const pending = data.pendingBookings.data ?? 0
  const actions = [
    ...(pending > 0
      ? [{ key: 'pending', text: t('dashboard.sig.pendingBookings', { count: pending }), to: '/bookings' }]
      : []),
    ...alerts,
  ]
  const actionSources = [
    [data.canPending, data.pendingBookings],
    [data.canOps, data.appointmentsReport],
    [data.canInventory, data.inventory],
  ] as const
  const actionsReady = actionSources.every(([enabled, source]) => !enabled || !source.loading)
  const actionsFailed = actionSources.some(([enabled, source]) => enabled && source.error)
  const hasActionSource = actionSources.some(([enabled]) => enabled)
  const retryActions = () =>
    actionSources.forEach(([enabled, source]) => {
      if (enabled && source.error) source.reload()
    })

  const showToday = data.canSchedule || data.canOwnDay
  const showTeam = data.canAttendance || data.canSchedule || (data.personal && !data.canAttendance)
  const showMoney = data.canFinance
  const hasSections = showToday || showTeam || showMoney || hasActionSource
  const calendar = nav.find((item) => item.id === 'schedule')

  return (
    <section className="space-y-4 md:space-y-5">
      <Hero
        data={data}
        greeting={greeting}
        dateLine={dateLine}
        scope={`${current?.name ?? ''} · ${selectedBranch?.name ?? t('portal.scopeAllBranches')}`}
        workspace={t('portal.title', { role: t(`roles.${role}`) })}
        quick={quick}
      />

      {hasActionSource && actionsReady ? (
        <div className="reveal space-y-2" style={{ ['--i' as string]: 1 }}>
          {actions.length > 0 ? (
            <ul aria-label={t('dashboard.sig.needsAction')} className="flex flex-wrap gap-2">
              {actions.map((action) => (
                <li key={action.key}>
                  <Link
                    to={action.to}
                    className="press lift inline-flex min-h-10 items-center gap-2 rounded-full border border-[var(--copper)]/45 bg-[var(--copper)]/10 py-1 pr-3.5 pl-3.5 text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  >
                    <span aria-hidden="true" className="size-2 rounded-full bg-[var(--copper)]" />
                    {action.text}
                    <ArrowUpRight className="size-3.5 text-muted-foreground" aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          ) : actionsFailed ? null : (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <CircleCheck className="size-4 text-primary" aria-hidden="true" />
              {t('dashboard.sig.nothingToAction')}
            </p>
          )}
          {actionsFailed ? (
            <p role="status" className="text-sm text-muted-foreground">
              {t('dashboard.sig.actionsUnavailable')}{' '}
              <button
                type="button"
                onClick={retryActions}
                className="min-h-0 text-primary underline underline-offset-4"
              >
                {t('common.retry')}
              </button>
            </p>
          ) : null}
        </div>
      ) : null}

      {showToday || showTeam ? (
        <div className="grid grid-cols-1 gap-4 md:gap-5 xl:grid-cols-12">
          {showToday ? (
            <Panel
              order={2}
              title={data.personal ? t('dashboard.sig.yourDay') : t('dashboard.sig.today')}
              className={showTeam ? 'xl:col-span-7' : 'xl:col-span-12'}
              action={
                <span className="flex items-center gap-4 text-xs text-muted-foreground">
                  {data.todays.data ? (
                    <span className="tabular-nums">
                      {t('dashboard.sig.appointmentsCount', { count: data.todays.data.length })}
                    </span>
                  ) : null}
                  {calendar ? (
                    <Link to={calendar.to} className="font-medium text-primary underline-offset-4 hover:underline">
                      {t('dashboard.sig.openCalendar')}
                    </Link>
                  ) : null}
                </span>
              }
            >
              <Section resource={data.todays}>
                {(items) => <TodayTimeline appointments={items} personal={data.personal} />}
              </Section>
            </Panel>
          ) : null}

          {showTeam ? (
            <Panel
              order={3}
              title={data.personal && !data.canAttendance ? t('dashboard.sig.yourShift') : t('dashboard.sig.team')}
              className={showToday ? 'xl:col-span-5' : 'xl:col-span-12'}
            >
              {data.personal && !data.canAttendance ? (
                <PersonalPanel shift={data.ownShift} appointments={data.todays.data ?? []} canPunch={data.canPunch} />
              ) : (
                <Section resource={team}>
                  {() => (
                    <div className="space-y-3">
                      {data.today.data ? (
                        <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                          <p><strong>{data.today.data.counts.scheduled}</strong> {t('dashboard.todayScheduled')}</p>
                          <p><strong>{data.today.data.counts.present}</strong> {t('dashboard.todayPresent')}</p>
                          <p><strong>{data.today.data.counts.approved_leave}</strong> {t('dashboard.todayLeave')}</p>
                          <p><strong>{data.today.data.counts.not_marked_yet}</strong> {t('dashboard.todayNotMarked')}</p>
                        </div>
                      ) : null}
                      {data.today.data?.people?.length ? (
                        <ul className="space-y-1 text-sm">
                          {data.today.data.people.map((person) => (
                            <li key={`${person.branch_id}-${person.staff_id}`} className="flex justify-between gap-2">
                              <span>{person.name}</span>
                              <span className="text-muted-foreground">
                                {person.state === 'present'
                                  ? t('dashboard.todayState.present')
                                  : person.state === 'approved_leave'
                                    ? t('dashboard.todayState.approved_leave')
                                    : t('dashboard.todayState.not_marked_yet')}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <TeamList
                          attendance={data.attendance.data ?? []}
                          appointments={data.todays.data ?? []}
                          showPresence={data.canAttendance}
                          showWorkload={data.canSchedule}
                        />
                      )}
                    </div>
                  )}
                </Section>
              )}
            </Panel>
          ) : null}
        </div>
      ) : null}

      {showMoney ? (
        <div className="grid grid-cols-1 gap-4 md:gap-5 xl:grid-cols-12">
          <Panel order={4} title={t('dashboard.sig.collection')} className="xl:col-span-7">
            <Section resource={data.finance} rows={2}>
              {(result) => <CollectionMeter result={result} />}
            </Section>
            <div className="mt-5 border-t pt-4">
              <Section resource={data.trend} rows={2}>
                {(points) => <RevenueTrend points={points} />}
              </Section>
            </div>
          </Panel>
          <Panel order={5} title={t('dashboard.sig.branches')} className="xl:col-span-5">
            <Section resource={data.finance}>{(result) => <BranchLedger result={result} />}</Section>
          </Panel>
        </div>
      ) : null}

      {!hasSections && quick.length === 0 ? (
        <EmptyState icon={LayoutDashboard} title={t('portal.emptyTitle')} description={t('portal.emptyDescription')} />
      ) : null}

      {!hasSections && quick.length > 0 ? (
        <section aria-label={t('dashboard.sig.shortcuts')} className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {quick.map((item, index) => (
            <Link
              key={item.id}
              to={item.to}
              className="reveal press lift flex items-center gap-3 rounded-2xl border bg-card p-4 font-medium shadow-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              style={{ ['--i' as string]: index + 2 }}
            >
              <span className="grid size-10 place-items-center rounded-xl bg-accent text-accent-foreground">
                <item.icon className="size-5" aria-hidden="true" />
              </span>
              {t(item.labelKey)}
            </Link>
          ))}
        </section>
      ) : null}
    </section>
  )
}

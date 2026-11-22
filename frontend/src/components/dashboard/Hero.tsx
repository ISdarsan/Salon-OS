import { ArrowUpRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatChange, geometry } from '@/components/reports/format'
import { AnimatedValue } from '@/components/ui/animated-value'
import { Ring } from '@/components/ui/ring'
import { Skeleton } from '@/components/ui/skeleton'
import { daySummary, ON_DARK } from '@/components/dashboard/stats'
import { metricOf, type useDashboardData } from '@/features/dashboard/useDashboardData'
import type { NavItem } from '@/config/navigation'
import { cn } from '@/lib/utils'

type Data = ReturnType<typeof useDashboardData>

/** One vital sign: a ring with its exact figure inside and a plain-language label beneath. */
function Vital({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 text-center">
      {children}
      <p className="max-w-[7.5rem] text-xs leading-snug text-muted-foreground">{label}</p>
    </div>
  )
}

/**
 * The focal point of the dashboard. A charcoal panel with the greeting, a one-line read of the day, the few actions
 * worth a tap, and up to three vitals: how far through the day, how much is collected, and net revenue. Every figure is
 * real; a vital whose data is not available is simply not drawn.
 */
export function Hero({
  data,
  greeting,
  dateLine,
  scope,
  workspace,
  quick,
}: {
  data: Data
  greeting: string
  dateLine: string
  scope: string
  workspace: string
  quick: NavItem[]
}) {
  const { t, i18n } = useTranslation()
  const language = i18n.language
  const showDay = data.canSchedule || data.canOwnDay
  const showMoney = data.canFinance
  const day = data.todays.data ? daySummary(data.todays.data) : null
  const net = metricOf(data.finance.data, 'net_revenue_ex_gst')
  const collected = metricOf(data.finance.data, 'collected')
  const outstanding = metricOf(data.finance.data, 'outstanding')
  const c = collected?.value == null ? null : geometry(collected.value)
  const o = outstanding?.value == null ? null : geometry(outstanding.value)
  const billed = c === null || o === null ? null : c + o
  const share = billed === null || billed <= 0 ? null : c! / billed
  const change = formatChange(net?.change ?? null)

  const stateLine =
    !showDay || !day
      ? null
      : day.total === 0
        ? t('dashboard.sig.stateNone')
        : [
            t('dashboard.sig.stateDone', { done: day.done, count: day.total }),
            day.inService > 0 ? t('dashboard.sig.stateLive', { count: day.inService }) : null,
          ]
            .filter(Boolean)
            .join(' · ')

  const [primary, ...others] = quick
  const hasVitals = showDay || showMoney

  return (
    <section
      className={cn(
        'reveal relative overflow-hidden rounded-3xl bg-sidebar p-5 text-sidebar-foreground shadow-raised md:p-8',
        ON_DARK,
      )}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-44 -right-44 size-[28rem] rounded-full border border-sidebar-primary/20"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-28 -right-28 size-[19rem] rounded-full border border-sidebar-primary/12"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 -left-16 size-72 rounded-full bg-sidebar-primary/10 blur-3xl"
      />

      <div
        className={cn(
          'relative grid gap-7',
          hasVitals && 'lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-center',
        )}
      >
        <div className="space-y-4">
          <p className="text-xs font-medium tracking-[0.14em] text-muted-foreground uppercase">
            {dateLine} · {scope}
          </p>
          <h1 className="hero-title text-4xl leading-[1.05] text-sidebar-accent-foreground md:text-5xl">
            {greeting}
            <span className="sr-only"> · {workspace}</span>
          </h1>
          {stateLine ? <p className="max-w-md text-base text-muted-foreground">{stateLine}</p> : null}
          {primary ? (
            <nav aria-label={t('dashboard.quick')} className="flex flex-wrap gap-2 pt-1">
              <Link
                to={primary.to}
                className="press lift inline-flex min-h-11 items-center gap-2 rounded-xl bg-sidebar-primary px-4 text-sm font-semibold text-sidebar-primary-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none"
              >
                <primary.icon className="size-4" aria-hidden="true" />
                {t(primary.labelKey)}
                <ArrowUpRight className="size-3.5 opacity-70" aria-hidden="true" />
              </Link>
              {others.map((item) => (
                <Link
                  key={item.id}
                  to={item.to}
                  className="press inline-flex min-h-11 items-center gap-2 rounded-xl bg-sidebar-accent/80 px-3.5 text-sm font-medium text-sidebar-accent-foreground transition-colors hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none"
                >
                  <item.icon className="size-4 text-sidebar-primary" aria-hidden="true" />
                  {t(item.labelKey)}
                </Link>
              ))}
            </nav>
          ) : null}
        </div>

        {hasVitals ? (
          <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:gap-x-4">
            {showDay ? (
              <Vital label={t('dashboard.sig.vitalDay')}>
                {data.todays.loading ? (
                  <Skeleton className="size-24 rounded-full" />
                ) : (
                  <Ring
                    progress={day?.progress ?? null}
                    tone="copper"
                    label={
                      day
                        ? t('dashboard.sig.stateDone', { done: day.done, count: day.total })
                        : t('dashboard.loadFailed')
                    }
                  >
                    <p className="text-xl leading-none font-semibold tabular-nums">
                      {day ? `${day.done}/${day.total}` : '—'}
                    </p>
                  </Ring>
                )}
              </Vital>
            ) : null}
            {showMoney ? (
              <Vital label={t('dashboard.sig.vitalCollected')}>
                {data.finance.loading ? (
                  <Skeleton className="size-24 rounded-full" />
                ) : (
                  <Ring
                    progress={share}
                    label={`${t('dashboard.sig.vitalCollected')}: ${share === null ? '—' : `${Math.round(share * 100)}%`}`}
                  >
                    <p className="text-xl leading-none font-semibold tabular-nums">
                      {share === null ? '—' : `${Math.round(share * 100)}%`}
                    </p>
                  </Ring>
                )}
              </Vital>
            ) : null}
            {showMoney ? (
              <div className="col-span-2 flex flex-col justify-center gap-1 text-center sm:col-span-1 sm:text-left">
                <p className="text-xs leading-snug text-muted-foreground">{t('dashboard.sig.vitalNet')}</p>
                {data.finance.loading ? (
                  <Skeleton className="mx-auto h-9 w-36 sm:mx-0" />
                ) : (
                  <AnimatedValue
                    value={net?.value}
                    kind="money"
                    language={language}
                    className="text-2xl font-semibold tracking-tight text-sidebar-accent-foreground tabular-nums md:text-3xl"
                  />
                )}
                <p className="text-xs text-muted-foreground">
                  {t('dashboard.netRevenueNote')}
                  {change ? (
                    <>
                      {' · '}
                      <span className="font-medium text-sidebar-primary">
                        <span aria-hidden="true">{change.arrow} </span>
                        {change.text}
                      </span>
                    </>
                  ) : null}
                </p>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  )
}

import { CalendarCheck, CalendarPlus, History, Home, MessageSquareWarning, Scissors, UserRound } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink, Outlet } from 'react-router-dom'
import { LanguageSwitcher } from '@/components/navigation/LanguageSwitcher'
import { NotificationsMenu } from '@/components/navigation/NotificationsMenu'
import { Button } from '@/components/ui/button'
import { APP_NAME } from '@/config/app'
import { useAuth } from '@/features/auth/useAuth'
import { useOrganization } from '@/features/organization/useOrganization'
import { ON_DARK } from '@/components/dashboard/stats'
import { cn } from '@/lib/utils'

const TABS = [
  { to: '/customer', key: 'home', icon: Home, end: true },
  { to: '/customer/book', key: 'book', icon: CalendarPlus, end: false },
  { to: '/customer/appointments', key: 'appointments', icon: CalendarCheck, end: false },
  { to: '/customer/history', key: 'history', icon: History, end: false },
  { to: '/customer/feedback', key: 'feedback', icon: MessageSquareWarning, end: false },
  { to: '/customer/profile', key: 'profile', icon: UserRound, end: false },
] as const

/**
 * The customer's own, deliberately light shell: no staff navigation, no branch switcher, no admin chrome.
 * Mobile-first: a thumb-reach tab bar at the bottom on phones, the same tabs along the top from tablet width.
 */
export function CustomerLayout() {
  const { t } = useTranslation()
  const { signOut } = useAuth()
  const { current } = useOrganization()

  const tabClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      'press flex min-h-12 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-1 py-1 text-[0.7rem] font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none md:flex-none md:flex-row md:gap-1.5 md:px-2 md:text-[0.8rem] lg:gap-2 lg:px-3.5 lg:text-sm',
      isActive
        ? 'bg-sidebar-accent text-sidebar-primary'
        : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground',
    )

  return (
    <div className="min-h-svh bg-background">
      <a
        href="#portal-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2"
      >
        {t('common.skipToContent')}
      </a>
      <header className={cn('sticky top-0 z-30 bg-sidebar text-sidebar-foreground shadow-raised', ON_DARK)}>
        <div className="mx-auto flex h-14 max-w-5xl items-center gap-3 px-4">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-sidebar-primary text-sidebar-primary-foreground">
              <Scissors className="size-4" aria-hidden="true" />
            </span>
            <p className="hero-title truncate text-xl text-sidebar-accent-foreground">{current?.name ?? APP_NAME}</p>
          </div>
          <LanguageSwitcher />
          <NotificationsMenu />
          <Button variant="ghost" size="sm" onClick={() => void signOut()}>
            {t('common.signOut')}
          </Button>
        </div>
        <nav aria-label={t('cportal.nav.label')} className="mx-auto hidden max-w-5xl gap-1 px-4 pb-2 md:flex">
          {TABS.map((tab) => (
            <NavLink key={tab.to} to={tab.to} end={tab.end} className={tabClass}>
              <tab.icon className="size-4" aria-hidden="true" />
              {t(`cportal.nav.${tab.key}`)}
            </NavLink>
          ))}
        </nav>
      </header>

      <main id="portal-content" className="mx-auto max-w-5xl px-4 pt-5 pb-28 md:pb-10">
        <Outlet />
      </main>

      <nav
        aria-label={t('cportal.nav.label')}
        className={cn(
          'fixed inset-x-0 bottom-0 z-30 flex gap-1 bg-sidebar px-2 pt-1.5 pb-[max(0.375rem,env(safe-area-inset-bottom))] text-sidebar-foreground shadow-raised md:hidden',
          ON_DARK,
        )}
      >
        {TABS.map((tab) => (
          <NavLink key={tab.to} to={tab.to} end={tab.end} className={tabClass}>
            <tab.icon className="size-5" aria-hidden="true" />
            {t(`cportal.nav.${tab.key}`)}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}

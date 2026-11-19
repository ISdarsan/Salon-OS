import { CalendarCheck, CalendarPlus, History, Home, MessageSquareWarning, UserRound } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink, Outlet } from 'react-router-dom'
import { LanguageSwitcher } from '@/components/navigation/LanguageSwitcher'
import { NotificationsMenu } from '@/components/navigation/NotificationsMenu'
import { Button } from '@/components/ui/button'
import { APP_NAME } from '@/config/app'
import { useAuth } from '@/features/auth/useAuth'
import { useOrganization } from '@/features/organization/useOrganization'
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
      'flex min-h-12 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg px-2 py-1 text-xs font-medium text-muted-foreground transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none md:flex-none md:flex-row md:gap-2 md:px-3 md:text-sm',
      isActive ? 'bg-primary/10 text-primary' : 'hover:bg-muted hover:text-foreground',
    )

  return (
    <div className="min-h-svh bg-background">
      <a
        href="#portal-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2"
      >
        {t('common.skipToContent')}
      </a>
      <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-5xl items-center gap-3 px-4">
          <div className="min-w-0 flex-1">
            <p className="truncate text-base font-semibold tracking-tight">{current?.name ?? APP_NAME}</p>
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
        className="fixed inset-x-0 bottom-0 z-30 flex gap-1 border-t bg-background/95 px-2 py-1.5 backdrop-blur md:hidden"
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

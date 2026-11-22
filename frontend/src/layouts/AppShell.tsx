import {
  BarChart3,
  Boxes,
  KeyRound,
  LayoutDashboard,
  Menu,
  Receipt,
  Scissors,
  Star,
  Store,
  UserRound,
  Wallet,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { BranchSwitcher } from '@/components/navigation/BranchSwitcher'
import { Breadcrumbs } from '@/components/navigation/Breadcrumbs'
import { NotificationsMenu } from '@/components/navigation/NotificationsMenu'
import { Sidebar } from '@/components/navigation/Sidebar'
import { SignatureDock } from '@/components/navigation/SignatureDock'
import { UserMenu } from '@/components/navigation/UserMenu'
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { APP_NAME } from '@/config/app'
import type { NavGroupKey, NavItem } from '@/config/navigation'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { useVisibleNav } from '@/hooks/useVisibleNav'
import { cn } from '@/lib/utils'

const GROUP_ICON: Record<NavGroupKey, LucideIcon> = {
  home: LayoutDashboard,
  mine: UserRound,
  salon: Store,
  sales: Receipt,
  inventory: Boxes,
  finance: Wallet,
  care: Star,
  insights: BarChart3,
  admin: KeyRound,
}

/** Re-colours the controls that sit on the dark chassis (branch, notifications, account) and the breadcrumb trail. */
const ON_CHASSIS =
  '[--background:var(--sidebar-accent)] [--foreground:var(--sidebar-accent-foreground)] [--muted:var(--sidebar-accent)] [--muted-foreground:oklch(0.74_0.016_85)] [--border:var(--sidebar-border)] [--input:var(--sidebar-border)]'

function Emblem() {
  return (
    <span className="grid size-10 place-items-center rounded-full bg-sidebar-primary text-sidebar-primary-foreground shadow-[0_0_0_4px_oklch(0.74_0.125_56/0.14)]">
      <Scissors className="size-[1.15rem]" aria-hidden="true" />
    </span>
  )
}

const railButton =
  'press group/rail relative grid size-11 min-h-0 place-items-center rounded-xl text-sidebar-foreground/70 transition-colors duration-200 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none'

/** The active marker grows out of the centre instead of popping in. */
const railMarker =
  'before:absolute before:top-2.5 before:-left-2 before:h-6 before:w-1 before:origin-center before:scale-y-0 before:rounded-full before:bg-sidebar-primary before:transition-transform before:duration-300 before:ease-[var(--ease-premium)] before:content-[""]'

/** A label that appears beside a rail icon on hover or keyboard focus. Decorative: the button carries the real name. */
function RailTip({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute top-1/2 left-full z-40 ml-3 -translate-y-1/2 translate-x-1 rounded-lg bg-popover px-2.5 py-1.5 text-xs font-medium whitespace-nowrap text-popover-foreground opacity-0 shadow-raised transition duration-150 group-hover/rail:translate-x-0 group-hover/rail:opacity-100 group-focus-visible/rail:translate-x-0 group-focus-visible/rail:opacity-100 group-aria-expanded/rail:hidden"
    >
      {children}
    </span>
  )
}

/**
 * One navigation group. The flyout is a real list of links that stays in the page while closed and is hidden with
 * `visibility`, so assistive technology sees links only when it is open and keyboard focus cannot reach a closed one.
 */
function RailGroup({
  label,
  icon: Icon,
  items,
  active,
  open,
  onToggle,
  onClose,
  isHere,
}: {
  label: string
  icon: LucideIcon
  items: NavItem[]
  active: boolean
  open: boolean
  onToggle: () => void
  onClose: () => void
  isHere: (to: string) => boolean
}) {
  const { t } = useTranslation()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState({ top: 8, left: 80 })
  const panelId = useId()

  // Place the flyout beside its icon, then nudge it so a tall list always fits on screen.
  useLayoutEffect(() => {
    if (!open || !triggerRef.current || !panelRef.current) return
    const trigger = triggerRef.current.getBoundingClientRect()
    const height = panelRef.current.offsetHeight
    const top = Math.max(8, Math.min(trigger.top - 6, window.innerHeight - height - 8))
    setPosition({ top, left: trigger.right + 12 })
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose()
        triggerRef.current?.focus()
      }
    }
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node
      if (!panelRef.current?.contains(target) && !triggerRef.current?.contains(target)) onClose()
    }
    window.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointer)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onPointer)
    }
  }, [open, onClose])

  return (
    <li className="relative">
      <button
        ref={triggerRef}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={onToggle}
        className={cn(
          railButton,
          railMarker,
          (open || active) && 'bg-sidebar-accent text-sidebar-primary',
          active && 'before:scale-y-100',
        )}
      >
        <Icon className="size-5 transition-transform duration-200 group-hover/rail:scale-110" aria-hidden="true" />
        <RailTip>{label}</RailTip>
      </button>
      <div
        id={panelId}
        ref={panelRef}
        role="group"
        aria-label={label}
        style={{ top: position.top, left: position.left }}
        className={cn(
          'fixed z-50 max-h-[calc(100svh-1rem)] w-64 origin-left overflow-y-auto rounded-2xl bg-popover p-1.5 text-popover-foreground shadow-overlay ring-1 ring-foreground/10 transition-[opacity,transform,visibility] duration-200 ease-[var(--ease-premium)]',
          open ? 'visible translate-x-0 scale-100 opacity-100' : 'invisible -translate-x-2 scale-95 opacity-0',
        )}
      >
        <p className="px-2.5 pt-1.5 pb-1 text-[0.68rem] font-semibold tracking-[0.1em] text-muted-foreground uppercase">
          {label}
        </p>
        <ul>
          {items.map((item, index) => (
            <li key={item.id}>
              <NavLink
                to={item.to}
                end
                onClick={onClose}
                style={{ transitionDelay: open ? `${index * 14}ms` : '0ms' }}
                className={cn(
                  'flex items-center gap-3 rounded-lg px-2.5 py-2 text-sm transition-all duration-200 hover:bg-accent hover:text-accent-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
                  open ? 'translate-x-0 opacity-100' : '-translate-x-1 opacity-0',
                  isHere(item.to) && 'bg-accent font-medium text-accent-foreground',
                )}
              >
                <item.icon className="size-4 text-muted-foreground" aria-hidden="true" />
                {t(item.labelKey)}
              </NavLink>
            </li>
          ))}
        </ul>
      </div>
    </li>
  )
}

/**
 * A charcoal chassis (icon rail and context bar) holds the ivory working sheet. The rail opens one flyout per
 * navigation group, so even the Owner's long list stays two clicks away without a wall of links.
 */
export function AppShell() {
  const { t } = useTranslation()
  const location = useLocation()
  const groups = useVisibleNav()
  const [menuOpen, setMenuOpen] = useState(false)
  // The open flyout belongs to the page it was opened on, so following any link closes it without an effect.
  const [flyout, setFlyout] = useState<{ group: NavGroupKey; path: string } | null>(null)
  const openGroup = flyout && flyout.path === location.pathname ? flyout.group : null
  const isPhone = useMediaQuery('(max-width: 767px)')
  const closeFlyout = () => setFlyout(null)

  const isHere = (to: string) => location.pathname === to || (to !== '/' && location.pathname.startsWith(`${to}/`))

  return (
    <div className="min-h-svh bg-sidebar text-sidebar-foreground md:grid md:grid-cols-[4.75rem_minmax(0,1fr)] md:grid-rows-[3.5rem_minmax(0,1fr)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-background focus:px-3 focus:py-2 focus:text-foreground focus:ring-2 focus:ring-ring"
      >
        {t('common.skipToContent')}
      </a>

      <aside className="hidden md:sticky md:top-0 md:z-40 md:row-span-2 md:flex md:h-svh md:flex-col md:items-center md:gap-1 md:py-3">
        <div className="mb-3" title={APP_NAME}>
          <Emblem />
          <span className="sr-only">{APP_NAME}</span>
        </div>
        <nav aria-label={t('common.mainNavigation')}>
          <ul className="flex flex-col items-center gap-1.5">
            {groups.map(({ group, items }, index) => {
              const Icon = GROUP_ICON[group]
              const active = items.some((item) => isHere(item.to))
              const label = t(`nav.groups.${group}`)
              const first = items[0]
              if ((group === 'home' || items.length === 1) && first) {
                return (
                  <li key={group} className="reveal" style={{ ['--i' as string]: index }}>
                    <NavLink
                      to={first.to}
                      end
                      aria-label={t(first.labelKey)}
                      className={cn(
                        railButton,
                        railMarker,
                        active && 'bg-sidebar-accent text-sidebar-primary before:scale-y-100',
                      )}
                    >
                      <Icon
                        className="size-5 transition-transform duration-200 group-hover/rail:scale-110"
                        aria-hidden="true"
                      />
                      <RailTip>{t(first.labelKey)}</RailTip>
                    </NavLink>
                  </li>
                )
              }
              return (
                <RailGroup
                  key={group}
                  label={label}
                  icon={Icon}
                  items={items}
                  active={active}
                  open={openGroup === group}
                  onToggle={() => setFlyout(openGroup === group ? null : { group, path: location.pathname })}
                  onClose={closeFlyout}
                  isHere={isHere}
                />
              )
            })}
          </ul>
        </nav>
      </aside>

      <header className="sticky top-0 z-30 flex h-14 items-center gap-3 bg-sidebar px-4 md:col-start-2 md:px-2">
        <button
          type="button"
          className="press -ml-2 grid size-10 min-h-0 place-items-center rounded-lg text-sidebar-foreground hover:bg-sidebar-accent md:hidden"
          aria-label={t('common.openMenu')}
          onClick={() => setMenuOpen(true)}
        >
          <Menu className="size-5" aria-hidden="true" />
        </button>
        <span className="md:hidden">
          <Emblem />
        </span>
        <div className={cn('hidden min-w-0 flex-1 md:block', ON_CHASSIS)}>
          <Breadcrumbs />
        </div>
        <div className={cn('ml-auto flex items-center gap-2 md:ml-0', ON_CHASSIS)}>
          <BranchSwitcher />
          <NotificationsMenu />
          <UserMenu />
        </div>
      </header>

      <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
        <SheetContent side="left" className="w-72 border-sidebar-border bg-sidebar p-0">
          <SheetTitle className="sr-only">{APP_NAME}</SheetTitle>
          <Sidebar onNavigate={() => setMenuOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="md:col-start-2 md:row-start-2 md:pr-3 md:pb-3">
        <main
          id="main-content"
          tabIndex={-1}
          className="min-h-[calc(100svh-3.5rem)] rounded-t-3xl bg-background px-4 pt-5 pb-36 text-foreground shadow-[inset_0_1px_0_oklch(1_0_0/0.7)] outline-none md:min-h-[calc(100svh-4.25rem)] md:rounded-2xl md:px-6 md:pt-6 md:pb-8"
        >
          <div key={location.pathname} className="page-enter mx-auto w-full max-w-[96rem]">
            <Outlet />
          </div>
        </main>
      </div>

      {isPhone ? <SignatureDock onMore={() => setMenuOpen(true)} /> : null}
    </div>
  )
}

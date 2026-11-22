import { PanelLeftClose, PanelLeftOpen, Scissors } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { OrganizationSwitcher } from '@/components/navigation/OrganizationSwitcher'
import { APP_NAME } from '@/config/app'
import { useVisibleNav } from '@/hooks/useVisibleNav'
import { cn } from '@/lib/utils'

interface SidebarProps {
  /** Called after a link is followed (used to close the mobile drawer). */
  onNavigate?: () => void
  /** Icon-only rail (desktop). */
  collapsed?: boolean
  /** Present on desktop only: toggles the rail. */
  onToggleCollapsed?: () => void
}

export function BrandMark({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <div className="flex items-center gap-2.5 px-1 pt-1">
      <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground shadow-xs">
        <Scissors className="size-4" aria-hidden="true" />
      </span>
      <span
        className={cn(
          'font-heading text-xl font-semibold tracking-tight text-sidebar-accent-foreground',
          collapsed && 'sr-only',
        )}
      >
        {APP_NAME}
      </span>
    </div>
  )
}

export function Sidebar({ onNavigate, collapsed = false, onToggleCollapsed }: SidebarProps) {
  const { t } = useTranslation()
  const groups = useVisibleNav()

  return (
    <div className="flex h-full flex-col gap-4 bg-sidebar p-3 text-sidebar-foreground">
      <BrandMark collapsed={collapsed} />
      {collapsed ? null : (
        <div className="[&_*]:border-sidebar-border [&>div]:bg-sidebar-accent/60 [&>div]:text-sidebar-foreground [&_.text-muted-foreground]:text-sidebar-foreground/60">
          <OrganizationSwitcher />
        </div>
      )}
      <nav aria-label={t('common.mainNavigation')} className="-mx-1 min-h-0 flex-1 overflow-y-auto px-1 pb-2">
        {groups.map(({ group, items }) => (
          <section key={group} className="mb-4 last:mb-0">
            {group === 'home' ? null : (
              <p
                id={`nav-group-${group}`}
                className={cn(
                  'mb-1 px-3 font-sans text-[0.68rem] font-semibold tracking-[0.08em] text-sidebar-foreground/50 uppercase',
                  collapsed && 'sr-only',
                )}
              >
                {t(`nav.groups.${group}`)}
              </p>
            )}
            <ul className="space-y-0.5" aria-labelledby={group === 'home' ? undefined : `nav-group-${group}`}>
              {items.map((item) => {
                const label = t(item.labelKey)
                return (
                  <li key={item.id}>
                    <NavLink
                      to={item.to}
                      end
                      onClick={onNavigate}
                      title={collapsed ? label : undefined}
                      className={({ isActive }) =>
                        cn(
                          'group/nav relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-sidebar-foreground/75 transition-colors duration-150 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none',
                          collapsed && 'justify-center px-0',
                          isActive &&
                            'bg-sidebar-accent text-sidebar-accent-foreground before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-sidebar-primary',
                        )
                      }
                    >
                      <item.icon className="size-4 shrink-0" aria-hidden="true" />
                      <span className={cn('truncate', collapsed && 'sr-only')}>{label}</span>
                    </NavLink>
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
      </nav>
      {onToggleCollapsed ? (
        <button
          type="button"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? t('nav.expand') : t('nav.collapse')}
          aria-expanded={!collapsed}
          className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-sidebar-foreground/60 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none"
        >
          {collapsed ? (
            <PanelLeftOpen className="mx-auto size-4" aria-hidden="true" />
          ) : (
            <>
              <PanelLeftClose className="size-4" aria-hidden="true" />
              <span>{t('nav.collapse')}</span>
            </>
          )}
        </button>
      ) : null}
    </div>
  )
}

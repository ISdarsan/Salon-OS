import { NavLink } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { OrganizationSwitcher } from '@/components/navigation/OrganizationSwitcher'
import { APP_NAME } from '@/config/app'
import { NAV_ITEMS } from '@/config/navigation'
import { usePermissions } from '@/features/permissions/usePermissions'
import { cn } from '@/lib/utils'

interface SidebarProps {
  /** Called after a link is followed (used to close the mobile drawer). */
  onNavigate?: () => void
}

export function Sidebar({ onNavigate }: SidebarProps) {
  const { t } = useTranslation()
  const permissions = usePermissions()

  const items = NAV_ITEMS.filter(
    (item) =>
      (item.roles === undefined || permissions.hasAnyRole(item.roles)) &&
      (item.permission === undefined || permissions.canAnywhere(item.permission)) &&
      (item.anyPermission === undefined || item.anyPermission.some((p) => permissions.canAnywhere(p))),
  )

  return (
    <div className="flex h-full flex-col gap-4 p-4">
      <div className="px-2 pt-1 text-lg font-semibold tracking-tight">{APP_NAME}</div>
      <OrganizationSwitcher />
      <nav aria-label={t('common.mainNavigation')} className="min-h-0 flex-1 overflow-y-auto">
        <ul className="space-y-1">
          {items.map((item) => (
            <li key={item.id}>
              <NavLink
                to={item.to}
                end
                onClick={onNavigate}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
                    isActive && 'bg-muted text-foreground',
                  )
                }
              >
                <item.icon className="size-4 shrink-0" aria-hidden="true" />
                <span>{t(item.labelKey)}</span>
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  )
}

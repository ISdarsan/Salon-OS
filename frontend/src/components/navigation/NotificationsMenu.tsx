import { Bell } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { notificationApi } from '@/services/phase4Service'

/** In-app notifications for the signed-in person (no external messages are sent). */
export function NotificationsMenu() {
  const { t } = useTranslation()
  const { current } = useOrganization()
  const permissions = usePermissions()
  const enabled = !!current && permissions.canAnywhere(Perm.NOTIFICATION_READ)
  const recent = useResource(
    (signal) => notificationApi.list(current?.id ?? '', { limit: 5 }, signal),
    [current?.id],
    enabled,
  )
  const unread = recent.data?.unread ?? 0
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="ghost" size="icon" className="relative" />}
        aria-label={unread > 0 ? t('notifications.menuUnread', { count: unread }) : t('common.notifications')}
      >
        <Bell className="size-4" aria-hidden="true" />
        {unread > 0 ? (
          <span
            aria-hidden="true"
            className="absolute -top-0.5 -right-0.5 flex size-4 items-center justify-center rounded-full bg-primary text-[10px] text-primary-foreground"
          >
            {unread > 9 ? '9+' : unread}
          </span>
        ) : null}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        {recent.data && recent.data.items.length > 0 ? (
          <ul className="max-h-72 divide-y overflow-y-auto text-sm">
            {recent.data.items.map((n) => (
              <li key={n.id} className="px-3 py-2">
                <p className={n.read_at ? '' : 'font-semibold'}>
                  {t(`notificationKind.${n.kind}` as never, { defaultValue: n.title })}
                </p>
                {n.body ? <p className="truncate text-xs text-muted-foreground">{n.body}</p> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-2 py-6 text-center text-sm text-muted-foreground">{t('common.noNotifications')}</p>
        )}
        {enabled ? (
          <Link
            to="/notifications"
            className="block border-t px-3 py-2 text-center text-sm underline-offset-4 hover:underline"
          >
            {t('notifications.viewAll')}
          </Link>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

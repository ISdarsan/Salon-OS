import { PageHeader } from '@/components/ui/page-header'
import { Bell } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { notificationApi } from '@/services/phase4Service'

/** In-app notifications. Nothing is sent over SMS, WhatsApp, e-mail or push: no provider is configured. */
export function NotificationsPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.notifications')
  const { current } = useOrganization()
  const format = useFormatters()
  const organizationId = current?.id ?? ''
  const notifications = useResource(
    (signal) => notificationApi.list(organizationId, { limit: 50 }, signal),
    [organizationId],
    !!organizationId,
  )

  const markRead = async (id: string) => {
    await notificationApi.read(organizationId, id)
    notifications.reload()
  }

  return (
    <section className="mx-auto max-w-2xl space-y-5">
      <PageHeader title={t('notifications.title')} description={t('notifications.description')} />
      <DataBoundary
        resource={notifications}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Bell}
        emptyTitle={t('common.noNotifications')}
        loadFailed={t('notifications.loadFailed')}
      >
        {(page) => (
          <ul className="space-y-2">
            {page.items.map((n) => (
              <li
                key={n.id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border bg-card p-5 shadow-card text-sm"
              >
                <div className="space-y-1">
                  <p className={n.read_at ? '' : 'font-semibold'}>
                    {!n.read_at ? <span className="sr-only">{t('notifications.unread')} </span> : null}
                    {t(`notificationKind.${n.kind}` as never, { defaultValue: n.title })}
                  </p>
                  {n.body ? <p className="text-muted-foreground">{n.body}</p> : null}
                  <p className="text-xs text-muted-foreground">{format.dateTime(n.created_at)}</p>
                </div>
                {!n.read_at ? (
                  <Button size="sm" variant="outline" onClick={() => void markRead(n.id)}>
                    {t('notifications.markRead')}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
    </section>
  )
}

import { LayoutDashboard } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { EmptyState } from '@/components/feedback/EmptyState'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import type { RoleKey } from '@/lib/permissions'

/**
 * Foundation landing page for each role's workspace. It deliberately shows no figures: business
 * screens arrive module by module, and nothing here is invented to look populated.
 */
export function PortalHomePage({ role }: { role: RoleKey }) {
  const { t } = useTranslation()
  useDocumentTitle(`nav.portal.${role}` as const)
  const { current } = useOrganization()
  const { selectedBranch } = useBranch()

  return (
    <section className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('portal.title', { role: t(`roles.${role}`) })}</h1>
        <p className="max-w-2xl text-muted-foreground">{t('portal.foundationNotice')}</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t('portal.workingIn')}</CardTitle>
          <CardDescription>
            {current?.name}
            {' · '}
            {selectedBranch?.name ?? t('portal.scopeAllBranches')}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <EmptyState
            icon={LayoutDashboard}
            title={t('portal.emptyTitle')}
            description={t('portal.emptyDescription')}
          />
        </CardContent>
      </Card>
    </section>
  )
}

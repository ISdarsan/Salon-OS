import { Menu } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Breadcrumbs } from '@/components/navigation/Breadcrumbs'
import { BranchSwitcher } from '@/components/navigation/BranchSwitcher'
import { NotificationsMenu } from '@/components/navigation/NotificationsMenu'
import { UserMenu } from '@/components/navigation/UserMenu'
import { Button } from '@/components/ui/button'

export function Topbar({ onOpenMenu }: { onOpenMenu: () => void }) {
  const { t } = useTranslation()
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b bg-background/95 px-4 backdrop-blur">
      <Button variant="ghost" size="icon" className="md:hidden" onClick={onOpenMenu} aria-label={t('common.openMenu')}>
        <Menu className="size-5" aria-hidden="true" />
      </Button>
      <div className="min-w-0 flex-1">
        <Breadcrumbs />
      </div>
      <BranchSwitcher />
      <NotificationsMenu />
      <UserMenu />
    </header>
  )
}

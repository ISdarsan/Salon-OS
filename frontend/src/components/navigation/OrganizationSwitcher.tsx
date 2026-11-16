import { ChevronsUpDown } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useOrganization } from '@/features/organization/useOrganization'

/** Shows the current organization; becomes a switcher only for people who belong to several. */
export function OrganizationSwitcher() {
  const { t } = useTranslation()
  const { organizations, current, setCurrent } = useOrganization()
  if (!current) return null

  if (organizations.length < 2) {
    return (
      <div className="rounded-lg border px-3 py-2 text-sm" aria-label={t('organization.label')}>
        <span className="block text-xs text-muted-foreground">{t('organization.label')}</span>
        <span className="block truncate font-medium">{current.name}</span>
      </div>
    )
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="outline" className="h-auto w-full justify-between px-3 py-2" />}
        aria-label={t('organization.switch')}
      >
        <span className="min-w-0 text-left">
          <span className="block text-xs font-normal text-muted-foreground">{t('organization.label')}</span>
          <span className="block truncate">{current.name}</span>
        </span>
        <ChevronsUpDown className="size-4 shrink-0 opacity-60" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-60">
        <DropdownMenuGroup>
          <DropdownMenuLabel>{t('organization.switch')}</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={current.id} onValueChange={(value) => setCurrent(String(value))}>
            {organizations.map((organization) => (
              <DropdownMenuRadioItem key={organization.id} value={organization.id}>
                {organization.name}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

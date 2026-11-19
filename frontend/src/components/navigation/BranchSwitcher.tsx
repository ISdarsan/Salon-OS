import { Building2, ChevronsUpDown } from 'lucide-react'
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
import { useBranch } from '@/features/branch/useBranch'
import { usePermissions } from '@/features/permissions/usePermissions'

const ALL = '__all__'

/**
 * Lets the user pick which branch they are working in. Options come from the backend (only
 * branches the user may access). Selecting a branch is a request: the server re-validates it
 * on every API call, so a tampered choice is refused.
 */
export function BranchSwitcher() {
  const { t } = useTranslation()
  const { branches, loadState, selectedBranch, selectBranch } = useBranch()
  const { hasRole } = usePermissions()
  // D-08: for anyone but an Owner the combined view means only THEIR branches.
  const allLabel = hasRole('owner') ? t('branchSwitcher.allBranches') : t('branchSwitcher.allMyBranches')

  if (loadState === 'idle') return null
  if (loadState === 'loading') {
    return <span className="text-sm text-muted-foreground">{t('common.loading')}</span>
  }
  if (loadState === 'error') {
    return (
      <span role="status" className="text-sm text-destructive">
        {t('branchSwitcher.loadFailed')}
      </span>
    )
  }
  if (branches.length === 0) {
    return <span className="text-sm text-muted-foreground">{t('branchSwitcher.noBranches')}</span>
  }

  const label = selectedBranch?.name ?? allLabel

  // A single accessible branch needs no switching.
  if (branches.length === 1) {
    return (
      <span className="flex items-center gap-2 text-sm" aria-label={t('branchSwitcher.current')}>
        <Building2 className="size-4 text-muted-foreground" aria-hidden="true" />
        {label}
      </span>
    )
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="outline" size="sm" />}
        aria-label={`${t('branchSwitcher.label')}: ${label}`}
      >
        <Building2 className="size-4" aria-hidden="true" />
        <span className="max-w-40 truncate">{label}</span>
        <ChevronsUpDown className="size-4 opacity-60" aria-hidden="true" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuGroup>
          <DropdownMenuLabel>{t('branchSwitcher.label')}</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={selectedBranch?.id ?? ALL}
            onValueChange={(value) => selectBranch(value === ALL ? null : String(value))}
          >
            <DropdownMenuRadioItem value={ALL}>{allLabel}</DropdownMenuRadioItem>
            {branches.map((branch) => (
              <DropdownMenuRadioItem key={branch.id} value={branch.id}>
                {branch.name}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

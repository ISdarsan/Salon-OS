import { useMemo } from 'react'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useSession } from '@/features/session/useSession'
import { hasPermission, hasPermissionAnywhere, roleKeysIn, type RoleKey } from '@/lib/permissions'

/** Permission checks for the current organization (UI convenience only; the server enforces). */
export function usePermissions() {
  const { state } = useSession()
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()

  return useMemo(() => {
    const memberships = state.status === 'ready' ? state.me.memberships : []
    const organizationId = current?.id ?? null
    const roleKeys: RoleKey[] = organizationId ? roleKeysIn(memberships, organizationId) : []
    return {
      roleKeys,
      hasRole: (role: RoleKey) => roleKeys.includes(role),
      hasAnyRole: (roles: readonly RoleKey[]) => roles.some((role) => roleKeys.includes(role)),
      /** Organization-level check, or branch-level when `branchId` is given. */
      can: (permission: string, branchId?: string | null) =>
        organizationId !== null && hasPermission(memberships, permission, organizationId, branchId),
      /** True if any grant (organization-wide or for any branch) carries the permission. */
      canAnywhere: (permission: string) =>
        organizationId !== null && hasPermissionAnywhere(memberships, permission, organizationId),
      /** Check against the currently selected branch (or organization level for "all branches"). */
      canHere: (permission: string) =>
        organizationId !== null && hasPermission(memberships, permission, organizationId, selectedBranchId),
    }
  }, [state, current, selectedBranchId])
}

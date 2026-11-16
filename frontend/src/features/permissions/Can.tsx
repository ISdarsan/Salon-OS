import type { ReactNode } from 'react'
import type { RoleKey } from '@/lib/permissions'
import { usePermissions } from './usePermissions'

interface CanProps {
  permission?: string
  /** Match the permission through any grant in the organization (e.g. for navigation). */
  anywhere?: boolean
  roles?: readonly RoleKey[]
  fallback?: ReactNode
  children: ReactNode
}

/**
 * Renders children only when the user holds the permission/role. This hides UI; it is NOT a
 * security boundary - every backend operation enforces authorization itself.
 */
export function Can({ permission, anywhere = false, roles, fallback = null, children }: CanProps) {
  const permissions = usePermissions()
  const permitted =
    (permission === undefined || (anywhere ? permissions.canAnywhere(permission) : permissions.can(permission))) &&
    (roles === undefined || permissions.hasAnyRole(roles))
  return <>{permitted ? children : fallback}</>
}

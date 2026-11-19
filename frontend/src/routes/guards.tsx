import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { ErrorScreen } from '@/components/feedback/ErrorScreen'
import { LoadingScreen } from '@/components/feedback/LoadingScreen'
import { useAuth } from '@/features/auth/useAuth'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useSession } from '@/features/session/useSession'
import { defaultPortal, type RoleKey } from '@/lib/permissions'
import { paths } from './paths'

interface FromState {
  from?: string
}

/** Wraps routes that need a signed-in user. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const { status } = useAuth()
  const location = useLocation()

  if (status === 'loading') return <LoadingScreen />
  if (status === 'unconfigured') {
    return <ErrorScreen title={t('auth.notConfigured')} description={t('auth.notConfiguredHint')} />
  }
  if (status === 'unauthenticated') {
    const from = `${location.pathname}${location.search}`
    return <Navigate to={paths.login} replace state={{ from } satisfies FromState} />
  }
  return <>{children}</>
}

/** Sign-in/registration screens: signed-in users are sent on to where they were going. */
export function PublicOnly() {
  const { status } = useAuth()
  const location = useLocation()
  if (status === 'loading') return <LoadingScreen />
  if (status === 'authenticated') {
    const from = (location.state as FromState | null)?.from
    return <Navigate to={from && from.startsWith('/') ? from : paths.home} replace />
  }
  return <Outlet />
}

/** Waits for /me, and sends accounts with no memberships to the "no access" screen. */
export function RequireMembership() {
  const { state, reload } = useSession()
  if (state.status === 'loading') return <LoadingScreen />
  if (state.status === 'error') return <ErrorScreen error={state.error} onRetry={reload} />
  if (state.me.memberships.length === 0) return <Navigate to={paths.noAccess} replace />
  return <Outlet />
}

/** Route-level role check (UI convenience; the API enforces the real rule). */
export function RequireRole({ roles }: { roles: readonly RoleKey[] }) {
  const permissions = usePermissions()
  return permissions.hasAnyRole(roles) ? <Outlet /> : <Navigate to={paths.unauthorized} replace />
}

/** Route-level permission check (UI convenience; the API enforces the real rule). */
export function RequirePermission({ permission }: { permission: string }) {
  const permissions = usePermissions()
  return permissions.canAnywhere(permission) ? <Outlet /> : <Navigate to={paths.unauthorized} replace />
}

/** Any one of several permissions (anywhere in the organization) opens the route; the API re-checks. */
export function RequireAnyPermission({ permissions: wanted }: { permissions: readonly string[] }) {
  const permissions = usePermissions()
  return wanted.some((p) => permissions.canAnywhere(p)) ? <Outlet /> : <Navigate to={paths.unauthorized} replace />
}

/** "/" sends each person to the workspace of their highest-priority role. */
export function RoleRedirect() {
  const permissions = usePermissions()
  const target = defaultPortal(permissions.roleKeys)
  return <Navigate to={target ?? paths.noAccess} replace />
}

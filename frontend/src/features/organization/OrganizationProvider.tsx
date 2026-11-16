import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { useAuth } from '@/features/auth/useAuth'
import { useSession } from '@/features/session/useSession'
import { readStored, writeStored } from '@/lib/storage'
import type { Organization } from '@/types/api'
import { OrganizationContext, type OrganizationContextValue } from './OrganizationContext'

const storageKey = (userId: string) => `salonos.organization.${userId}`

/**
 * The organization the user is currently working in. The list comes from the backend; a stored
 * preference is honoured only if it is still one of the user's organizations.
 */
export function OrganizationProvider({ children }: { children: ReactNode }) {
  const { session } = useAuth()
  const { state } = useSession()
  const userId = session?.user.id ?? ''
  const [preferredId, setPreferredId] = useState<string | null>(() => (userId ? readStored(storageKey(userId)) : null))

  const organizations = useMemo<Organization[]>(() => (state.status === 'ready' ? state.me.organizations : []), [state])
  const current = useMemo(
    () => organizations.find((org) => org.id === preferredId) ?? organizations[0] ?? null,
    [organizations, preferredId],
  )

  const setCurrent = useCallback(
    (organizationId: string) => {
      if (!organizations.some((org) => org.id === organizationId)) return
      setPreferredId(organizationId)
      if (userId) writeStored(storageKey(userId), organizationId)
    },
    [organizations, userId],
  )

  const value = useMemo<OrganizationContextValue>(
    () => ({ organizations, current, setCurrent }),
    [organizations, current, setCurrent],
  )
  return <OrganizationContext.Provider value={value}>{children}</OrganizationContext.Provider>
}

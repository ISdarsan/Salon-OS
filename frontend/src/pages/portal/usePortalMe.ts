import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { portalApi } from '@/services/portalService'

/** The organization the customer is working in, plus their link state (see CUSTOMER_PORTAL_ARCHITECTURE.md). */
export function usePortalMe() {
  const { current } = useOrganization()
  const organizationId = current?.id ?? ''
  const me = useResource((signal) => portalApi.me(organizationId, signal), [organizationId], !!organizationId)
  return { organizationId, me }
}

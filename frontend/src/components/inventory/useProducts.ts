import { useOrganization } from '@/features/organization/useOrganization'
import { useResource } from '@/hooks/useResource'
import { inventoryApi } from '@/services/inventoryService'

/** All products with their stock at one branch (used by the product pickers of every stock form). */
export function useBranchProducts(branchId: string) {
  const { current } = useOrganization()
  const org = current?.id ?? ''
  return useResource(
    (signal) => inventoryApi.products(org, { branch_id: branchId, limit: 200 }, signal),
    [org, branchId],
    !!org && !!branchId,
  )
}

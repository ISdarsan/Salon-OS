import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useAuth } from '@/features/auth/useAuth'
import { useOrganization } from '@/features/organization/useOrganization'
import { useSession } from '@/features/session/useSession'
import { hasPermissionAnywhere, Perm } from '@/lib/permissions'
import { readStored, writeStored } from '@/lib/storage'
import { configureApi } from '@/services/apiClient'
import { fetchBranches } from '@/services/sessionService'
import type { Branch } from '@/types/api'
import { BranchContext, type BranchContextValue, type BranchLoadState } from './BranchContext'

const storageKey = (userId: string, organizationId: string) => `salonos.branch.${userId}.${organizationId}`
const NO_BRANCHES: Branch[] = []

interface LoadResult {
  key: string
  branches: Branch[]
  failed: boolean
}

/**
 * Branches come from the backend (already filtered to what the user may see). The selected branch
 * is sent to the API as X-Branch-Id, which the server re-validates on every request; a stored or
 * clicked choice that is not in the loaded list is discarded.
 */
export function BranchProvider({ children }: { children: ReactNode }) {
  const { session } = useAuth()
  const { state } = useSession()
  const { current: organization } = useOrganization()
  const userId = session?.user.id ?? ''
  const organizationId = organization?.id ?? null

  const [reloadCount, setReloadCount] = useState(0)
  const [result, setResult] = useState<LoadResult | null>(null)
  const [choice, setChoice] = useState<{ organizationId: string; branchId: string | null } | null>(null)

  const canReadBranches =
    state.status === 'ready' &&
    organizationId !== null &&
    hasPermissionAnywhere(state.me.memberships, Perm.BRANCH_READ, organizationId)

  // Loading/ready/error is derived from which request the latest result belongs to.
  const requestKey = canReadBranches && organizationId ? `${organizationId}:${reloadCount}` : null
  const loadState: BranchLoadState =
    requestKey === null ? 'idle' : result?.key !== requestKey ? 'loading' : result.failed ? 'error' : 'ready'
  const branches = loadState === 'ready' && result ? result.branches : NO_BRANCHES

  useEffect(() => {
    if (!organizationId || requestKey === null) return
    const controller = new AbortController()
    fetchBranches(organizationId, controller.signal)
      .then((page) => setResult({ key: requestKey, branches: page.items, failed: false }))
      .catch(() => {
        if (!controller.signal.aborted) setResult({ key: requestKey, branches: [], failed: true })
      })
    return () => controller.abort()
  }, [organizationId, requestKey])

  // A user with exactly one branch is always working in it; otherwise honour a still-valid choice.
  const preferredId =
    choice && choice.organizationId === organizationId
      ? choice.branchId
      : organizationId
        ? readStored(storageKey(userId, organizationId))
        : null
  const selectedBranch = useMemo<Branch | null>(() => {
    if (branches.length === 1) return branches[0] ?? null
    return branches.find((branch) => branch.id === preferredId) ?? null
  }, [branches, preferredId])
  const selectedBranchId = selectedBranch?.id ?? null

  const selectBranch = useCallback(
    (branchId: string | null) => {
      if (!organizationId) return
      if (branchId !== null && !branches.some((branch) => branch.id === branchId)) return
      setChoice({ organizationId, branchId })
      writeStored(storageKey(userId, organizationId), branchId)
    },
    [branches, organizationId, userId],
  )

  // Keep the API client's scope headers in step with the UI selection.
  useEffect(() => {
    configureApi({ getScope: () => ({ organizationId, branchId: selectedBranchId }) })
  }, [organizationId, selectedBranchId])

  const reload = useCallback(() => setReloadCount((count) => count + 1), [])
  const value = useMemo<BranchContextValue>(
    () => ({ branches, loadState, selectedBranchId, selectedBranch, selectBranch, reload }),
    [branches, loadState, selectedBranchId, selectedBranch, selectBranch, reload],
  )
  return <BranchContext.Provider value={value}>{children}</BranchContext.Provider>
}

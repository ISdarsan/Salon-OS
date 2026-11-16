import { createContext } from 'react'
import type { Branch } from '@/types/api'

export type BranchLoadState = 'idle' | 'loading' | 'ready' | 'error'

export interface BranchContextValue {
  /** Branches returned by the backend for the current organization (never hard-coded). */
  branches: Branch[]
  loadState: BranchLoadState
  /** null means "all branches the user can access". */
  selectedBranchId: string | null
  selectedBranch: Branch | null
  selectBranch: (branchId: string | null) => void
  reload: () => void
}

export const BranchContext = createContext<BranchContextValue | null>(null)

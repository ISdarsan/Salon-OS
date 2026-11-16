import { useContext } from 'react'
import { BranchContext, type BranchContextValue } from './BranchContext'

export function useBranch(): BranchContextValue {
  const value = useContext(BranchContext)
  if (!value) throw new Error('useBranch must be used inside <BranchProvider>')
  return value
}

import { createContext } from 'react'
import type { Organization } from '@/types/api'

export interface OrganizationContextValue {
  organizations: Organization[]
  current: Organization | null
  setCurrent: (organizationId: string) => void
}

export const OrganizationContext = createContext<OrganizationContextValue | null>(null)

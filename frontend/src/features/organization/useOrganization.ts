import { useContext } from 'react'
import { OrganizationContext, type OrganizationContextValue } from './OrganizationContext'

export function useOrganization(): OrganizationContextValue {
  const value = useContext(OrganizationContext)
  if (!value) throw new Error('useOrganization must be used inside <OrganizationProvider>')
  return value
}

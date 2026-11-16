import { Outlet } from 'react-router-dom'
import { BranchProvider } from '@/features/branch/BranchProvider'
import { OrganizationProvider } from '@/features/organization/OrganizationProvider'
import { SessionProvider } from '@/features/session/SessionProvider'
import { RequireAuth } from './guards'

/** Everything behind sign-in: session (/me), organization and branch context. */
export function AuthenticatedRoot() {
  return (
    <RequireAuth>
      <SessionProvider>
        <OrganizationProvider>
          <BranchProvider>
            <Outlet />
          </BranchProvider>
        </OrganizationProvider>
      </SessionProvider>
    </RequireAuth>
  )
}

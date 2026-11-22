import { Dashboard } from '@/components/dashboard/Dashboard'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import type { RoleKey } from '@/lib/permissions'

/** Each role's landing page: what that person may see of today's salon, from real data only. */
export function PortalHomePage({ role }: { role: RoleKey }) {
  useDocumentTitle(`nav.portal.${role}` as const)
  return <Dashboard role={role} />
}

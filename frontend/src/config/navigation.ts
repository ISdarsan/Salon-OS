import {
  Building2,
  Calculator,
  Crown,
  FlaskConical,
  LayoutDashboard,
  Scissors,
  ShieldCheck,
  UserRound,
  Users,
  type LucideIcon,
} from 'lucide-react'
import type { ParseKeys } from 'i18next'
import { PORTAL_PATHS, Perm, type RoleKey } from '@/lib/permissions'

export interface NavItem {
  id: string
  labelKey: ParseKeys
  to: string
  icon: LucideIcon
  /** Visible only to people holding one of these roles in the current organization. */
  roles?: readonly RoleKey[]
  /** Visible only when a grant in the current organization carries this permission. */
  permission?: string
}

/** Sidebar entries. Role/permission rules only decide visibility; routes and the API enforce access. */
export const NAV_ITEMS: readonly NavItem[] = [
  { id: 'owner', labelKey: 'nav.portal.owner', to: PORTAL_PATHS.owner, icon: Crown, roles: ['owner'] },
  {
    id: 'branch',
    labelKey: 'nav.portal.branch_manager',
    to: PORTAL_PATHS.branch_manager,
    icon: LayoutDashboard,
    roles: ['branch_manager'],
  },
  {
    id: 'accountant',
    labelKey: 'nav.portal.accountant',
    to: PORTAL_PATHS.accountant,
    icon: Calculator,
    roles: ['accountant'],
  },
  { id: 'staff', labelKey: 'nav.portal.staff', to: PORTAL_PATHS.staff, icon: ShieldCheck, roles: ['staff'] },
  { id: 'customer', labelKey: 'nav.portal.customer', to: PORTAL_PATHS.customer, icon: UserRound, roles: ['customer'] },
  { id: 'branches', labelKey: 'nav.branches', to: '/branches', icon: Building2, permission: Perm.BRANCH_READ },
  { id: 'catalogue', labelKey: 'nav.catalogue', to: '/catalogue', icon: Scissors, permission: Perm.CATALOGUE_READ },
  { id: 'team', labelKey: 'nav.team', to: '/team', icon: Users, permission: Perm.STAFF_READ },
  { id: 'products', labelKey: 'nav.products', to: '/products', icon: FlaskConical, permission: Perm.PRODUCT_READ },
]

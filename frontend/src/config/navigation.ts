import {
  Bell,
  Building2,
  CalendarCheck,
  CalendarClock,
  CalendarDays,
  CalendarOff,
  Calculator,
  BadgePercent,
  Banknote,
  Receipt,
  ReceiptText,
  Settings2,
  ClipboardCheck,
  Clock,
  ConciergeBell,
  Crown,
  Footprints,
  Inbox,
  FlaskConical,
  LayoutDashboard,
  Scissors,
  ShieldCheck,
  UserRound,
  UsersRound,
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
  {
    id: 'reception',
    labelKey: 'nav.portal.receptionist',
    to: PORTAL_PATHS.receptionist,
    icon: ConciergeBell,
    roles: ['receptionist'],
  },
  { id: 'staff', labelKey: 'nav.portal.staff', to: PORTAL_PATHS.staff, icon: ShieldCheck, roles: ['staff'] },
  { id: 'customer', labelKey: 'nav.portal.customer', to: PORTAL_PATHS.customer, icon: UserRound, roles: ['customer'] },
  { id: 'branches', labelKey: 'nav.branches', to: '/branches', icon: Building2, permission: Perm.BRANCH_READ },
  { id: 'catalogue', labelKey: 'nav.catalogue', to: '/catalogue', icon: Scissors, permission: Perm.CATALOGUE_READ },
  { id: 'team', labelKey: 'nav.team', to: '/team', icon: Users, permission: Perm.STAFF_READ },
  { id: 'products', labelKey: 'nav.products', to: '/products', icon: FlaskConical, permission: Perm.PRODUCT_READ },
  { id: 'schedule', labelKey: 'nav.schedule', to: '/schedule', icon: CalendarDays, permission: Perm.APPOINTMENT_READ },
  { id: 'bookings', labelKey: 'nav.bookings', to: '/bookings', icon: Inbox, permission: Perm.APPOINTMENT_CONFIRM },
  { id: 'walk-ins', labelKey: 'nav.walkIns', to: '/walk-ins', icon: Footprints, permission: Perm.APPOINTMENT_CREATE },
  {
    id: 'staff-schedules',
    labelKey: 'nav.staffSchedules',
    to: '/staff-schedules',
    icon: CalendarClock,
    permission: Perm.SCHEDULE_READ,
  },
  {
    id: 'attendance',
    labelKey: 'nav.attendance',
    to: '/attendance',
    icon: ClipboardCheck,
    permission: Perm.ATTENDANCE_READ,
  },
  {
    id: 'leave-approvals',
    labelKey: 'nav.leaveApprovals',
    to: '/leave-approvals',
    icon: CalendarOff,
    permission: Perm.LEAVE_READ,
  },
  { id: 'my-day', labelKey: 'nav.myDay', to: '/my/day', icon: CalendarCheck, roles: ['staff'] },
  {
    id: 'my-attendance',
    labelKey: 'nav.myAttendance',
    to: '/my/attendance',
    icon: Clock,
    permission: Perm.ATTENDANCE_PUNCH,
  },
  { id: 'my-leave', labelKey: 'nav.myLeave', to: '/my/leave', icon: CalendarOff, permission: Perm.LEAVE_REQUEST },
  { id: 'pos', labelKey: 'billing.nav.newBill', to: '/billing/new', icon: Receipt, permission: Perm.INVOICE_CREATE },
  {
    id: 'invoices',
    labelKey: 'billing.nav.invoices',
    to: '/billing/invoices',
    icon: ReceiptText,
    permission: Perm.INVOICE_READ,
  },
  {
    id: 'memberships',
    labelKey: 'billing.nav.memberships',
    to: '/billing/memberships',
    icon: BadgePercent,
    permission: Perm.MEMBERSHIP_ISSUE,
  },
  {
    id: 'collections',
    labelKey: 'billing.nav.collections',
    to: '/billing/collections',
    icon: Banknote,
    permission: Perm.REPORT_FINANCIAL,
  },
  {
    id: 'billing-settings',
    labelKey: 'billing.nav.settings',
    to: '/billing/settings',
    icon: Settings2,
    permission: Perm.BILLING_CONFIGURE,
  },
  {
    id: 'customer-portal',
    labelKey: 'nav.customerPortal',
    to: '/customer-portal',
    icon: UsersRound,
    permission: Perm.CUSTOMER_LINK,
  },
  {
    id: 'notifications',
    labelKey: 'nav.notifications',
    to: '/notifications',
    icon: Bell,
    permission: Perm.NOTIFICATION_READ,
  },
]

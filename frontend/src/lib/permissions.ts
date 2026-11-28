import type { Membership } from '@/types/api'

/**
 * Permission helpers for the UI. They mirror the backend's rules and exist only to SHOW or HIDE
 * navigation and routes. The backend (and PostgreSQL Row Level Security) is the authority and
 * re-checks every request.
 */

export const Perm = {
  ORGANIZATION_READ: 'organization.read',
  ORGANIZATION_MANAGE: 'organization.manage',
  BRANCH_READ: 'branch.read',
  BRANCH_MANAGE: 'branch.manage',
  USER_READ: 'user.read',
  USER_MANAGE: 'user.manage',
  USER_MANAGE_STAFF: 'user.manage_staff',
  STAFF_CONTACT_READ: 'staff.contact.read',
  AUDIT_READ: 'audit.read',
  CATALOGUE_READ: 'catalogue.read',
  CATALOGUE_MANAGE: 'catalogue.manage',
  STAFF_READ: 'staff.read',
  STAFF_MANAGE: 'staff.manage',
  PRODUCT_READ: 'product.read',
  PRODUCT_MANAGE: 'product.manage',
  MAPPING_READ: 'mapping.read',
  MAPPING_MANAGE: 'mapping.manage',
  APPOINTMENT_READ: 'appointment.read',
  APPOINTMENT_CREATE: 'appointment.create',
  APPOINTMENT_UPDATE: 'appointment.update',
  APPOINTMENT_CONFIRM: 'appointment.confirm',
  APPOINTMENT_CANCEL: 'appointment.cancel',
  APPOINTMENT_ASSIGN: 'appointment.assign',
  APPOINTMENT_PROGRESS: 'appointment.progress',
  APPOINTMENT_REQUEST: 'appointment.request',
  SCHEDULE_READ: 'schedule.read',
  SCHEDULE_MANAGE: 'schedule.manage',
  ATTENDANCE_READ: 'attendance.read',
  ATTENDANCE_PUNCH: 'attendance.punch',
  ATTENDANCE_CORRECT: 'attendance.correct',
  LEAVE_READ: 'leave.read',
  LEAVE_REQUEST: 'leave.request',
  LEAVE_APPROVE: 'leave.approve',
  LEAVE_FINAL: 'leave.final',
  LEAVE_MANAGE: 'leave.manage',
  NOTIFICATION_READ: 'notification.read',
  PRIVACY_REQUEST: 'privacy.request',
  PRIVACY_READ: 'privacy.read',
  PRIVACY_MANAGE: 'privacy.manage',
  CUSTOMER_LINK: 'customer.link',
  INVOICE_READ: 'invoice.read',
  INVOICE_CREATE: 'invoice.create',
  INVOICE_CANCEL: 'invoice.cancel',
  PAYMENT_RECORD: 'payment.record',
  DISCOUNT_APPLY: 'discount.apply',
  REFUND_APPROVE: 'refund.approve',
  MEMBERSHIP_READ: 'membership.read',
  MEMBERSHIP_ISSUE: 'membership.issue',
  MEMBERSHIP_MANAGE: 'membership.manage',
  CASH_RECONCILE: 'cash.reconcile',
  REPORT_FINANCIAL: 'report.financial',
  BILLING_CONFIGURE: 'billing.configure',
  INVENTORY_READ: 'inventory.read',
  INVENTORY_PRODUCT_MANAGE: 'inventory.product.manage',
  INVENTORY_SUPPLIER_MANAGE: 'inventory.supplier.manage',
  INVENTORY_PURCHASE_CREATE: 'inventory.purchase.create',
  INVENTORY_RECEIVE: 'inventory.receive',
  INVENTORY_ADJUST: 'inventory.adjust',
  INVENTORY_CONSUME: 'inventory.consume',
  INVENTORY_TRANSFER: 'inventory.transfer',
  INVENTORY_IMPORT_PREVIEW: 'inventory.import.preview',
  INVENTORY_IMPORT_APPROVE: 'inventory.import.approve',
  INVENTORY_REPORT: 'inventory.report',
  // Phase 8
  PAYROLL_READ: 'payroll.read',
  PAYROLL_READ_OWN: 'payroll.read_own',
  SALARY_MANAGE: 'salary.manage',
  SALARY_DRAFT: 'salary.draft',
  PAYROLL_GENERATE: 'payroll.generate',
  PAYROLL_REVIEW: 'payroll.review',
  PAYROLL_APPROVE: 'payroll.approve',
  PAYROLL_FINALIZE: 'payroll.finalize',
  PAYROLL_PAY: 'payroll.pay',
  ADVANCE_REQUEST: 'advance.request',
  ADVANCE_READ: 'advance.read',
  ADVANCE_REVIEW: 'advance.review',
  ADVANCE_APPROVE: 'advance.approve',
  ADVANCE_PAY: 'advance.pay',
  EXPENSE_CREATE: 'expense.create',
  EXPENSE_READ: 'expense.read',
  EXPENSE_VERIFY: 'expense.verify',
  EXPENSE_APPROVE: 'expense.approve',
  EXPENSE_APPROVE_ANY: 'expense.approve_any',
  EXPENSE_PAY: 'expense.pay',
  EXPENSE_CATEGORY_MANAGE: 'expense.category.manage',
  FINANCE_CONFIGURE: 'finance.configure',
  INVENTORY_CONFIGURE: 'inventory.configure',
  COMPLAINT_SUBMIT: 'complaint.submit',
  COMPLAINT_READ_OWN: 'complaint.read_own',
  COMPLAINT_LOG: 'complaint.log',
  COMPLAINT_READ: 'complaint.read',
  COMPLAINT_READ_INVOLVED: 'complaint.read_involved',
  COMPLAINT_MANAGE: 'complaint.manage',
  COMPLAINT_RESOLVE: 'complaint.resolve',
  COMPLAINT_NOTE: 'complaint.note',
  COMPLAINT_CATEGORY_MANAGE: 'complaint.category.manage',
  REVIEW_INVITE: 'review.invite',
  REVIEW_SUBMIT: 'review.submit',
  REVIEW_READ_OWN: 'review.read_own',
  REVIEW_READ: 'review.read',
  REVIEW_READ_ABOUT_ME: 'review.read_about_me',
  REVIEW_MODERATE: 'review.moderate',
  REVIEW_RESPOND: 'review.respond',
  FEEDBACK_CONFIGURE: 'feedback.configure',
  REPORT_OPERATIONS: 'report.operations',
  REPORT_STAFF: 'report.staff',
  REPORT_READ_OWN: 'report.read_own',
  REPORT_EXPORT: 'report.export',
  REPORT_INSIGHTS: 'report.insights',
  REPORT_CONFIGURE: 'report.configure',
  AGENT_READ: 'agent.read',
  AGENT_RUN: 'agent.run',
  AGENT_APPROVE: 'agent.approve',
  AGENT_CONFIGURE: 'agent.configure',
} as const

export const ROLE_KEYS = [
  'owner',
  'branch_manager',
  'hr',
  'front_desk',
  'receptionist',
  'accountant',
  'staff',
  'customer',
] as const
export type RoleKey = (typeof ROLE_KEYS)[number]

export function isRoleKey(value: string): value is RoleKey {
  return (ROLE_KEYS as readonly string[]).includes(value)
}

/**
 * Where each role lands. Order is also the priority when someone holds several roles.
 * The business roles are Owner, Manager, HR, Accountant and Staff (plus the separate Customer portal); each gets
 * the shared Dashboard, which only ever draws the panels that person's own permissions unlock, so an Accountant
 * sees collection and branch figures and the money-side "needs action" items, never appointments or attendance.
 * The retired front desk and Receptionist memberships keep working but have no workspace of their own: they land
 * on the branches page, and the menu shows whatever their permissions allow.
 */
export const PORTAL_PATHS: Record<RoleKey, string> = {
  owner: '/owner',
  branch_manager: '/branch',
  hr: '/today',
  front_desk: '/branches',
  receptionist: '/branches',
  accountant: '/finance/home',
  staff: '/staff',
  customer: '/customer',
}

/** The old workspace addresses redirect (bookmarks keep working). */
export const LEGACY_PORTAL_REDIRECTS = ['/front-desk', '/reception', '/accountant'] as const

/** Retired roles: shown as such, never offered for assignment. */
export const LEGACY_ROLE_KEYS: readonly RoleKey[] = ['front_desk', 'receptionist']

function inOrganization(memberships: readonly Membership[], organizationId: string) {
  return memberships.filter((membership) => membership.organization_id === organizationId)
}

/**
 * organization-level check (branchId null/undefined): only organization-wide grants qualify.
 * branch-level check: organization-wide grants and grants for that branch qualify.
 */
export function hasPermission(
  memberships: readonly Membership[],
  permission: string,
  organizationId: string,
  branchId?: string | null,
): boolean {
  return inOrganization(memberships, organizationId).some((membership) => {
    if (!membership.permissions.includes(permission)) return false
    if (branchId == null) return membership.branch_id === null
    return membership.branch_id === null || membership.branch_id === branchId
  })
}

/** True if any grant in the organization (organization-wide or branch-scoped) has the permission. */
export function hasPermissionAnywhere(
  memberships: readonly Membership[],
  permission: string,
  organizationId: string,
): boolean {
  return inOrganization(memberships, organizationId).some((membership) => membership.permissions.includes(permission))
}

export function roleKeysIn(memberships: readonly Membership[], organizationId: string): RoleKey[] {
  const held = new Set(inOrganization(memberships, organizationId).map((membership) => membership.role_key))
  return ROLE_KEYS.filter((role) => held.has(role))
}

export function defaultPortal(roles: readonly RoleKey[]): string | null {
  const first = ROLE_KEYS.find((role) => roles.includes(role))
  return first ? PORTAL_PATHS[first] : null
}

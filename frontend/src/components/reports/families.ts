import type { RptKey } from '@/components/reports/useRpt'
import { Perm } from '@/lib/permissions'
import { paths } from '@/routes/paths'
import type { ReportKey } from '@/types/reports'

export interface Family {
  id: string
  label: RptKey
  to: string
  allowed: (can: (permission: string) => boolean) => boolean
  headline?: ReportKey
}

export const FAMILIES: readonly Family[] = [
  {
    id: 'financial',
    label: 'reports.nav.financial',
    to: paths.reportsFinancial,
    allowed: (c) => c(Perm.REPORT_FINANCIAL),
    headline: 'financial-summary',
  },
  {
    id: 'appointments',
    label: 'reports.nav.appointments',
    to: paths.reportsAppointments,
    allowed: (c) => c(Perm.REPORT_OPERATIONS),
    headline: 'appointments-summary',
  },
  {
    id: 'customers',
    label: 'reports.nav.customers',
    to: paths.reportsCustomers,
    allowed: (c) => c(Perm.REPORT_OPERATIONS),
  },
  {
    id: 'inventory',
    label: 'reports.nav.inventory',
    to: paths.reportsInventory,
    allowed: (c) => c(Perm.INVENTORY_REPORT),
    headline: 'inventory-summary',
  },
  { id: 'staff', label: 'reports.nav.staff', to: paths.reportsStaff, allowed: (c) => c(Perm.REPORT_STAFF) },
  {
    id: 'experience',
    label: 'reports.nav.experience',
    to: paths.reportsExperience,
    allowed: (c) => c(Perm.REVIEW_READ) && c(Perm.COMPLAINT_READ),
    headline: 'experience-summary',
  },
  { id: 'mine', label: 'reports.nav.mine', to: paths.reportsMine, allowed: (c) => c(Perm.REPORT_READ_OWN) },
  { id: 'insights', label: 'reports.nav.insights', to: paths.reportsInsights, allowed: (c) => c(Perm.REPORT_INSIGHTS) },
]

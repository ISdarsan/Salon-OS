/** Phase 8 API types. Money is a decimal string ("25000.00"), never a float. */

export type PaymentMethod = 'cash' | 'upi' | 'card' | 'bank_transfer' | 'cheque' | 'other'
export type SalaryDivisor = 'calendar_days' | 'fixed_30'
export type PayrollStatus = 'DRAFT' | 'REVIEWED' | 'APPROVED' | 'FINALIZED' | 'PARTIALLY_PAID' | 'PAID'
export type LinePaymentStatus = 'unpaid' | 'partially_paid' | 'paid'
export type AdvanceStatus =
  'REQUESTED' | 'REVIEWED' | 'APPROVED' | 'REJECTED' | 'CANCELLED' | 'PAID' | 'PARTIALLY_RECOVERED' | 'RECOVERED'
/** SUBMITTED -> VERIFIED (Accountant) -> [Admin approval above the Admin's limit] -> PAID. */
export type ExpenseStatus = 'DRAFT' | 'SUBMITTED' | 'VERIFIED' | 'REJECTED' | 'CANCELLED' | 'PAID'

export interface FinanceSettings {
  payroll_processing_day: number | null
  salary_divisor: SalaryDivisor
  manager_expense_limit: string | null
  allow_self_approval: boolean
  advance_limit_percent: string | null
  /** Order value a Manager may approve for a reorder. null = not set: only the Admin approves a reorder. */
  reorder_manager_limit: string | null
  discount_limit_percent: string | null
  refund_limit_amount: string | null
}

export interface BranchFinance {
  branch_id: string
  branch_name: string
  payroll_processing_day: number | null
  manager_expense_limit: string | null
  discount_limit_percent: string | null
  refund_limit_amount: string | null
  effective_payroll_processing_day: number | null
  effective_manager_expense_limit: string | null
  effective_discount_limit_percent: string | null
  effective_refund_limit_amount: string | null
}

export interface FinanceSettingsBundle {
  organization: FinanceSettings
  branches: BranchFinance[]
}

export interface Salary {
  id: string
  staff_id: string
  staff_name: string | null
  branch_id: string
  monthly_salary: string
  effective_from: string
  effective_to: string | null
  status: string
  notes: string | null
  created_at: string
}

export interface Adjustment {
  id: string
  line_id: string
  amount: string
  reason: string
  created_by: string
  created_at: string
}

export interface PayrollPayment {
  id: string
  run_id: string
  line_id: string
  staff_id: string
  staff_name: string | null
  branch_id: string
  amount: string
  payment_date: string
  payment_method: PaymentMethod
  payment_reference: string | null
  recorded_by: string
  created_at: string
}

export interface PayrollBreakdown {
  divisor?: SalaryDivisor
  divisor_days?: number
  cutoff?: string
  segments?: { monthly_salary: string; from: string; to: string; days: number }[]
  days?: Record<string, number>
  unpaid_dates?: { date: string; kind: string; daily_rate: string; fraction?: string; deduction?: string }[]
  half_days?: number
  half_day_deduction?: string
  leave_and_absence_deduction?: string
  rounding?: string
  advance_recoveries?: { advance_id: string; amount: string }[]
  warnings?: string[]
  excluded?: string
}

export interface PayrollLine {
  id: string
  run_id: string
  staff_id: string
  staff_name: string | null
  branch_id: string
  period_start: string
  status: 'included' | 'excluded'
  monthly_salary: string
  period_days: number
  employed_days: number
  paid_leave_days: number
  unpaid_leave_days: number
  absence_days: number
  half_days: number
  gross_earnings: string
  unpaid_deduction: string
  advance_recovery: string
  other_earnings: string
  other_deductions: string
  net_payable: string
  breakdown: PayrollBreakdown
  adjustments: Adjustment[]
  run_status: PayrollStatus | null
  adjustment_total: string
  payable_amount: string
  paid_amount: string
  outstanding_amount: string
  payment_status: LinePaymentStatus
  legacy_paid_amount: string
  payments: PayrollPayment[]
}

export interface PayrollRun {
  id: string
  branch_id: string
  branch_name: string | null
  period_start: string
  period_end: string
  status: PayrollStatus
  salary_divisor: SalaryDivisor
  processing_date: string | null
  employee_count: number
  gross_total: string
  unpaid_deduction_total: string
  advance_recovery_total: string
  net_total: string
  generated_at: string
  reviewed_at: string | null
  approved_at: string | null
  rejected_at: string | null
  rejection_reason: string | null
  finalized_at: string | null
  paid_at: string | null
  payment_date: string | null
  payment_method: PaymentMethod | null
  payment_reference: string | null
  payable_total: string
  paid_total: string
  outstanding_total: string
  employees_paid: number
  employees_outstanding: number
  paid_before_payment_records: boolean
}

export interface PayrollRunDetail extends PayrollRun {
  lines: PayrollLine[]
  warnings: string[]
}

export interface Advance {
  id: string
  staff_id: string
  staff_name: string | null
  branch_id: string
  requested_by: string
  amount_requested: string
  amount_approved: string | null
  reason: string
  notes: string | null
  request_date: string
  target_period: string
  status: AdvanceStatus
  decided_at: string | null
  rejection_reason: string | null
  review_note?: string | null
  paid_amount: string | null
  payment_date: string | null
  payment_method: PaymentMethod | null
  recovered_amount: string
  outstanding: string
  created_at: string
}

export interface AdvanceSummary {
  total: number
  requested: number
  approved: number
  rejected: number
  paid: number
  outstanding_amount: string
  by_branch: { branch_id: string; branch_name: string | null; requests: number; pending: number; outstanding: string }[]
}

export interface ExpenseCategory {
  id: string
  name: string
  description: string | null
  is_active: boolean
  in_use: boolean
}

export interface Expense {
  id: string
  branch_id: string
  category_id: string
  category_name: string | null
  title: string
  description: string | null
  amount: string
  expense_date: string
  payee: string | null
  payment_method: PaymentMethod | null
  reference_number: string | null
  receipt_reference: string | null
  notes: string | null
  status: ExpenseStatus
  created_by: string
  created_at: string
  submitted_at: string | null
  decided_at: string | null
  approval_basis: string | null
  rejection_reason: string | null
  paid_at: string | null
  payment_date: string | null
  payment_reference: string | null
  decided_by: string | null
  admin_approved_by: string | null
  admin_approved_at: string | null
  override_reason: string | null
}

export interface ExpenseFields {
  category_id: string
  title: string
  description?: string | null
  amount: string
  expense_date: string
  payee?: string | null
  payment_method?: PaymentMethod | null
  reference_number?: string | null
  receipt_reference?: string | null
  notes?: string | null
}

export interface FinanceSummary {
  month: string
  branch_id: string | null
  can_see: { expenses: boolean; payroll: boolean; advances: boolean }
  expenses: {
    total: string
    pending_approval: string
    pending_approval_count: number
    awaiting_payment: string
    paid: string
  } | null
  payroll: {
    runs: number
    net_total: string
    gross_total: string
    paid_total: string
    outstanding_total: string
    by_status: Record<PayrollStatus, number>
  } | null
  advances: { outstanding: string; pending_requests: number; approved_unpaid: number } | null
  by_branch: {
    branch_id: string
    branch_name: string | null
    expenses: string
    payroll: string
    advances_outstanding: string
  }[]
  by_category: { category_id: string; category_name: string | null; amount: string }[]
  trend: { month: string; expenses?: string; payroll?: string }[]
}

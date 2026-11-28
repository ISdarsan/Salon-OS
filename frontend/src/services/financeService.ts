import type {
  Advance,
  AdvanceSummary,
  Expense,
  ExpenseCategory,
  ExpenseFields,
  FinanceSettings,
  FinanceSettingsBundle,
  FinanceSummary,
  PaymentMethod,
  PayrollLine,
  PayrollRun,
  PayrollRunDetail,
  Salary,
} from '@/types/finance'
import { apiGet, apiPost, apiPut, apiRequest } from './apiClient'

const base = (org: string) => `/api/v1/organizations/${org}`
type Params = Record<string, string | number | boolean | undefined>
const opts = (params?: Params, signal?: AbortSignal) => ({
  ...(params ? { params: clean(params) } : {}),
  ...(signal ? { signal } : {}),
})
function clean(params: Params): Record<string, string | number> {
  const out: Record<string, string | number> = {}
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === '') continue
    out[key] = typeof value === 'boolean' ? String(value) : value
  }
  return out
}

interface Payment {
  payment_date: string
  payment_method: PaymentMethod
  payment_reference?: string
}

/** One payment to one employee: the amount is explicit (partial or full). */
export interface LinePayment extends Payment {
  amount: string
}

/** Payroll, advances, expenses and financial settings. The server decides every request. */
export const financeApi = {
  // settings
  settings: (org: string, signal?: AbortSignal) =>
    apiGet<FinanceSettingsBundle>(`${base(org)}/finance/settings`, opts(undefined, signal)),
  saveSettings: (org: string, body: Omit<FinanceSettings, 'discount_limit_percent' | 'refund_limit_amount'>) =>
    apiPut<FinanceSettingsBundle>(`${base(org)}/finance/settings`, body),
  saveBranchSettings: (
    org: string,
    branchId: string,
    body: {
      payroll_processing_day: number | null
      manager_expense_limit: string | null
      discount_limit_percent: string | null
      refund_limit_amount: string | null
    },
  ) => apiPut<FinanceSettingsBundle>(`${base(org)}/finance/settings/branches/${branchId}`, body),
  summary: (org: string, params: { month: string; branch_id?: string }, signal?: AbortSignal) =>
    apiGet<FinanceSummary>(`${base(org)}/finance/summary`, opts(params, signal)),

  // salaries
  salaries: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Salary[]>(`${base(org)}/salaries`, opts(params, signal)),
  createSalary: (
    org: string,
    body: { staff_id: string; branch_id: string; monthly_salary: string; effective_from: string; notes?: string },
  ) => apiPost<Salary>(`${base(org)}/salaries`, body),
  approveSalary: (org: string, id: string) => apiPost<Salary>(`${base(org)}/salaries/${id}/approve`, {}),
  rejectSalary: (org: string, id: string) => apiPost<Salary>(`${base(org)}/salaries/${id}/reject`, {}),
  endSalary: (org: string, id: string, body: { effective_to: string; reason: string }) =>
    apiPost<Salary>(`${base(org)}/salaries/${id}/end`, body),

  // payroll
  runs: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<PayrollRun[]>(`${base(org)}/payroll/runs`, opts(params, signal)),
  run: (org: string, id: string, signal?: AbortSignal) =>
    apiGet<PayrollRunDetail>(`${base(org)}/payroll/runs/${id}`, opts(undefined, signal)),
  generate: (org: string, branchId: string, period: string) =>
    apiPost<PayrollRunDetail>(`${base(org)}/branches/${branchId}/payroll/runs`, { period }),
  runAction: (org: string, id: string, action: 'submit' | 'approve' | 'finalize') =>
    apiPost<PayrollRunDetail>(`${base(org)}/payroll/runs/${id}/${action}`),
  rejectRun: (org: string, id: string, reason: string) =>
    apiPost<PayrollRunDetail>(`${base(org)}/payroll/runs/${id}/reject`, { reason }),
  payRun: (org: string, id: string, body: Payment) =>
    apiPost<PayrollRunDetail>(`${base(org)}/payroll/runs/${id}/pay`, body),
  payLine: (org: string, lineId: string, body: LinePayment) =>
    apiPost<PayrollRunDetail>(`${base(org)}/payroll/lines/${lineId}/payments`, body),
  adjust: (org: string, lineId: string, body: { amount: string; reason: string }) =>
    apiPost<PayrollRunDetail>(`${base(org)}/payroll/lines/${lineId}/adjustments`, body),
  myPayroll: (org: string, signal?: AbortSignal) =>
    apiGet<PayrollLine[]>(`${base(org)}/payroll/my`, opts(undefined, signal)),
  runCsv: (org: string, id: string) =>
    apiRequest<Blob>('GET', `${base(org)}/payroll/runs/${id}/export.csv`, { asBlob: true }),

  // advances
  requestAdvance: (org: string, body: { amount: string; reason: string; target_period?: string; notes?: string }) =>
    apiPost<Advance>(`${base(org)}/advances`, body),
  myAdvances: (org: string, signal?: AbortSignal) =>
    apiGet<Advance[]>(`${base(org)}/advances/my`, opts(undefined, signal)),
  advances: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Advance[]>(`${base(org)}/advances`, opts(params, signal)),
  advanceSummary: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<AdvanceSummary>(`${base(org)}/advances/summary`, opts(params, signal)),
  reviewAdvance: (org: string, id: string, note: string) =>
    apiPost<Advance>(`${base(org)}/advances/${id}/review`, { note }),
  approveAdvance: (org: string, id: string, amount?: string) =>
    apiPost<Advance>(`${base(org)}/advances/${id}/approve`, amount ? { amount_approved: amount } : {}),
  rejectAdvance: (org: string, id: string, reason: string) =>
    apiPost<Advance>(`${base(org)}/advances/${id}/reject`, { reason }),
  payAdvance: (org: string, id: string, body: Payment & { amount: string }) =>
    apiPost<Advance>(`${base(org)}/advances/${id}/pay`, body),
  cancelAdvance: (org: string, id: string) => apiPost<Advance>(`${base(org)}/advances/${id}/cancel`),
  advancesCsv: (org: string, params: Params) =>
    apiRequest<Blob>('GET', `${base(org)}/advances/export.csv`, { ...opts(params), asBlob: true }),

  // expenses
  categories: (org: string, includeInactive: boolean, signal?: AbortSignal) =>
    apiGet<ExpenseCategory[]>(`${base(org)}/expense-categories`, opts({ include_inactive: includeInactive }, signal)),
  createCategory: (org: string, body: { name: string; description?: string | null; is_active: boolean }) =>
    apiPost<ExpenseCategory>(`${base(org)}/expense-categories`, body),
  updateCategory: (org: string, id: string, body: { name: string; description?: string | null; is_active: boolean }) =>
    apiPut<ExpenseCategory>(`${base(org)}/expense-categories/${id}`, body),
  expenses: (org: string, params: Params, signal?: AbortSignal) =>
    apiGet<Expense[]>(`${base(org)}/expenses`, opts(params, signal)),
  createExpense: (org: string, body: ExpenseFields & { branch_id: string; submit: boolean }) =>
    apiPost<Expense>(`${base(org)}/expenses`, body),
  updateExpense: (org: string, id: string, body: ExpenseFields) => apiPut<Expense>(`${base(org)}/expenses/${id}`, body),
  expenseAction: (org: string, id: string, action: 'submit' | 'verify' | 'admin-approve' | 'cancel') =>
    apiPost<Expense>(`${base(org)}/expenses/${id}/${action}`),
  rejectExpense: (org: string, id: string, reason: string) =>
    apiPost<Expense>(`${base(org)}/expenses/${id}/reject`, { reason }),
  payExpense: (org: string, id: string, body: Payment) => apiPost<Expense>(`${base(org)}/expenses/${id}/pay`, body),
  expensesCsv: (org: string, params: Params) =>
    apiRequest<Blob>('GET', `${base(org)}/expenses/export.csv`, { ...opts(params), asBlob: true }),
}

/** Save a CSV blob as a file in the browser. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

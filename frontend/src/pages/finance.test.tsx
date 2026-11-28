import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  BRANCH_1,
  ORG_ID,
  OWNER_PERMISSIONS,
  SESSION,
  branchPage,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'
import type { Expense, PayrollRunDetail } from '@/types/finance'

// These tests use a STUBBED API: they prove the screens, not the backend (the backend tests prove the rules).
const BASE = `/api/v1/organizations/${ORG_ID}`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const FIN_OWNER = [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  'payroll.read',
  'payroll.read_own',
  'salary.manage',
  'payroll.generate',
  'payroll.review',
  'payroll.approve',
  'payroll.finalize',
  'payroll.pay',
  'advance.read',
  'advance.approve',
  'advance.pay',
  'expense.create',
  'expense.read',
  'expense.approve',
  'expense.approve_any',
  'expense.pay',
  'expense.category.manage',
  'finance.configure',
]
const owner = membership('owner', null, FIN_OWNER)
const accountant = membership('accountant', null, [...BASIC, 'expense.read', 'expense.verify', 'expense.pay'])
const hr = membership('hr', null, [...BASIC, 'advance.read', 'advance.review'])
const manager = membership('branch_manager', BRANCH_1, [
  ...BASIC,
  'payroll.read',
  'payroll.generate',
  'payroll.review',
  'advance.read',
  'advance.approve',
  'advance.pay',
  'expense.create',
  'expense.read',
  'expense.approve',
  'expense.pay',
])
const staff = membership('staff', BRANCH_1, [...BASIC, 'payroll.read_own', 'advance.request'])
const frontDesk = membership('front_desk', BRANCH_1, [...BASIC, 'invoice.create', 'invoice.read', 'payment.record'])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const signedIn = () => makeAuthClient(SESSION)
const sent = (spy: ReturnType<typeof mockApi>, path: string, method = 'POST') =>
  spy.mock.calls
    .filter(
      ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
    )
    .map(([, init]) =>
      typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : undefined,
    )

function expense(over: Partial<Expense>): Expense {
  return {
    id: 'e1',
    branch_id: BRANCH_1,
    category_id: 'c1',
    category_name: 'Salon Supplies',
    title: 'Towels',
    description: null,
    amount: '3000.00',
    expense_date: '2026-11-10',
    payee: null,
    payment_method: null,
    reference_number: null,
    receipt_reference: null,
    notes: null,
    status: 'SUBMITTED',
    created_by: 'someone-else',
    created_at: '2026-11-10T10:00:00Z',
    submitted_at: '2026-11-10T10:00:00Z',
    decided_at: null,
    approval_basis: null,
    rejection_reason: null,
    paid_at: null,
    payment_date: null,
    payment_reference: null,
    decided_by: null,
    admin_approved_by: null,
    admin_approved_at: null,
    override_reason: null,
    ...over,
  }
}

function run(over: Partial<PayrollRunDetail> = {}): PayrollRunDetail {
  return {
    id: 'r1',
    branch_id: BRANCH_1,
    branch_name: 'First Test Branch',
    period_start: '2026-11-01',
    period_end: '2026-11-30',
    status: 'DRAFT',
    salary_divisor: 'calendar_days',
    processing_date: '2026-12-05',
    employee_count: 1,
    gross_total: '25000.00',
    unpaid_deduction_total: '0.00',
    advance_recovery_total: '5000.00',
    net_total: '20000.00',
    generated_at: '2026-11-19T10:00:00Z',
    reviewed_at: null,
    approved_at: null,
    rejected_at: null,
    rejection_reason: null,
    finalized_at: null,
    paid_at: null,
    payment_date: null,
    payment_method: null,
    payment_reference: null,
    payable_total: '20000.00',
    paid_total: '0.00',
    outstanding_total: '20000.00',
    employees_paid: 0,
    employees_outstanding: 1,
    paid_before_payment_records: false,
    warnings: ['Advance balance of 1000.00 is carried to a later payroll.'],
    lines: [
      {
        id: 'l1',
        run_id: 'r1',
        staff_id: 's1',
        staff_name: 'Test Employee',
        branch_id: BRANCH_1,
        period_start: '2026-11-01',
        status: 'included',
        monthly_salary: '25000.00',
        period_days: 30,
        employed_days: 30,
        paid_leave_days: 0,
        unpaid_leave_days: 0,
        absence_days: 0,
        half_days: 0,
        gross_earnings: '25000.00',
        unpaid_deduction: '0.00',
        advance_recovery: '5000.00',
        other_earnings: '0.00',
        other_deductions: '0.00',
        net_payable: '20000.00',
        breakdown: { divisor_days: 30 },
        adjustments: [],
        run_status: 'DRAFT',
        adjustment_total: '0.00',
        payable_amount: '20000.00',
        paid_amount: '0.00',
        outstanding_amount: '20000.00',
        payment_status: 'unpaid',
        legacy_paid_amount: '0.00',
        payments: [],
      },
    ],
    ...over,
  }
}

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([B1]),
    [`${BASE}/expense-categories`]: [
      { id: 'c1', name: 'Salon Supplies', description: null, is_active: true, in_use: false },
    ],
    ...extra,
  }
}

afterEach(() => vi.restoreAllMocks())

describe('finance navigation follows permissions', () => {
  it('shows the owner every finance screen', async () => {
    mockApi(backend([owner]))
    renderApp({ path: '/owner', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    for (const name of ['Finance', 'Expenses', 'Payroll', 'Salaries', 'Salary advances', 'Financial settings']) {
      expect(within(nav).getByRole('link', { name })).toBeInTheDocument()
    }
  })

  it('gives an employee only their own advances and payslips', async () => {
    mockApi(backend([staff]))
    renderApp({ path: '/staff', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'My advances' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'My payslips' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Payroll' })).not.toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Expenses' })).not.toBeInTheDocument()
  })

  it('keeps the front desk away from payroll, even by URL', async () => {
    mockApi(backend([frontDesk]))
    renderApp({ path: '/payroll', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })
})

describe('expenses', () => {
  it('lets the Accountant verify, and waits for the Admin above the limit before payment is offered', async () => {
    const spy = mockApi(
      backend([accountant], {
        [`${BASE}/expenses`]: [
          expense({ id: 'small', title: 'Towels' }),
          expense({
            id: 'big',
            title: 'New chair',
            amount: '7000.00',
            status: 'VERIFIED',
            approval_basis: 'needs_admin',
          }),
          expense({ id: 'ok', title: 'Soap', status: 'VERIFIED', approval_basis: 'within_limit' }),
        ],
        [`${BASE}/expenses/small/verify`]: () => json(expense({ id: 'small', status: 'VERIFIED' })),
      }),
    )
    const { user } = renderApp({ path: '/expenses', client: signedIn() })
    const small = (await screen.findByText('Towels')).closest('li')!
    const big = screen.getByText('New chair').closest('li')!
    const ok = screen.getByText('Soap').closest('li')!
    expect(within(big).getByText(/waiting for the Admin/i)).toBeInTheDocument()
    expect(within(big).queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
    expect(within(big).queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument() // only the Admin approves
    expect(within(ok).getByRole('button', { name: 'Record payment' })).toBeInTheDocument()
    await user.click(within(small).getByRole('button', { name: 'Verify' }))
    await waitFor(() => expect(sent(spy, `${BASE}/expenses/small/verify`)).toHaveLength(1))
  })

  it('lets the Admin approve a verified expense above the limit', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/expenses`]: [
          expense({
            id: 'big',
            title: 'New chair',
            amount: '7000.00',
            status: 'VERIFIED',
            approval_basis: 'needs_admin',
          }),
        ],
        [`${BASE}/expenses/big/admin-approve`]: () => json(expense({ id: 'big', status: 'VERIFIED' })),
      }),
    )
    const { user } = renderApp({ path: '/expenses', client: signedIn() })
    const big = (await screen.findByText('New chair')).closest('li')!
    await user.click(within(big).getByRole('button', { name: 'Approve (above limit)' }))
    await waitFor(() => expect(sent(spy, `${BASE}/expenses/big/admin-approve`)).toHaveLength(1))
  })

  it('never offers approval of your own expense', async () => {
    mockApi(
      backend([manager, accountant], {
        [`${BASE}/expenses`]: [expense({ id: 'own', title: 'My own', created_by: 'profile-1' })],
      }),
    )
    renderApp({ path: '/expenses', client: signedIn() })
    const own = (await screen.findByText('My own')).closest('li')!
    expect(within(own).queryByRole('button', { name: 'Verify' })).not.toBeInTheDocument()
    expect(within(own).getByRole('button', { name: 'Cancel expense' })).toBeInTheDocument()
  })

  it('records a draft expense and submits it in one step', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/expenses`]: (r: { method: string }) =>
          r.method === 'POST' ? json(expense({ id: 'new' }), 201) : json([]),
      }),
    )
    const { user } = renderApp({ path: '/expenses', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Record expense' }))
    const sheet = await screen.findByRole('dialog')
    await user.type(within(sheet).getByLabelText('What was it for?'), 'Shampoo bottles')
    await user.type(within(sheet).getByLabelText('Amount'), '1200.00')
    await user.type(within(sheet).getByLabelText('Receipt reference'), 'File A, page 3')
    await user.click(within(sheet).getByRole('button', { name: 'Save and submit' }))
    await waitFor(() => expect(sent(spy, `${BASE}/expenses`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/expenses`)[0]).toMatchObject({
      branch_id: BRANCH_1,
      category_id: 'c1',
      title: 'Shampoo bottles',
      amount: '1200.00',
      receipt_reference: 'File A, page 3',
      submit: true,
    })
  })

  it('needs a written reason to reject', async () => {
    const spy = mockApi(
      backend([accountant], {
        [`${BASE}/expenses`]: [expense({})],
        [`${BASE}/expenses/e1/reject`]: () => json(expense({ status: 'REJECTED' })),
      }),
    )
    const { user } = renderApp({ path: '/expenses', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Reject' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    expect(sent(spy, `${BASE}/expenses/e1/reject`)).toHaveLength(0)
    await user.type(within(dialog).getByLabelText('Reason'), 'wrong vendor')
    await user.click(within(dialog).getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(sent(spy, `${BASE}/expenses/e1/reject`)).toEqual([{ reason: 'wrong vendor' }]))
  })
})

describe('payroll', () => {
  it('shows the calculation and lets a manager submit a draft, but not approve', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/payroll/runs/r1`]: run(),
        [`${BASE}/payroll/runs/r1/submit`]: () => json(run({ status: 'REVIEWED' })),
      }),
    )
    const { user } = renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    expect(await screen.findByText('Test Employee')).toBeInTheDocument()
    expect(screen.getByText(/No statutory deductions/)).toBeInTheDocument()
    expect(screen.getByText(/carried to a later payroll/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve payroll' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Submit for approval' }))
    await waitFor(() => expect(sent(spy, `${BASE}/payroll/runs/r1/submit`)).toHaveLength(1))
  })

  it('asks before finalizing and sends one request', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: run({ status: 'APPROVED' }),
        [`${BASE}/payroll/runs/r1/finalize`]: () => json(run({ status: 'FINALIZED' })),
      }),
    )
    const { user } = renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Finalize' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/cannot be undone/)).toBeInTheDocument()
    expect(sent(spy, `${BASE}/payroll/runs/r1/finalize`)).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Finalize' }))
    await waitFor(() => expect(sent(spy, `${BASE}/payroll/runs/r1/finalize`)).toHaveLength(1))
  })
})

describe('payroll payments (per employee)', () => {
  const PAYMENT = {
    id: 'p1',
    run_id: 'r1',
    line_id: 'l1',
    staff_id: 's1',
    staff_name: 'Test Employee',
    branch_id: BRANCH_1,
    amount: '8000.00',
    payment_date: '2026-12-05',
    payment_method: 'bank_transfer' as const,
    payment_reference: 'UTR-77',
    recorded_by: 'u1',
    created_at: '2026-12-05T10:00:00Z',
  }
  const finalized = (over: Partial<PayrollRunDetail> = {}, line: Partial<PayrollRunDetail['lines'][number]> = {}) => {
    const base = run({ status: 'FINALIZED', finalized_at: '2026-12-01T10:00:00Z', ...over })
    return { ...base, lines: base.lines.map((l) => ({ ...l, run_status: base.status, ...line })) }
  }

  it('records a partial payment for one employee with an explicit amount', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: finalized(),
        [`${BASE}/payroll/lines/l1/payments`]: () => json(finalized({ status: 'PARTIALLY_PAID' }), 201),
      }),
    )
    const { user } = renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Record payment' }))
    const sheet = await screen.findByRole('dialog')
    const amount = within(sheet).getByLabelText('Amount paid (₹)')
    expect(amount).toHaveValue('20000.00') // defaults to what is still payable
    await user.clear(amount)
    await user.type(amount, '8000.00')
    await user.type(within(sheet).getByLabelText(/^Reference/), 'UTR-77')
    await user.click(within(sheet).getByRole('button', { name: 'Record payment' }))
    await waitFor(() => expect(sent(spy, `${BASE}/payroll/lines/l1/payments`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/payroll/lines/l1/payments`)[0]).toMatchObject({
      amount: '8000.00',
      payment_method: 'cash',
      payment_reference: 'UTR-77',
    })
    // paying the whole run at once is a different, separate action
    expect(sent(spy, `${BASE}/payroll/runs/r1/pay`)).toHaveLength(0)
  })

  it('shows paid, outstanding and the payment records of a partly paid payroll', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: finalized(
          { status: 'PARTIALLY_PAID', paid_total: '8000.00', outstanding_total: '12000.00' },
          {
            paid_amount: '8000.00',
            outstanding_amount: '12000.00',
            payment_status: 'partially_paid',
            payments: [PAYMENT],
          },
        ),
      }),
    )
    renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    const payments = await screen.findByRole('list', { name: 'Payments' })
    expect(within(payments).getByText(/UTR-77/)).toBeInTheDocument()
    expect(within(payments).getByText(/2026-12-05/)).toBeInTheDocument()
    expect(screen.getAllByText('Partly paid').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: "Pay everyone's outstanding balance" })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record payment' })).toBeInTheDocument()
  })

  it('offers no payment action once everyone is paid in full', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: finalized(
          {
            status: 'PAID',
            paid_total: '20000.00',
            outstanding_total: '0.00',
            employees_paid: 1,
            employees_outstanding: 0,
          },
          { paid_amount: '20000.00', outstanding_amount: '0.00', payment_status: 'paid', payments: [PAYMENT] },
        ),
      }),
    )
    renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    expect(await screen.findByText('Paid in full')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: "Pay everyone's outstanding balance" })).not.toBeInTheDocument()
  })

  it('offers no payment action to a manager (payroll.pay belongs to the owner)', async () => {
    mockApi(backend([manager], { [`${BASE}/payroll/runs/r1`]: finalized() }))
    renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    expect(await screen.findByText('Test Employee')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: "Pay everyone's outstanding balance" })).not.toBeInTheDocument()
  })

  it('shows a payroll paid before payment records as paid, with nothing outstanding and no invented payments', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: finalized(
          {
            status: 'PAID',
            paid_total: '20000.00',
            outstanding_total: '0.00',
            employees_paid: 1,
            employees_outstanding: 0,
            paid_before_payment_records: true,
            payment_date: '2026-02-03',
            payment_method: 'bank_transfer',
            payment_reference: 'LEGACY-1',
          },
          {
            paid_amount: '20000.00',
            legacy_paid_amount: '20000.00',
            outstanding_amount: '0.00',
            payment_status: 'paid',
          },
        ),
      }),
    )
    renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    expect(await screen.findByText(/paid before individual payment records existed/)).toBeInTheDocument()
    expect(screen.getByText(/2026-02-03 · bank_transfer · LEGACY-1/)).toBeInTheDocument()
    expect(screen.getByText('Paid in full')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Payments' })).not.toBeInTheDocument() // no payment rows were invented
    expect(screen.queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
  })

  it('shows half-day deductions and the daily-rate rule on the calculation', async () => {
    const base = finalized()
    mockApi(
      backend([owner], {
        [`${BASE}/payroll/runs/r1`]: {
          ...base,
          lines: base.lines.map((l) => ({
            ...l,
            half_days: 2,
            unpaid_deduction: '967.74',
            breakdown: {
              divisor_days: 31,
              half_days: 2,
              half_day_deduction: '967.74',
              unpaid_dates: [
                { date: '2026-01-07', kind: 'half_day', daily_rate: '967.74', fraction: '0.5', deduction: '483.87' },
                { date: '2026-01-08', kind: 'half_day', daily_rate: '967.74', fraction: '0.5', deduction: '483.87' },
              ],
            },
          })),
        },
      }),
    )
    renderApp({ path: '/payroll/runs/r1', client: signedIn() })
    expect(await screen.findByText('Half-day deduction')).toBeInTheDocument()
    expect(screen.getAllByText('₹967.74').length).toBeGreaterThan(0)
    expect(screen.getByText(/2026-01-07 \(half day\), 2026-01-08 \(half day\)/)).toBeInTheDocument()
    expect(screen.getByText(/An unpaid half day deducts half of it/)).toBeInTheDocument()
  })

  it('shows an employee their own payslip with payments and the half-day deduction', async () => {
    mockApi(
      backend([staff], {
        [`${BASE}/payroll/my`]: [
          {
            ...finalized().lines[0],
            half_days: 1,
            unpaid_deduction: '483.87',
            breakdown: { half_day_deduction: '483.87' },
            paid_amount: '8000.00',
            outstanding_amount: '12000.00',
            payment_status: 'partially_paid',
            payments: [PAYMENT],
          },
        ],
      }),
    )
    renderApp({ path: '/my/payslips', client: signedIn() })
    expect(await screen.findByText('Half-day deduction')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Payments' })).getByText(/UTR-77/)).toBeInTheDocument()
    expect(screen.getByText('₹12,000.00')).toBeInTheDocument() // outstanding
    expect(screen.queryByRole('button', { name: 'Record payment' })).not.toBeInTheDocument()
  })
})

describe('advances and settings', () => {
  it('lets HR review an advance; only the Admin approves it afterwards', async () => {
    const adv = (over: object) => ({
      id: 'a1',
      staff_id: 's1',
      staff_name: 'Test Employee',
      branch_id: BRANCH_1,
      requested_by: 'someone-else',
      amount_requested: '2000.00',
      amount_approved: null,
      reason: 'family',
      notes: null,
      request_date: '2026-11-10',
      target_period: '2026-11-01',
      status: 'REQUESTED',
      decided_at: null,
      rejection_reason: null,
      paid_amount: null,
      payment_date: null,
      payment_method: null,
      recovered_amount: '0.00',
      outstanding: '0.00',
      created_at: '2026-11-10T10:00:00Z',
      ...over,
    })
    const spy = mockApi(
      backend([hr], {
        [`${BASE}/advances`]: [adv({}), adv({ id: 'a2', staff_name: 'Second Employee', status: 'REVIEWED' })],
        [`${BASE}/advances/summary`]: { total: 2, requested: 1, approved: 0, rejected: 0, outstanding_amount: '0.00' },
        [`${BASE}/advances/a1/review`]: () => json(adv({ status: 'REVIEWED' })),
      }),
    )
    const { user } = renderApp({ path: '/advances', client: signedIn() })
    const first = (await screen.findByText('Test Employee')).closest('li')!
    const second = screen.getByText('Second Employee').closest('li')!
    expect(within(first).queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(within(second).getByText(/waiting for the Admin/i)).toBeInTheDocument()
    await user.click(within(first).getByRole('button', { name: 'Review' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Your note for the Admin'), 'checked attendance')
    await user.click(within(dialog).getByRole('button', { name: 'Review' }))
    await waitFor(() => expect(sent(spy, `${BASE}/advances/a1/review`)).toEqual([{ note: 'checked attendance' }]))
  })

  it('lets an employee request an advance', async () => {
    const spy = mockApi(
      backend([staff], {
        [`${BASE}/advances/my`]: [],
        [`${BASE}/advances`]: () => json({ id: 'a1' }, 201),
      }),
    )
    const { user } = renderApp({ path: '/my/advances', client: signedIn() })
    await user.type(await screen.findByLabelText('Amount (₹)'), '5000.00')
    await user.type(screen.getByLabelText('Why do you need it?'), 'family need')
    await user.click(screen.getByRole('button', { name: 'Request an advance' }))
    await waitFor(() => expect(sent(spy, `${BASE}/advances`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/advances`)[0]).toMatchObject({ amount: '5000.00', reason: 'family need' })
  })

  it('saves the owner settings with empty limits as "no limit"', async () => {
    const settings = {
      organization: {
        payroll_processing_day: null,
        salary_divisor: 'calendar_days',
        manager_expense_limit: '5000.00',
        allow_self_approval: false,
        advance_limit_percent: null,
        reorder_manager_limit: '2500.00', // set by the Admin: saving other fields must not clear it
        discount_limit_percent: null,
        refund_limit_amount: null,
      },
      branches: [],
    }
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/finance/settings`]: (r: { method: string }) => json(settings, r.method === 'PUT' ? 200 : 200),
      }),
    )
    const { user } = renderApp({ path: '/finance/settings', client: signedIn() })
    const day = await screen.findByLabelText('Payroll processing day of the month')
    await user.type(day, '7')
    const limit = screen.getByLabelText('Manager expense approval limit (₹)')
    await user.clear(limit)
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent(spy, `${BASE}/finance/settings`, 'PUT')).toHaveLength(1))
    expect(sent(spy, `${BASE}/finance/settings`, 'PUT')[0]).toEqual({
      payroll_processing_day: 7,
      salary_divisor: 'calendar_days',
      manager_expense_limit: null,
      allow_self_approval: false,
      advance_limit_percent: null,
      reorder_manager_limit: '2500.00',
    })
  })
})

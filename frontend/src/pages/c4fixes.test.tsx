import { cleanup, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  BRANCH_1,
  ORG_ID,
  SESSION,
  branchPage,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'

// STUBBED API: these tests prove what the screens show and ask; the backend tests prove who may do what.
const BASE = `/api/v1/organizations/${ORG_ID}`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const signedIn = () => makeAuthClient(SESSION)
const backend = (who: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) => ({
  '/api/v1/me': makeMe(who),
  [`${BASE}/branches`]: branchPage([B1]),
  ...extra,
})
const calls = (spy: ReturnType<typeof mockApi>, path: string, method: string) =>
  spy.mock.calls.filter(
    ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
  )

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const leave = (over: Record<string, unknown> = {}) => ({
  id: 'leave-1',
  staff_id: 's1',
  staff_name: 'Asha',
  leave_type_id: 't1',
  leave_type_name: 'Casual',
  start_date: '2026-12-01',
  end_date: '2026-12-02',
  reason: null,
  attachment_reference: null,
  status: 'MANAGER_APPROVED',
  decided_by: null,
  decided_at: null,
  manager_comment: null,
  created_at: '2026-11-20T10:00:00Z',
  first_decided_by: 'm1',
  first_decided_at: '2026-11-21T10:00:00Z',
  first_comment: 'fine by me',
  booking_clashes: 3,
  ...over,
})
const leaveBackend = (who: ReturnType<typeof membership>[], item: Record<string, unknown>) =>
  backend(who, {
    [`${BASE}/leave-requests`]: { items: [item], total: 1, limit: 25, offset: 0 },
    [`${BASE}/leave-types`]: [],
    [`${BASE}/leave-requests/leave-1/decision`]: () => new Response(JSON.stringify(item), { status: 200 }),
  })

describe('two-step leave', () => {
  const manager = membership('branch_manager', BRANCH_1, [...BASIC, 'leave.read', 'leave.approve'])
  const hr = membership('hr', null, [...BASIC, 'leave.read', 'leave.final'])

  it('tells the approver about open bookings and offers the final decision only to HR or the Admin', async () => {
    mockApi(leaveBackend([hr], leave()))
    renderApp({ path: '/leave-approvals', client: signedIn() })
    expect(
      await screen.findByText('3 open bookings fall inside these dates and need a new stylist or a change.'),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Waiting for HR or the Admin').length).toBeGreaterThan(0)
    expect(screen.getByText(/First step approved: “fine by me”/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    cleanup()
    vi.restoreAllMocks()
    // the Manager did the first step; the final decision is not theirs
    mockApi(leaveBackend([manager], leave()))
    renderApp({ path: '/leave-approvals', client: signedIn() })
    await screen.findByText(/First step approved/)
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })

  it('lets the Manager take the first step on a waiting request and says it is only the first step', async () => {
    const spy = mockApi(
      leaveBackend([manager], leave({ status: 'PENDING', first_decided_at: null, booking_clashes: 0 })),
    )
    const { user } = renderApp({ path: '/leave-approvals', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Approve as the first step?')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(calls(spy, `${BASE}/leave-requests/leave-1/decision`, 'POST')).toHaveLength(1))
  })
})

describe('salary drafts', () => {
  const salary = (over: Record<string, unknown> = {}) => ({
    id: 'sal-1',
    staff_id: 's1',
    staff_name: 'Asha',
    branch_id: BRANCH_1,
    monthly_salary: '31000.00',
    effective_from: '2031-05-01',
    effective_to: null,
    status: 'draft',
    notes: null,
    created_at: '2026-11-20T10:00:00Z',
    ...over,
  })
  const common = [...BASIC, 'payroll.read']
  const hr = membership('hr', BRANCH_1, [...common, 'salary.draft'])
  const owner = membership('owner', null, [...common, 'salary.manage', 'salary.draft'])
  const salaries = (who: ReturnType<typeof membership>[]) =>
    backend(who, {
      [`${BASE}/salaries`]: [salary()],
      [`${BASE}/staff`]: { items: [], total: 0, limit: 200, offset: 0 },
      [`${BASE}/salaries/sal-1/approve`]: () =>
        new Response(JSON.stringify(salary({ status: 'active' })), { status: 200 }),
    })

  it('shows HR a proposal that waits, with no way to approve it', async () => {
    mockApi(salaries([hr]))
    renderApp({ path: '/payroll/salaries', client: signedIn() })
    expect(await screen.findByText('Waiting for the Admin')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Propose salary' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })

  it('lets the Admin approve a draft', async () => {
    const spy = mockApi(salaries([owner]))
    const { user } = renderApp({ path: '/payroll/salaries', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(calls(spy, `${BASE}/salaries/sal-1/approve`, 'POST')).toHaveLength(1))
  })
})

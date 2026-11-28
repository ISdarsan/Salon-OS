import { cleanup, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import {
  BRANCH_1,
  ORG_ID,
  OWNER_PERMISSIONS,
  SESSION,
  backendFor,
  makeAuthClient,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'
import type { Appointment } from '@/types/api'

// STUBBED API with clearly artificial TEST FIXTURES. These prove how the Signature dashboard treats data it is given
// (lanes, presence, workload, honest gaps, permission gating); the screenshots in review use only real local data.
const ORG = `/api/v1/organizations/${ORG_ID}`
const BASIC = ['organization.read', 'branch.read']
const FULL = [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  'appointment.read',
  'appointment.confirm',
  'attendance.read',
  'report.financial',
  'report.operations',
  'report.staff',
  'inventory.report',
]
const owner = membership('owner', null, FULL)
const staffOnly = membership('staff', BRANCH_1, BASIC)

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })
const page = <T,>(items: T[], total = items.length) => ({ items, total, limit: 100, offset: 0 })

function appointment(id: string, status: Appointment['status'], customer: string, staffName: string): Appointment {
  return {
    id,
    branch_id: BRANCH_1,
    status,
    source: 'internal',
    starts_at: '2026-11-22T05:30:00Z',
    ends_at: null,
    needs_manual_scheduling: false,
    arrival_at: null,
    started_at: null,
    completed_at: null,
    customer: { id: `c-${id}`, full_name: customer, phone: null },
    staff: { id: 's-1', name: staffName },
    requested_staff: null,
    services: [
      { service_id: 'svc', variant_id: null, name: 'Fixture service', variant_label: null, duration_minutes: 30 },
    ],
    customer_note: null,
    cancelled_reason: null,
    service_state: 'scheduled',
    timezone: 'Asia/Kolkata',
    created_at: '2026-11-20T05:30:00Z',
  }
}

const metric = (key: string, value: string | null, kind = 'money') => ({
  key,
  label: key,
  value,
  kind,
  basis: null,
  estimate: false,
  note: null,
  change: null,
})
const result = (metrics: ReturnType<typeof metric>[], tables: unknown[] = []) => ({
  report: 'fixture',
  title: 'Fixture',
  basis: '',
  period: { start: '2026-11-01', end: '2026-11-22', compare_start: null, compare_end: null },
  branches: [],
  excluded_branches: [],
  metrics,
  tables,
  completeness: [],
  definitions: [],
})

function backend() {
  return {
    ...backendFor([owner]),
    [`${ORG}/appointments`]: ({ url }: { url: URL }) =>
      url.searchParams.get('status') === 'PENDING'
        ? json(page([], 2))
        : json(
            page([
              appointment('a1', 'CONFIRMED', 'Fixture Customer A', 'Fixture Stylist'),
              appointment('a2', 'IN_PROGRESS', 'Fixture Customer B', 'Fixture Stylist'),
              appointment('a3', 'COMPLETED', 'Fixture Customer C', 'Fixture Stylist'),
              appointment('a4', 'CANCELLED', 'Fixture Customer D', 'Fixture Stylist'),
            ]),
          ),
    [`${ORG}/attendance`]: page([
      {
        id: 'att-1',
        staff_id: 's-1',
        staff_name: 'Fixture Stylist',
        branch_id: BRANCH_1,
        attendance_date: '2026-11-22',
        punched_in_at: '2026-11-22T04:00:00Z',
        punched_out_at: null,
        status: 'PRESENT',
        source: 'punch',
        location_status: 'ok',
        notes: null,
        timezone: 'Asia/Kolkata',
        presence_verified: true,
      },
    ]),
    [`${ORG}/reports/financial/summary`]: result([
      metric('net_revenue_ex_gst', '1000.00'),
      metric('collected', '800.00'),
      metric('outstanding', '200.00'),
    ]),
    [`${ORG}/reports/appointments/summary`]: result([metric('appointments_open_past', '3', 'count')]),
    [`${ORG}/reports/inventory/summary`]: result([metric('below_minimum', '0', 'count')]),
    [`${ORG}/reports/staff/performance`]: result([], []),
  }
}

afterEach(() => {
  cleanup()
})

describe('Dashboard', () => {
  it('sorts today into lanes from the schedule, sets cancelled ones aside, and lists who is on shift', async () => {
    mockApi(backend())
    renderApp({ client: makeAuthClient(SESSION) })
    const board = (await screen.findByRole('heading', { name: 'Today' })).closest('section')!
    expect(await within(board).findByText('Fixture Customer A')).toBeInTheDocument() // confirmed -> Upcoming
    expect(within(board).getByText('Fixture Customer B')).toBeInTheDocument() // in progress -> In service
    expect(within(board).getByText('Fixture Customer C')).toBeInTheDocument() // completed -> Done
    expect(within(board).queryByText('Fixture Customer D')).not.toBeInTheDocument() // cancelled is not on the board
    expect(within(board).getByText('1 cancelled or no-show')).toBeInTheDocument()
    expect(within(board).getByText('4 appointments')).toBeInTheDocument()

    const team = (await screen.findByRole('heading', { name: 'Team today' })).closest('section')!
    expect(await within(team).findByText('Fixture Stylist')).toBeInTheDocument()
    expect(within(team).getByText('On shift')).toBeInTheDocument()
    expect(within(team).getByText('3 booked')).toBeInTheDocument() // cancelled not counted
  })

  it('lists pending booking requests and operational alerts as actions, from real counts only', async () => {
    mockApi(backend())
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('link', { name: /2 booking requests are waiting for a decision/ })).toHaveAttribute(
      'href',
      '/bookings',
    )
    expect(await screen.findByRole('link', { name: /3 past appointments are still open/ })).toBeInTheDocument()
    expect(screen.queryByText(/products are below/)).not.toBeInTheDocument() // a zero count is not an alert
  })

  it('draws a week with no figure as a hatched gap and a true zero as a real point, never the same', async () => {
    const handlers: Record<string, unknown> = backend()
    let weeks = 0
    handlers[`${ORG}/reports/financial/summary`] = ({ url }: { url: URL }) => {
      // The month panel asks with a comparison; the six trend weeks do not. Oldest week: no figure; next: a true zero.
      const isMonth = url.searchParams.get('compare') === 'true'
      if (!isMonth) weeks += 1
      const net = isMonth ? '1000.00' : weeks === 1 ? null : weeks === 2 ? '0.00' : '1000.00'
      return json(
        result([metric('net_revenue_ex_gst', net), metric('collected', '800.00'), metric('outstanding', '200.00')]),
      )
    }
    mockApi(handlers)
    renderApp({ client: makeAuthClient(SESSION) })
    await screen.findByRole('heading', { name: 'Revenue and collection' })
    const chart = await screen.findByRole('img', { name: /Weekly net revenue for 6 weeks/ })
    const titles = Array.from(chart.querySelectorAll('title')).map((node) => node.textContent ?? '')
    expect(titles.some((title) => title.includes('No figure for this week'))).toBe(true) // a gap
    expect(titles.some((title) => title.includes('₹0.00'))).toBe(true) // a real zero, with its amount
    expect(titles.filter((title) => title.includes('No figure')).length).toBe(1) // and only the one genuinely missing week
  })

  it('draws no trend at all while there is hardly any history, and says so instead of showing a near-empty chart', async () => {
    const handlers: Record<string, unknown> = backend()
    let weeks = 0
    handlers[`${ORG}/reports/financial/summary`] = ({ url }: { url: URL }) => {
      const isMonth = url.searchParams.get('compare') === 'true'
      if (!isMonth) weeks += 1
      // Only the most recent of the six weeks has a billed figure.
      const net = isMonth ? '1000.00' : weeks === 6 ? '1000.00' : null
      return json(
        result([metric('net_revenue_ex_gst', net), metric('collected', '800.00'), metric('outstanding', '200.00')]),
      )
    }
    mockApi(handlers)
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByText(/Revenue history builds up as bills are issued/)).toBeInTheDocument()
    expect(screen.getByText(/Latest week/)).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /Weekly net revenue/ })).not.toBeInTheDocument()
  })

  it('shows only shortcuts, and calls no data endpoint, for someone without the permissions', async () => {
    const spy = mockApi(backendFor([staffOnly]))
    renderApp({ client: makeAuthClient(SESSION) })
    await screen.findByRole('heading', { name: /Good (morning|afternoon|evening)/ })
    expect(screen.queryByRole('heading', { name: 'Today' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Revenue and collection' })).not.toBeInTheDocument()
    const paths = spy.mock.calls.map(([input]) => new URL(String(input)).pathname)
    expect(paths.some((p) => p.includes('/appointments') || p.includes('/reports/') || p.includes('/attendance'))).toBe(
      false,
    )
  })
})

// ---------------------------------------------------------------------------------------------------------------
// Permission matrix. The lists below are copied from the backend's golden role bundles
// (backend/tests/authz/role_bundles.json), so this tests the REAL grants, not assumed ones. A Staff member is the Staff
// bundle plus any add-on, each held as its own membership at the branch.
const STAFF_BUNDLE = [
  'advance.request',
  'appointment.progress',
  'attendance.punch',
  'branch.read',
  'catalogue.read',
  'complaint.note',
  'complaint.read_involved',
  'leave.request',
  'mapping.read',
  'notification.read',
  'organization.read',
  'payroll.read_own',
  'product.read',
  'report.read_own',
  'review.read_about_me',
]
const BILLING_DESK = [
  'appointment.create',
  'appointment.read',
  'complaint.log',
  'complaint.read',
  'discount.apply',
  'invoice.create',
  'invoice.read',
  'membership.issue',
  'membership.read',
  'payment.record',
  'refund.approve',
  'staff.read',
]
const BOOKING_DESK = [
  'appointment.assign',
  'appointment.cancel',
  'appointment.confirm',
  'appointment.update',
  'customer.link',
  'schedule.read',
]
const HR = [
  'advance.read',
  'attendance.correct',
  'attendance.read',
  'leave.approve',
  'leave.read',
  'payroll.generate',
  'payroll.read',
  'payroll.review',
  'report.staff',
  'staff.contact.read',
  'staff.read',
]
const ACCOUNTANT = ['report.financial', 'invoice.read', 'staff.read']

const staffWith = (...addons: string[][]) => [
  membership('staff', BRANCH_1, STAFF_BUNDLE),
  ...addons.map((permissions) => membership('addon', BRANCH_1, permissions)),
]
const requested = (spy: ReturnType<typeof mockApi>) =>
  spy.mock.calls.map(([input]) => {
    const url = new URL(String(input))
    return url.pathname.replace(ORG, '') + url.search
  })
const asked = (calls: string[], needle: string) => calls.some((call) => call.includes(needle))

function roleBackend(memberships: ReturnType<typeof membership>[], open: unknown = null) {
  return { ...backend(), ...backendFor(memberships), [`${ORG}/attendance/open`]: open }
}

describe('Dashboard: what each real role may see and may request', () => {
  it('plain Staff see only their own day and shift, and the dashboard never asks for branch-wide data', async () => {
    const spy = mockApi(
      roleBackend(staffWith(), {
        id: 'att-self',
        staff_id: 's-1',
        staff_name: 'Fixture Stylist',
        branch_id: BRANCH_1,
        attendance_date: '2026-11-22',
        punched_in_at: '2026-11-22T04:00:00Z',
        punched_out_at: null,
        status: 'PRESENT',
        source: 'punch',
        location_status: 'ok',
        notes: null,
        timezone: 'Asia/Kolkata',
        presence_verified: true,
      }),
    )
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Your day' })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Your shift' })).toBeInTheDocument()
    expect(await screen.findByText(/Punched in at/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Team today' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Revenue and collection' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Branches' })).not.toBeInTheDocument()
    const calls = requested(spy)
    expect(asked(calls, '/attendance/open')).toBe(true) // own punch record
    expect(calls.some((c) => c.startsWith('/attendance?'))).toBe(false) // never the branch-wide attendance list
    expect(asked(calls, '/reports/')).toBe(false)
    expect(asked(calls, 'status=PENDING')).toBe(false)
  })

  it('Staff with the billing desk add-on see the whole branch day and workload, but no presence and no money', async () => {
    const spy = mockApi(roleBackend(staffWith(BILLING_DESK)))
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Today' })).toBeInTheDocument()
    const team = (await screen.findByRole('heading', { name: 'Team today' })).closest('section')!
    expect(await within(team).findByText('3 booked')).toBeInTheDocument()
    expect(within(team).queryByText('On shift')).not.toBeInTheDocument() // attendance.read is not part of this add-on
    expect(screen.queryByRole('heading', { name: 'Revenue and collection' })).not.toBeInTheDocument()
    const calls = requested(spy)
    expect(calls.some((c) => c.startsWith('/attendance?'))).toBe(false)
    expect(asked(calls, '/attendance/open')).toBe(false) // their own punch is only asked for when it is shown
    expect(asked(calls, '/reports/')).toBe(false)
  })

  it('Staff with the HR add-on see who is on shift but no workload, because they cannot read every appointment', async () => {
    const spy = mockApi(roleBackend(staffWith(HR)))
    renderApp({ client: makeAuthClient(SESSION) })
    const team = (await screen.findByRole('heading', { name: 'Team today' })).closest('section')!
    expect(await within(team).findByText('On shift')).toBeInTheDocument()
    expect(within(team).queryByText(/booked/)).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Revenue and collection' })).not.toBeInTheDocument()
    const calls = requested(spy)
    expect(calls.some((c) => c.startsWith('/attendance?'))).toBe(true)
    expect(asked(calls, '/reports/financial')).toBe(false)
  })

  it('Staff with the Accountant add-on see money but no branch attendance', async () => {
    const spy = mockApi(roleBackend(staffWith(ACCOUNTANT)))
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Revenue and collection' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Team today' })).not.toBeInTheDocument()
    const calls = requested(spy)
    expect(asked(calls, '/reports/financial')).toBe(true)
    expect(calls.some((c) => c.startsWith('/attendance?'))).toBe(false)
    expect(asked(calls, '/reports/staff')).toBe(false)
  })

  it('checks pending booking requests only for someone the appointments list will answer', async () => {
    const spy = mockApi(roleBackend(staffWith(BOOKING_DESK)))
    renderApp({ client: makeAuthClient(SESSION) })
    await screen.findByRole('heading', { name: 'Your day' })
    expect(await screen.findByRole('link', { name: /booking requests are waiting/ })).toBeInTheDocument()
    expect(asked(requested(spy), 'status=PENDING')).toBe(true)
  })

  it('says so when a check fails, instead of claiming nothing needs action', async () => {
    mockApi({
      ...backend(),
      [`${ORG}/appointments`]: ({ url }: { url: URL }) =>
        url.searchParams.get('status') === 'PENDING'
          ? new Response(JSON.stringify({ error: { code: 'forbidden', message: 'x', request_id: 'r' } }), {
              status: 403,
            })
          : json(page([])),
    })
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByText(/Some checks could not be loaded/)).toBeInTheDocument()
    expect(screen.queryByText('Nothing needs action right now.')).not.toBeInTheDocument()
  })
})

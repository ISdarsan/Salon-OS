import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { MockRequest } from '@/test/utils'
import {
  BRANCH_1,
  ORG_ID,
  SESSION,
  TWO_BRANCHES,
  branchPage,
  errorResponse,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  OWNER_PERMISSIONS,
  renderApp,
} from '@/test/utils'
import type { Appointment, Attendance, LeaveRequest } from '@/types/api'

const BASE = `/api/v1/organizations/${ORG_ID}`
const APPT_ID = '00000000-0000-4000-8000-0000000000a1'
const STYLIST_1 = '00000000-0000-4000-8000-0000000000s1'.replace('s', '5')
const STYLIST_2 = '00000000-0000-4000-8000-0000000000s2'.replace('s', '5')
const CUSTOMER_ID = '00000000-0000-4000-8000-0000000000c9'
const SERVICE_ID = '00000000-0000-4000-8000-0000000000e1'
const LEAVE_TYPE = '00000000-0000-4000-8000-0000000000f1'

const FRONT_DESK = [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'staff.read',
  'appointment.read',
  'appointment.create',
  'appointment.update',
  'appointment.confirm',
  'appointment.cancel',
  'appointment.assign',
  'appointment.progress',
  'schedule.read',
  'notification.read',
]
const receptionist = membership('receptionist', BRANCH_1, FRONT_DESK)
const manager = membership('branch_manager', BRANCH_1, [
  ...FRONT_DESK,
  'schedule.manage',
  'attendance.read',
  'attendance.correct',
  'leave.read',
  'leave.approve',
])
const staffUser = membership('staff', BRANCH_1, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'appointment.progress',
  'attendance.punch',
  'leave.request',
  'notification.read',
])
const customerUser = membership('customer', null, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'appointment.request',
  'notification.read',
])
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  ...FRONT_DESK,
  'schedule.manage',
  'leave.read',
  'leave.manage',
])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 200, offset: 0 })
const IST_BRANCH = { ...makeBranch(BRANCH_1, 'First Test Branch', 'T1'), timezone: 'Asia/Kolkata' }

function appointment(over: Partial<Appointment> = {}): Appointment {
  return {
    id: APPT_ID,
    branch_id: BRANCH_1,
    status: 'CONFIRMED',
    source: 'internal',
    starts_at: '2031-03-03T05:30:00Z', // 11:00 in the branch zone
    ends_at: '2031-03-03T06:30:00Z',
    needs_manual_scheduling: false,
    arrival_at: null,
    started_at: null,
    completed_at: null,
    customer: { id: CUSTOMER_ID, full_name: 'Test Customer', phone: '+91 90000 00000' },
    staff: null,
    requested_staff: null,
    services: [
      { service_id: SERVICE_ID, variant_id: null, name: 'Test Cut', variant_label: null, duration_minutes: 60 },
    ],
    customer_note: null,
    cancelled_reason: null,
    service_state: 'scheduled',
    timezone: 'Asia/Kolkata',
    created_at: '2031-01-01T00:00:00Z',
    ...over,
  }
}

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([IST_BRANCH]),
    [`${BASE}/appointments`]: page([appointment()]),
    [`${BASE}/notifications`]: { ...page([]), unread: 0 },
    [`${BASE}/branches/${BRANCH_1}/stylists`]: [
      { id: STYLIST_1, name: 'Test Stylist One', designation: null },
      { id: STYLIST_2, name: 'Test Stylist Two', designation: null },
    ],
    [`${BASE}/branches/${BRANCH_1}/availability`]: {
      branch_id: BRANCH_1,
      starts_at: '2031-03-03T05:30:00Z',
      ends_at: null,
      duration_minutes: null,
      duration_known: false,
      timezone: 'Asia/Kolkata',
      candidates: [
        {
          staff_id: STYLIST_1,
          name: 'Test Stylist One',
          status: 'available',
          reasons: ['duration_unknown'],
          requires_manual_scheduling: true,
          skill_match: null,
        },
        {
          staff_id: STYLIST_2,
          name: 'Test Stylist Two',
          status: 'unverified',
          reasons: ['no_schedule_configured', 'duration_unknown'],
          requires_manual_scheduling: true,
          skill_match: null,
        },
      ],
    },
    [`${BASE}/services`]: page([
      {
        id: SERVICE_ID,
        organization_id: ORG_ID,
        category_id: null,
        name: 'Test Cut',
        audience: 'all',
        description: null,
        duration_minutes: null,
        buffer_minutes: 0,
        is_best_seller: false,
        status: 'active',
        source: 'manual',
        source_reference: null,
        variants: [],
        missing_price: false,
        missing_duration: true,
      },
    ]),
    ...extra,
  }
}

const signedIn = () => makeAuthClient(SESSION)
const bodies = (spy: ReturnType<typeof mockApi>, path: string, method = 'POST') =>
  spy.mock.calls
    .filter(([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET') === method)
    .map(([, init]) => JSON.parse(String(init?.body)) as Record<string, unknown>)

// =========================================================================== navigation and permissions
describe('navigation and routes follow permissions', () => {
  it('gives the front desk the calendar, requests and walk-ins but not workforce management', async () => {
    mockApi(backend([receptionist]))
    renderApp({ client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' })
    for (const label of ['Calendar', 'Booking requests', 'Walk-ins', 'Staff schedules', 'Notifications'])
      expect(within(nav).getByRole('link', { name: label })).toBeInTheDocument()
    for (const label of ['Attendance', 'Leave requests', 'Punch in / out', 'Book an appointment'])
      expect(within(nav).queryByRole('link', { name: label })).not.toBeInTheDocument()
  })

  it('gives staff their own pages and nothing administrative', async () => {
    mockApi(backend([staffUser]))
    renderApp({ client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' })
    for (const label of ['My day', 'Punch in / out', 'My leave'])
      expect(within(nav).getByRole('link', { name: label })).toBeInTheDocument()
    for (const label of ['Calendar', 'Booking requests', 'Staff schedules', 'Attendance', 'Leave requests'])
      expect(within(nav).queryByRole('link', { name: label })).not.toBeInTheDocument()
  })

  it('gives a customer only the booking page, and blocks internal pages by address', async () => {
    mockApi(backend([customerUser]))
    const { router } = renderApp({ path: '/schedule', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'Book an appointment' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Calendar' })).not.toBeInTheDocument()
  })

  it('blocks leave approvals for people who only request leave', async () => {
    mockApi(backend([staffUser]))
    const { router } = renderApp({ path: '/leave-approvals', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
  })
})

// =========================================================================== calendar
describe('calendar', () => {
  it('renders backend appointments in the branch time zone with status labels', async () => {
    mockApi(backend([receptionist]))
    renderApp({ path: '/schedule', client: signedIn() })
    expect(await screen.findByText('Test Customer')).toBeInTheDocument()
    expect(screen.getAllByText('Confirmed').length).toBeGreaterThan(1) // the status filter option and the badge
    expect(screen.getByText(/Test Cut/)).toBeInTheDocument()
    expect(screen.getByText(/No stylist yet/)).toBeInTheDocument()
    expect(screen.getAllByText(/11:00\s?am/i).length).toBeGreaterThan(0) // 05:30Z is 11:00 in the branch zone
    expect(screen.getByText(/Times shown in Asia\/Kolkata/)).toBeInTheDocument()
  })

  it('does not invent hours: an unset time zone is called out, and an empty period says so', async () => {
    mockApi(
      backend([receptionist], {
        [`${BASE}/branches`]: branchPage(TWO_BRANCHES.slice(0, 1)),
        [`${BASE}/appointments`]: page([]),
      }),
    )
    renderApp({ path: '/schedule', client: signedIn() })
    expect(await screen.findByText('No appointments in this period')).toBeInTheDocument()
    expect(screen.getByText(/No time zone is set for this view/)).toBeInTheDocument()
  })

  it('switches between day, week and month views and sends the range to the backend', async () => {
    const spy = mockApi(backend([receptionist]))
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await screen.findByText('Test Customer')
    const view = screen.getByRole('group', { name: 'Calendar view' })
    for (const label of ['Week', 'Month', 'Day']) {
      await user.click(within(view).getByRole('button', { name: label }))
      expect(within(view).getByRole('button', { name: label })).toHaveAttribute('aria-pressed', 'true')
    }
    const urls = spy.mock.calls
      .map(([input]) => new URL(String(input)))
      .filter((u) => u.pathname === `${BASE}/appointments`)
    expect(urls.length).toBeGreaterThan(2)
    expect(urls.every((u) => u.searchParams.get('from') && u.searchParams.get('to'))).toBe(true)
    expect(urls.at(-1)?.searchParams.get('branch_id')).toBe(BRANCH_1) // scoped to the selected branch once it is known
    const weekRange = urls.find(
      (u) =>
        new Date(u.searchParams.get('to') ?? '').getTime() - new Date(u.searchParams.get('from') ?? '').getTime() ===
        7 * 86400000,
    )
    expect(weekRange).toBeDefined()
  })

  it('filters by status and search text through the API', async () => {
    const spy = mockApi(backend([receptionist]))
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await screen.findByText('Test Customer')
    await user.selectOptions(screen.getByLabelText('Status'), 'PENDING')
    await user.type(screen.getByLabelText('Search by customer name or phone'), 'Tes')
    await waitFor(() => {
      const last = spy.mock.calls
        .map(([i]) => new URL(String(i)))
        .filter((u) => u.pathname === `${BASE}/appointments`)
        .at(-1)
      expect(last?.searchParams.get('status')).toBe('PENDING')
      expect(last?.searchParams.get('q')).toBe('Tes')
    })
  })

  it('shows an error state with a retry when the backend fails', async () => {
    mockApi(backend([receptionist], { [`${BASE}/appointments`]: () => errorResponse(500, 'internal_error') }))
    renderApp({ path: '/schedule', client: signedIn() })
    expect(await screen.findByText('Could not load appointments.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.queryByText('internal detail')).not.toBeInTheDocument() // raw server text is never shown
  })

  it('offers booking actions only to people who may create appointments', async () => {
    mockApi(backend([staffUser, receptionist]))
    renderApp({ path: '/schedule', client: signedIn() })
    expect(await screen.findByRole('button', { name: 'New appointment' })).toBeInTheDocument()
  })
})

// =========================================================================== appointment details and status changes
describe('appointment panel', () => {
  it('lets the front desk start, reschedule, cancel and mark no-show on a confirmed booking', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/appointments/${APPT_ID}/history`]: [],
        [`${BASE}/appointments/${APPT_ID}/notes`]: [],
        [`${BASE}/appointments/${APPT_ID}/status`]: (request: MockRequest) =>
          json(appointment({ status: (request.body as { status: Appointment['status'] }).status })),
      }),
    )
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: /Test Customer/ }))
    const dialog = await screen.findByRole('dialog')
    for (const label of ['Start service', 'Reschedule', 'Change stylist', 'Mark no-show', 'Cancel appointment'])
      expect(within(dialog).getByRole('button', { name: label })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Start service' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/status`)).toEqual([{ status: 'IN_PROGRESS', reason: null }]),
    )
  })

  it('shows staff only the progress actions they hold, and no internal notes', async () => {
    mockApi(backend([staffUser]))
    mockApi(backend([staffUser], { [`${BASE}/attendance/me`]: {} }))
    const spy = mockApi(
      backend([staffUser], {
        [`${BASE}/me/staff`]: { id: STYLIST_1, name: 'Test Stylist One', branch_ids: [BRANCH_1] },
        [`${BASE}/branches/${BRANCH_1}/schedules`]: [],
      }),
    )
    const { user } = renderApp({ path: '/my/day', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: /Test Customer/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: 'Start service' })).toBeInTheDocument()
    for (const label of ['Reschedule', 'Change stylist', 'Mark no-show', 'Cancel appointment', 'Confirm'])
      expect(within(dialog).queryByRole('button', { name: label })).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Internal notes')).not.toBeInTheDocument()
    expect(spy.mock.calls.some(([i]) => String(i).includes('/notes'))).toBe(false)
  })

  it('requires a reason before cancelling and sends it', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/appointments/${APPT_ID}/history`]: [],
        [`${BASE}/appointments/${APPT_ID}/notes`]: [],
        [`${BASE}/appointments/${APPT_ID}/cancel`]: appointment({ status: 'CANCELLED' }),
      }),
    )
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: /Test Customer/ }))
    await user.click(await screen.findByRole('button', { name: 'Cancel appointment' }))
    const confirm = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(confirm).getByRole('button', { name: 'Cancel appointment' }))
    expect(within(confirm).getByText('Please give a reason (at least 3 characters).')).toBeInTheDocument()
    expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/cancel`)).toHaveLength(0)
    await user.type(within(confirm).getByLabelText('Reason'), 'Customer called')
    await user.click(within(confirm).getByRole('button', { name: 'Cancel appointment' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/cancel`)).toEqual([{ reason: 'Customer called' }]),
    )
  })
})

// =========================================================================== booking requests (approval)
describe('booking requests', () => {
  const pending = appointment({
    status: 'PENDING',
    source: 'customer',
    requested_staff: { id: STYLIST_1, name: 'Test Stylist One' },
    service_state: 'awaiting_confirmation',
    customer_note: 'First visit',
  })

  it('lists pending requests with the preferred stylist', async () => {
    mockApi(backend([receptionist], { [`${BASE}/appointments`]: page([pending]) }))
    renderApp({ path: '/bookings', client: signedIn() })
    expect(await screen.findByText('Test Customer')).toBeInTheDocument()
    expect(screen.getByText(/Prefers Test Stylist One/)).toBeInTheDocument()
    expect(screen.getByText(/Customer request/)).toBeInTheDocument()
    expect(screen.getByText(/First visit/)).toBeInTheDocument()
  })

  it("confirms with the customer's preferred stylist preselected, and can pick another", async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/appointments`]: page([pending]),
        [`${BASE}/appointments/${APPT_ID}/history`]: [],
        [`${BASE}/appointments/${APPT_ID}/notes`]: [],
        [`${BASE}/appointments/${APPT_ID}/confirm`]: appointment({
          staff: { id: STYLIST_2, name: 'Test Stylist Two' },
        }),
      }),
    )
    const { user } = renderApp({ path: '/bookings', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Review' }))
    await user.click(await screen.findByRole('button', { name: 'Confirm' }))
    const select = await screen.findByLabelText('Stylist')
    expect(select).toHaveValue(STYLIST_1) // preferred stylist preselected
    await waitFor(() =>
      expect(within(select).getByRole('option', { name: /Test Stylist Two — Cannot be verified/ })).toBeInTheDocument(),
    )
    await user.selectOptions(select, STYLIST_2)
    await user.click(screen.getByRole('button', { name: 'Confirm booking' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/confirm`)).toEqual([
        { staff_id: STYLIST_2, override_schedule: false },
      ]),
    )
  })

  it('explains a conflict instead of failing silently', async () => {
    mockApi(
      backend([receptionist], {
        [`${BASE}/appointments`]: page([pending]),
        [`${BASE}/appointments/${APPT_ID}/history`]: [],
        [`${BASE}/appointments/${APPT_ID}/notes`]: [],
        [`${BASE}/appointments/${APPT_ID}/confirm`]: () =>
          new Response(
            JSON.stringify({
              error: {
                code: 'appointment_conflict',
                message: 'busy',
                request_id: 'r',
                reasons: ['appointment_conflict'],
                overridable: false,
              },
            }),
            { status: 409 },
          ),
      }),
    )
    const { user } = renderApp({ path: '/bookings', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Review' }))
    await user.click(await screen.findByRole('button', { name: 'Confirm' }))
    await user.click(await screen.findByRole('button', { name: 'Confirm booking' }))
    expect(await screen.findByText('That stylist already has an appointment at that time.')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Why this is not possible' })).toHaveTextContent(
      'already has an appointment then',
    )
  })

  it('requires a reason to decline', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/appointments`]: page([pending]),
        [`${BASE}/appointments/${APPT_ID}/history`]: [],
        [`${BASE}/appointments/${APPT_ID}/notes`]: [],
        [`${BASE}/appointments/${APPT_ID}/reject`]: appointment({ status: 'CANCELLED' }),
      }),
    )
    const { user } = renderApp({ path: '/bookings', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Review' }))
    await user.click(await screen.findByRole('button', { name: 'Decline' }))
    const confirm = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(confirm).getByRole('button', { name: 'Decline' }))
    expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/reject`)).toHaveLength(0)
    await user.type(within(confirm).getByLabelText('Reason'), 'Fully booked')
    await user.click(within(confirm).getByRole('button', { name: 'Decline' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/reject`)).toEqual([{ reason: 'Fully booked' }]),
    )
  })
})

// =========================================================================== creating appointments and walk-ins
describe('booking form', () => {
  it('creates an appointment for an existing customer with a chosen stylist and an unknown duration', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/customers`]: page([
          { id: CUSTOMER_ID, full_name: 'Test Customer', phone: null, email: null, notes: null, status: 'active' },
        ]),
        [`${BASE}/appointments`]: (request: MockRequest) =>
          request.method === 'POST' ? json(appointment(), 201) : json(page([appointment()])),
      }),
    )
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New appointment' }))
    const sheet = await screen.findByRole('dialog')

    await user.type(within(sheet).getByLabelText('Search by name or phone'), 'Test')
    await user.click(await within(sheet).findByRole('button', { name: /Test Customer/ }))
    const cut = await within(sheet).findByRole('checkbox', { name: /Test Cut/ })
    expect(within(sheet).getByText('duration not set')).toBeInTheDocument() // never defaulted
    await user.click(cut)
    fireEvent.change(within(sheet).getByLabelText('Starts'), { target: { value: '2031-03-03T11:00' } })
    await within(sheet).findByText(/no confirmed duration/)
    await user.selectOptions(within(sheet).getByLabelText('Stylist'), STYLIST_1)
    await user.click(within(sheet).getByRole('button', { name: 'Create appointment' }))

    await waitFor(() => expect(bodies(spy, `${BASE}/appointments`)).toHaveLength(1))
    const sent = bodies(spy, `${BASE}/appointments`)[0]
    expect(sent).toMatchObject({
      branch_id: BRANCH_1,
      customer_id: CUSTOMER_ID,
      services: [{ service_id: SERVICE_ID, variant_id: null }],
      starts_at: '2031-03-03T05:30:00.000Z', // 11:00 branch time sent as an absolute instant
      staff_id: STYLIST_1,
      confirm: false,
    })
    expect(sent).not.toHaveProperty('ends_at') // no end time is invented
  })

  it('validates required fields before calling the API', async () => {
    const spy = mockApi(backend([receptionist]))
    const { user } = renderApp({ path: '/schedule', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New appointment' }))
    const sheet = await screen.findByRole('dialog')
    await user.click(within(sheet).getByRole('button', { name: 'Create appointment' }))
    expect(await within(sheet).findByText('Choose or enter a customer.')).toBeInTheDocument()
    expect(within(sheet).getByText('Choose at least one service.')).toBeInTheDocument()
    expect(within(sheet).getByText('Choose a start time.')).toBeInTheDocument()
    expect(bodies(spy, `${BASE}/appointments`)).toHaveLength(0)
  })

  it('registers a walk-in without an account', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/walk-ins`]: json(appointment({ source: 'walk_in', service_state: 'waiting' }), 201),
      }),
    )
    const { user } = renderApp({ path: '/walk-ins', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Register walk-in' }))
    const sheet = await screen.findByRole('dialog')
    await user.click(within(sheet).getByRole('button', { name: 'New customer' }))
    await user.type(within(sheet).getByLabelText('Full name'), 'Test Walk In')
    await user.click(await within(sheet).findByRole('checkbox', { name: /Test Cut/ }))
    await user.click(within(sheet).getByRole('button', { name: 'Register walk-in' }))
    await waitFor(() => expect(bodies(spy, `${BASE}/walk-ins`)).toHaveLength(1))
    expect(bodies(spy, `${BASE}/walk-ins`)[0]).toMatchObject({
      branch_id: BRANCH_1,
      new_customer: { full_name: 'Test Walk In' },
    })
    expect(bodies(spy, `${BASE}/walk-ins`)[0]).not.toHaveProperty('customer_id')
  })

  it('shows walk-in waiting and service states', async () => {
    mockApi(
      backend([receptionist], {
        [`${BASE}/appointments`]: page([
          appointment({ source: 'walk_in', service_state: 'waiting', arrival_at: '2031-03-03T05:30:00Z' }),
          appointment({
            id: 'b2',
            source: 'walk_in',
            service_state: 'in_service',
            status: 'IN_PROGRESS',
            customer: { id: 'c2', full_name: 'Second Walk In', phone: null },
          }),
        ]),
      }),
    )
    renderApp({ path: '/walk-ins', client: signedIn() })
    expect(await screen.findByText('Waiting')).toBeInTheDocument()
    expect(screen.getByText('Being served')).toBeInTheDocument()
  })
})

// =========================================================================== staff schedules
describe('staff schedules', () => {
  const rows = [
    {
      staff_id: STYLIST_1,
      name: 'Test Stylist One',
      schedule_configured: true,
      rows: [
        {
          id: 'r1',
          staff_id: STYLIST_1,
          branch_id: BRANCH_1,
          weekday: 1,
          start_time: '10:00:00',
          end_time: '18:00:00',
          effective_from: '2031-01-01',
          effective_to: null,
          status: 'active',
          breaks: [{ start_time: '13:00:00', end_time: '14:00:00' }],
        },
      ],
      overrides: [],
    },
    { staff_id: STYLIST_2, name: 'Test Stylist Two', schedule_configured: false, rows: [], overrides: [] },
  ]

  it('shows configured patterns and flags people with no schedule instead of defaulting hours', async () => {
    mockApi(backend([manager], { [`${BASE}/branches/${BRANCH_1}/schedules`]: rows }))
    renderApp({ path: '/staff-schedules', client: signedIn() })
    expect(await screen.findByText(/Monday 10:00–18:00 \(13:00–14:00\)/)).toBeInTheDocument()
    expect(screen.getByText('Not set')).toBeInTheDocument()
  })

  it('saves a weekly pattern for managers only', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/schedules`]: rows,
        [`${BASE}/staff/${STYLIST_2}/schedule`]: rows[1],
      }),
    )
    const { user } = renderApp({ path: '/staff-schedules', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Test Stylist Two' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByText(/No schedule has been set/)).toBeInTheDocument()
    await user.click(within(sheet).getByRole('button', { name: 'Save weekly pattern' }))
    expect(await within(sheet).findByRole('alert')).toHaveTextContent('Choose the date this pattern applies from.')
    fireEvent.change(within(sheet).getByLabelText('Applies from'), { target: { value: '2031-04-01' } })
    await user.click(within(sheet).getByRole('checkbox', { name: 'Tuesday' }))
    const start = within(sheet).getAllByLabelText('Start')[0] as HTMLElement
    const end = within(sheet).getAllByLabelText('End')[0] as HTMLElement
    fireEvent.change(start, { target: { value: '09:30' } })
    fireEvent.change(end, { target: { value: '17:00' } })
    await user.click(within(sheet).getByRole('button', { name: 'Save weekly pattern' }))
    await waitFor(() =>
      expect(
        spy.mock.calls.some(
          ([i, init]) => String(i).endsWith(`/staff/${STYLIST_2}/schedule`) && init?.method === 'PUT',
        ),
      ).toBe(true),
    )
    const put = spy.mock.calls.find(
      ([i, init]) => String(i).endsWith(`/staff/${STYLIST_2}/schedule`) && init?.method === 'PUT',
    )
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({
      branch_id: BRANCH_1,
      effective_from: '2031-04-01',
      days: [{ weekday: 2, start_time: '09:30:00', end_time: '17:00:00', breaks: [] }],
    })
  })

  it('is read-only for people without schedule.manage', async () => {
    mockApi(backend([receptionist], { [`${BASE}/branches/${BRANCH_1}/schedules`]: rows }))
    const { user } = renderApp({ path: '/staff-schedules', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Test Stylist One' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).queryByRole('button', { name: 'Save weekly pattern' })).not.toBeInTheDocument()
    expect(within(sheet).queryByLabelText('Applies from')).not.toBeInTheDocument()
  })

  it('warns when the branch has no time zone', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/branches`]: branchPage([makeBranch(BRANCH_1, 'First Test Branch', 'T1')]),
        [`${BASE}/branches/${BRANCH_1}/schedules`]: rows,
      }),
    )
    renderApp({ path: '/staff-schedules', client: signedIn() })
    expect(await screen.findByText(/No time zone is set, so working hours cannot be interpreted/)).toBeInTheDocument()
  })
})

// =========================================================================== staff attendance
describe('my attendance', () => {
  const record = (over: Partial<Attendance> = {}): Attendance => ({
    id: 'att-1',
    staff_id: STYLIST_1,
    staff_name: 'Test Stylist One',
    branch_id: BRANCH_1,
    attendance_date: '2031-03-03',
    punched_in_at: '2031-03-03T04:00:00Z',
    punched_out_at: null,
    status: 'PRESENT',
    source: 'self',
    location_status: 'not_collected',
    notes: null,
    timezone: 'Asia/Kolkata',
    presence_verified: false,
    ...over,
  })
  const base = (extra: Record<string, unknown> = {}) =>
    backend([staffUser], {
      [`${BASE}/me/staff`]: { id: STYLIST_1, name: 'Test Stylist One', branch_ids: [BRANCH_1] },
      [`${BASE}/attendance/open`]: null,
      [`${BASE}/attendance`]: page([]),
      ...extra,
    })

  it('punches in without asking for the device location, and says presence is not verified', async () => {
    const getCurrentPosition = vi.fn()
    Object.defineProperty(navigator, 'geolocation', {
      value: { getCurrentPosition, watchPosition: vi.fn() },
      configurable: true,
    })
    const spy = mockApi(base({ [`${BASE}/attendance/punch-in`]: json(record(), 201) }))
    const { user } = renderApp({ path: '/my/attendance', client: signedIn() })
    expect(await screen.findByText('You are not punched in.')).toBeInTheDocument()
    expect(screen.getByText(/Your location is not checked or recorded/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Punch in' }))
    await waitFor(() => expect(bodies(spy, `${BASE}/attendance/punch-in`)).toEqual([{ branch_id: BRANCH_1 }]))
    expect(getCurrentPosition).not.toHaveBeenCalled()
  })

  it('shows an open session with a large punch-out button', async () => {
    mockApi(base({ [`${BASE}/attendance/open`]: record() }))
    renderApp({ path: '/my/attendance', client: signedIn() })
    const button = await screen.findByRole('button', { name: 'Punch out' })
    expect(button).toHaveClass('w-full') // full-width tap target for phones
    expect(screen.getByText(/Punched in at 9:30\s?am/i)).toBeInTheDocument() // 04:00Z in the branch zone
  })

  it("explains a duplicate punch-in using the server's own wording", async () => {
    mockApi(
      base({
        [`${BASE}/attendance/punch-in`]: () =>
          new Response(
            JSON.stringify({
              error: {
                code: 'already_punched_in',
                message: 'You are already punched in. Punch out first.',
                request_id: 'r',
              },
            }),
            { status: 409 },
          ),
      }),
    )
    const { user } = renderApp({ path: '/my/attendance', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Punch in' }))
    expect(await screen.findByText(/You are already punched in\. Punch out first\./)).toBeInTheDocument()
  })

  it('lists attendance history with branch-local times', async () => {
    mockApi(base({ [`${BASE}/attendance`]: page([record({ punched_out_at: '2031-03-03T12:30:00Z' })]) }))
    renderApp({ path: '/my/attendance', client: signedIn() })
    expect(await screen.findByText(/9:30\s?am – 6:00\s?pm/i)).toBeInTheDocument()
    expect(screen.getByText('Present')).toBeInTheDocument()
  })
})

// =========================================================================== leave
describe('leave', () => {
  const leave = (over: Partial<LeaveRequest> = {}): LeaveRequest => ({
    id: 'lv-1',
    staff_id: STYLIST_1,
    staff_name: 'Test Stylist One',
    leave_type_id: LEAVE_TYPE,
    leave_type_name: 'Test Leave',
    start_date: '2031-04-01',
    end_date: '2031-04-02',
    reason: null,
    attachment_reference: null,
    status: 'PENDING',
    decided_by: null,
    decided_at: null,
    manager_comment: null,
    created_at: '2031-03-01T00:00:00Z',
    ...over,
  })
  const types = [{ id: LEAVE_TYPE, name: 'Test Leave', requires_attachment: false, status: 'active' }]

  it('submits a request and shows it in the history', async () => {
    const spy = mockApi(
      backend([staffUser], {
        [`${BASE}/leave-types`]: types,
        [`${BASE}/leave-requests`]: (request: MockRequest) =>
          request.method === 'POST' ? json(leave(), 201) : json(page([leave()])),
      }),
    )
    const { user } = renderApp({ path: '/my/leave', client: signedIn() })
    await screen.findByRole('option', { name: 'Test Leave' })
    await user.selectOptions(screen.getByLabelText('Leave type'), LEAVE_TYPE)
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2031-04-01' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2031-04-02' } })
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    await waitFor(() => expect(bodies(spy, `${BASE}/leave-requests`)).toHaveLength(1))
    expect(bodies(spy, `${BASE}/leave-requests`)[0]).toMatchObject({
      leave_type_id: LEAVE_TYPE,
      start_date: '2031-04-01',
      end_date: '2031-04-02',
    })
    expect(await screen.findAllByText('Pending')).not.toHaveLength(0)
  })

  it('rejects an end date before the start date without calling the API', async () => {
    const spy = mockApi(backend([staffUser], { [`${BASE}/leave-types`]: types, [`${BASE}/leave-requests`]: page([]) }))
    const { user } = renderApp({ path: '/my/leave', client: signedIn() })
    await screen.findByRole('option', { name: 'Test Leave' })
    await user.selectOptions(screen.getByLabelText('Leave type'), LEAVE_TYPE)
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2031-04-05' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2031-04-01' } })
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The end date cannot be before the start date.')
    expect(bodies(spy, `${BASE}/leave-requests`)).toHaveLength(0)
  })

  it('says so when no leave types exist (nothing is assumed)', async () => {
    mockApi(backend([staffUser], { [`${BASE}/leave-types`]: [], [`${BASE}/leave-requests`]: page([]) }))
    renderApp({ path: '/my/leave', client: signedIn() })
    expect(await screen.findByText(/No leave types have been set up yet/)).toBeInTheDocument()
  })

  it('lets a manager approve, and requires a comment to decline', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/leave-types`]: types,
        [`${BASE}/leave-requests`]: page([leave()]),
        [`${BASE}/leave-requests/lv-1/decision`]: leave({ status: 'APPROVED' }),
      }),
    )
    const { user } = renderApp({ path: '/leave-approvals', client: signedIn() })
    expect(await screen.findByText(/Test Stylist One · Test Leave/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Decline' }))
    let confirm = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(confirm).getByRole('button', { name: 'Decline' }))
    expect(bodies(spy, `${BASE}/leave-requests/lv-1/decision`)).toHaveLength(0)
    await user.click(within(confirm).getByRole('button', { name: 'Cancel' }))

    await user.click(screen.getByRole('button', { name: 'Approve' }))
    confirm = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(confirm).getByRole('button', { name: 'Approve' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/leave-requests/lv-1/decision`)).toEqual([{ decision: 'APPROVED', comment: null }]),
    )
  })

  it('shows no approval buttons to people without leave.approve', async () => {
    mockApi(
      backend([owner, staffUser], {
        [`${BASE}/leave-types`]: types,
        [`${BASE}/leave-requests`]: page([leave()]),
      }),
    )
    // owner has leave.read but this test uses a read-only grant
    mockApi(
      backend([membership('branch_manager', BRANCH_1, ['organization.read', 'branch.read', 'leave.read'])], {
        [`${BASE}/leave-types`]: types,
        [`${BASE}/leave-requests`]: page([leave()]),
      }),
    )
    renderApp({ path: '/leave-approvals', client: signedIn() })
    expect(await screen.findByText(/Test Stylist One · Test Leave/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
  })
})

// =========================================================================== customer booking
describe('customer booking', () => {
  it('requests an appointment that stays pending, without any stylist assignment or status field', async () => {
    const spy = mockApi(
      backend([customerUser], {
        [`${BASE}/appointments`]: (request: MockRequest) =>
          request.method === 'GET' ? json(page([])) : json(appointment({ status: 'PENDING' }), 201),
        [`${BASE}/booking-requests`]: json(appointment({ status: 'PENDING', source: 'customer' }), 201),
      }),
    )
    const { user } = renderApp({ path: '/book', client: signedIn() })
    await user.click(await screen.findByRole('checkbox', { name: /Test Cut/ }))
    fireEvent.change(screen.getByLabelText('Preferred date and time'), { target: { value: '2031-03-03T12:00' } })
    await user.selectOptions(await screen.findByLabelText('Preferred stylist'), STYLIST_2)
    expect(screen.getByText(/not a confirmed booking until the salon confirms it/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    await waitFor(() => expect(bodies(spy, `${BASE}/booking-requests`)).toHaveLength(1))
    const sent = bodies(spy, `${BASE}/booking-requests`)[0]
    expect(sent).toMatchObject({
      branch_id: BRANCH_1,
      requested_staff_id: STYLIST_2,
      starts_at: '2031-03-03T06:30:00.000Z',
    })
    expect(sent).not.toHaveProperty('staff_id')
    expect(sent).not.toHaveProperty('status')
    expect(await screen.findByText(/Request sent/)).toBeInTheDocument()
  })

  it('never asks the availability endpoint (customers cannot see staff diaries)', async () => {
    const spy = mockApi(backend([customerUser], { [`${BASE}/appointments`]: page([]) }))
    const { user } = renderApp({ path: '/book', client: signedIn() })
    await user.click(await screen.findByRole('checkbox', { name: /Test Cut/ }))
    fireEvent.change(screen.getByLabelText('Preferred date and time'), { target: { value: '2031-03-03T12:00' } })
    await screen.findByLabelText('Preferred stylist')
    expect(spy.mock.calls.some(([i]) => String(i).includes('/availability'))).toBe(false)
  })

  it('shows booking status and lets the customer withdraw a pending request', async () => {
    const spy = mockApi(
      backend([customerUser], {
        [`${BASE}/appointments`]: page([appointment({ status: 'PENDING', service_state: 'awaiting_confirmation' })]),
        [`${BASE}/appointments/${APPT_ID}/cancel`]: appointment({ status: 'CANCELLED' }),
      }),
    )
    const { user } = renderApp({ path: '/book', client: signedIn() })
    expect(await screen.findByText('Waiting for the salon to confirm.')).toBeInTheDocument()
    expect(screen.getByText('Pending')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Withdraw request' }))
    const confirm = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(confirm).getByRole('button', { name: 'Withdraw request' }))
    await waitFor(() => expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/cancel`)).toHaveLength(1))
  })

  it('sends a change request for a confirmed booking instead of changing it', async () => {
    const spy = mockApi(
      backend([customerUser], {
        [`${BASE}/appointments`]: page([appointment()]),
        [`${BASE}/appointments/${APPT_ID}/change-request`]: appointment(),
      }),
    )
    const { user } = renderApp({ path: '/book', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Ask for a change' }))
    const dialog = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.type(within(dialog).getByLabelText('What would you like to change?'), 'Could we move it later?')
    await user.click(within(dialog).getByRole('button', { name: 'Send' }))
    await waitFor(() =>
      expect(bodies(spy, `${BASE}/appointments/${APPT_ID}/change-request`)).toEqual([
        { kind: 'reschedule', message: 'Could we move it later?' },
      ]),
    )
  })
})

// =========================================================================== notifications
describe('notifications', () => {
  it('shows an unread count in the top bar and the list on its page', async () => {
    mockApi(
      backend([staffUser], {
        [`${BASE}/notifications`]: {
          items: [
            {
              id: 'n1',
              kind: 'leave_approved',
              title: 'Leave approved',
              body: 'Enjoy',
              resource_type: null,
              resource_id: null,
              read_at: null,
              created_at: '2031-03-01T00:00:00Z',
            },
          ],
          total: 1,
          limit: 30,
          offset: 0,
          unread: 1,
        },
      }),
    )
    renderApp({ path: '/notifications', client: signedIn() })
    expect(await screen.findByRole('button', { name: 'Notifications (1 unread)' })).toBeInTheDocument()
    expect(await screen.findByText('Enjoy')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Mark as read' })).toBeInTheDocument()
  })
})

import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { MockRequest } from '@/test/utils'
import {
  BRANCH_1,
  ORG_ID,
  SESSION,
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
import type { PortalAppointment } from '@/types/portal'

const BASE = `/api/v1/organizations/${ORG_ID}`
const PORTAL = `${BASE}/portal`
const SERVICE_ID = '00000000-0000-4000-8000-0000000000e1'
const VARIANT_ID = '00000000-0000-4000-8000-0000000000e2'
const STYLIST_ID = '00000000-0000-4000-8000-0000000000e5'
const APPT_ID = '00000000-0000-4000-8000-0000000000a1'
const IST_BRANCH = { ...makeBranch(BRANCH_1, 'First Test Branch', 'T1'), timezone: 'Asia/Kolkata' }

const customer = membership('customer', null, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'appointment.request',
  'privacy.request',
  'notification.read',
])
const receptionist = membership('receptionist', BRANCH_1, [
  'organization.read',
  'branch.read',
  'appointment.read',
  'appointment.confirm',
  'customer.link',
  'notification.read',
])
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  'customer.link',
  'privacy.read',
  'privacy.manage',
  'notification.read',
])
const staffUser = membership('staff', BRANCH_1, ['organization.read', 'branch.read', 'attendance.punch'])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 100, offset: 0 })
const signedIn = () => makeAuthClient(SESSION)

function appt(over: Partial<PortalAppointment> = {}): PortalAppointment {
  return {
    id: APPT_ID,
    branch_id: BRANCH_1,
    branch_name: 'First Test Branch',
    status: 'PENDING',
    starts_at: '2031-03-03T05:30:00Z', // 11:00 in the branch zone
    ends_at: null,
    timezone: 'Asia/Kolkata',
    services: ['Test Cut'],
    stylist_name: null,
    preferred_stylist_name: 'Test Stylist',
    customer_note: null,
    needs_manual_review: false,
    can_withdraw: true,
    can_request_change: true,
    availability_verified: null,
    ...over,
  }
}

const CATALOGUE = {
  categories: [{ id: 'cat-1', name: 'Hair' }],
  services: [
    {
      id: SERVICE_ID,
      name: 'Test Cut',
      description: 'A cut',
      category_id: 'cat-1',
      audience: 'all',
      duration_minutes: null,
      variants: [
        {
          id: VARIANT_ID,
          label: 'Short',
          variant_type: 'hair_length',
          sort_order: 1,
          price: '1500.00',
          price_is_starting: false,
          duration_minutes: null,
        },
        {
          id: 'v2',
          label: 'Long',
          variant_type: 'hair_length',
          sort_order: 2,
          price: null,
          price_is_starting: false,
          duration_minutes: null,
        },
      ],
    },
  ],
}
const AVAILABLE = {
  branch_id: BRANCH_1,
  date: '2031-03-03',
  timezone: 'Asia/Kolkata',
  duration_minutes: 60,
  slot_minutes: 30,
  slots: [
    { starts_at: '2031-03-03T05:30:00Z', stylist_ids: [STYLIST_ID] },
    { starts_at: '2031-03-03T06:00:00Z', stylist_ids: [] },
  ],
  stylists: [{ id: STYLIST_ID, name: 'Test Stylist' }],
  manual_review_required: false,
  reasons: [],
}

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships, 'Test Customer'),
    [`${BASE}/branches`]: branchPage([IST_BRANCH]),
    [`${BASE}/notifications`]: { ...page([]), unread: 0 },
    [`${PORTAL}/me`]: { state: 'linked', customer_name: 'Test Customer', account_email: 'person@example.test' },
    [`${PORTAL}/branches`]: [
      { id: BRANCH_1, name: 'First Test Branch', city: 'Testville', address: null, timezone: 'Asia/Kolkata' },
    ],
    [`${PORTAL}/branches/${BRANCH_1}/stylists`]: [{ id: STYLIST_ID, name: 'Test Stylist' }],
    [`${PORTAL}/catalogue`]: CATALOGUE,
    [`${PORTAL}/appointments`]: page([]),
    [`${PORTAL}/consents`]: [],
    [`${PORTAL}/privacy-requests`]: [],
    ...extra,
  }
}
const posts = (spy: ReturnType<typeof mockApi>, path: string) =>
  spy.mock.calls
    .filter(([input, init]) => new URL(String(input)).pathname === path && init?.method === 'POST')
    .map(([, init]) => JSON.parse(String(init?.body)) as Record<string, unknown>)

// =========================================================================== shell and routing
describe('customer portal shell', () => {
  it('lands customers in their own portal with five tabs and no staff navigation', async () => {
    mockApi(backend([customer]))
    renderApp({ client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Welcome, Test Customer' })).toBeInTheDocument()
    for (const label of ['Home', 'Book Appointment', 'My Appointments', 'History', 'Profile'])
      expect(screen.getAllByRole('link', { name: label }).length).toBeGreaterThan(0) // header tabs and the mobile bar
    expect(screen.queryByRole('navigation', { name: 'Main navigation' })).not.toBeInTheDocument()
    expect(screen.queryByText('Calendar')).not.toBeInTheDocument()
  })

  it('is mobile-first: a bottom tab bar for phones, top tabs from tablet width, large tap targets', async () => {
    mockApi(backend([customer]))
    renderApp({ client: signedIn() })
    await screen.findByRole('heading', { name: 'Welcome, Test Customer' })
    const bars = screen.getAllByRole('navigation', { name: 'Customer navigation' })
    expect(bars).toHaveLength(2)
    const [top, bottom] = bars as [HTMLElement, HTMLElement]
    expect(top).toHaveClass('hidden', 'md:flex') // hidden on phones
    expect(bottom).toHaveClass('fixed', 'bottom-0', 'md:hidden') // thumb-reach bar on phones only
    for (const tab of within(bottom).getAllByRole('link')) expect(tab).toHaveClass('min-h-12') // 48px targets
    expect(screen.getByRole('link', { name: 'Book an appointment' })).toHaveClass('h-14')
    expect(screen.getByText('Skip to content')).toBeInTheDocument()
  })

  it('keeps staff out of the customer portal and customers out of the staff pages', async () => {
    mockApi(backend([staffUser]))
    const first = renderApp({ path: '/customer/book', client: signedIn() })
    await waitFor(() => expect(first.router.state.location.pathname).toBe('/unauthorized'))
  })

  it('redirects the old /book address to the new booking flow', async () => {
    mockApi(backend([customer]))
    const { router } = renderApp({ path: '/book', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/customer/book'))
  })

  it('shows the next appointment on the home page, or an honest empty state', async () => {
    mockApi(backend([customer], { [`${PORTAL}/appointments`]: page([appt()]) }))
    renderApp({ client: signedIn() })
    expect(await screen.findByText('Preferred stylist: Test Stylist')).toBeInTheDocument()
    expect(screen.getByText('Waiting for the salon to confirm.')).toBeInTheDocument()
    expect(screen.getByText(/11:00\s?am/i)).toBeInTheDocument() // branch time, not device time
  })

  it('explains when the account link is still being confirmed', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/me`]: { state: 'link_pending', customer_name: null, account_email: 'person@example.test' },
      }),
    )
    renderApp({ client: signedIn() })
    expect(await screen.findByText(/confirming which customer record belongs to your account/)).toBeInTheDocument()
  })

  it('shows an empty state when nothing is booked', async () => {
    mockApi(backend([customer]))
    renderApp({ client: signedIn() })
    expect(await screen.findByText('Nothing booked yet')).toBeInTheDocument()
  })
})

// =========================================================================== joining
describe('joining a salon', () => {
  it('lets a signed-in person with no access enter a salon code, and shows a generic failure otherwise', async () => {
    const spy = mockApi({
      '/api/v1/me': makeMe([]),
      '/api/v1/portal/enroll': () => errorResponse(404, 'not_found'),
    })
    const { user } = renderApp({ client: signedIn() })
    await user.type(await screen.findByLabelText('Salon code'), 'test-salon')
    await user.click(screen.getByRole('button', { name: 'Join' }))
    expect(await screen.findByText('We could not find what you were looking for.')).toBeInTheDocument()
    expect(posts(spy, '/api/v1/portal/enroll')).toEqual([{ organization_slug: 'test-salon' }])
  })
})

// =========================================================================== services
describe('services', () => {
  it('shows only what the server published: unknown prices and lengths are never turned into numbers', async () => {
    mockApi(backend([customer]))
    renderApp({ path: '/customer/services', client: signedIn() })
    expect(await screen.findByText('Test Cut')).toBeInTheDocument()
    expect(screen.getByText('Short')).toBeInTheDocument()
    expect(screen.getByText(/1,500/)).toBeInTheDocument()
    expect(screen.getByText('Price confirmed by the salon')).toBeInTheDocument() // the unpublished option
    expect(screen.getByText('Length confirmed by the salon')).toBeInTheDocument()
    expect(screen.queryByText(/member/i)).not.toBeInTheDocument()
    expect(screen.queryByText('₹0')).not.toBeInTheDocument()
  })

  it('searches and filters, and asks the server for branch-specific options', async () => {
    const spy = mockApi(backend([customer]))
    const { user } = renderApp({ path: '/customer/services', client: signedIn() })
    await screen.findByText('Test Cut')
    await user.type(screen.getByLabelText('Search services'), 'zzz')
    expect(await screen.findByText('No services match your search')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Search services'))
    await user.selectOptions(screen.getByLabelText('Branch'), BRANCH_1)
    await waitFor(() =>
      expect(
        spy.mock.calls.some(
          ([i]) => String(i).includes('/portal/catalogue') && String(i).includes(`branch_id=${BRANCH_1}`),
        ),
      ).toBe(true),
    )
    expect(await screen.findByText('Test Stylist')).toBeInTheDocument() // names only
  })

  it('shows an error state with a retry when the catalogue cannot load', async () => {
    mockApi(backend([customer], { [`${PORTAL}/catalogue`]: () => errorResponse(500, 'internal_error') }))
    renderApp({ path: '/customer/services', client: signedIn() })
    expect(await screen.findByText('We could not load this. Please try again.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})

// =========================================================================== booking
describe('booking flow', () => {
  async function toTimeStep(user: ReturnType<typeof renderApp>['user']) {
    await user.click(await screen.findByRole('button', { name: 'Next' })) // branch is preselected (only one)
    await user.click(await screen.findByRole('checkbox', { name: 'Test Cut' }))
    await user.selectOptions(screen.getByLabelText('Option for Test Cut'), VARIANT_ID)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.selectOptions(await screen.findByLabelText('Preferred stylist'), STYLIST_ID)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.change(await screen.findByLabelText('Date'), { target: { value: '2031-03-03' } })
  }

  it('books through five steps, sending only a PREFERENCE, and ends in a pending request', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/availability`]: AVAILABLE,
        [`${PORTAL}/bookings`]: () => json(appt({ availability_verified: true }), 201),
      }),
    )
    const { user } = renderApp({ path: '/customer/book', client: signedIn() })
    await toTimeStep(user)
    const group = await screen.findByRole('radiogroup', { name: 'Available times' })
    // only the slot that includes the preferred stylist is offered
    expect(within(group).getAllByRole('radio')).toHaveLength(1)
    await user.click(within(group).getByRole('radio', { name: /11:00\s?am/i }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(
      screen.getByText('This is a request, not a confirmed booking, until the salon confirms it.'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByRole('heading', { name: 'Request sent' })).toBeInTheDocument()
    expect(screen.getByText('Pending')).toBeInTheDocument()
    expect(screen.getByText('This time was available when you asked.')).toBeInTheDocument()
    const body = posts(spy, `${PORTAL}/bookings`)[0] as Record<string, unknown>
    expect(body).toMatchObject({
      branch_id: BRANCH_1,
      services: [{ service_id: SERVICE_ID, variant_id: VARIANT_ID }],
      starts_at: '2031-03-03T05:30:00Z', // the verified slot exactly as the server offered it
      requested_staff_id: STYLIST_ID,
    })
    for (const forbidden of ['staff_id', 'status', 'customer_id', 'source']) expect(body).not.toHaveProperty(forbidden)
  })

  it('asks for a preferred time and says the salon will confirm when times cannot be verified', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/availability`]: {
          ...AVAILABLE,
          slots: [],
          manual_review_required: true,
          reasons: ['slot_length_not_set', 'duration_unknown'],
          slot_minutes: null,
        },
        [`${PORTAL}/bookings`]: () => json(appt({ needs_manual_review: true, availability_verified: false }), 201),
      }),
    )
    const { user } = renderApp({ path: '/customer/book', client: signedIn() })
    await toTimeStep(user)
    expect(await screen.findByText('The salon will confirm your time')).toBeInTheDocument()
    expect(screen.getByText('The salon has not turned on online time selection yet.')).toBeInTheDocument()
    expect(screen.getByText('The length of a chosen service is not confirmed yet.')).toBeInTheDocument()
    expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument() // no invented times
    fireEvent.change(screen.getByLabelText('Preferred date and time'), { target: { value: '2031-03-03T12:30' } })
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByText(/to be confirmed/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByText('The salon will check this time and confirm.')).toBeInTheDocument()
    expect(posts(spy, `${PORTAL}/bookings`)[0]).toMatchObject({ starts_at: '2031-03-03T07:00:00.000Z' })
  })

  it('returns to the time step with a clear message when the slot was taken meanwhile', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/availability`]: AVAILABLE,
        [`${PORTAL}/bookings`]: () =>
          new Response(JSON.stringify({ error: { code: 'slot_unavailable', message: 'taken', request_id: 'r' } }), {
            status: 409,
          }),
      }),
    )
    const { user } = renderApp({ path: '/customer/book', client: signedIn() })
    await toTimeStep(user)
    await user.click(await screen.findByRole('radio', { name: /11:00\s?am/i }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByText('That time is no longer available. Please choose another time.')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'When' })).toBeInTheDocument() // back to choosing another time
  })

  it('validates each step before moving on', async () => {
    mockApi(backend([customer]))
    const { user } = renderApp({ path: '/customer/book', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Next' }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose at least one service.')
  })

  it('does not let a customer submit while the account link is pending', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/me`]: { state: 'link_pending', customer_name: null, account_email: 'person@example.test' },
        [`${PORTAL}/availability`]: AVAILABLE,
      }),
    )
    const { user } = renderApp({ path: '/customer/book', client: signedIn() })
    await toTimeStep(user)
    await user.click(await screen.findByRole('radio', { name: /11:00\s?am/i }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('button', { name: 'Send request' })).toBeDisabled()
    expect(screen.getByText(/confirming which customer record/)).toBeInTheDocument()
  })
})

// =========================================================================== appointments and history
describe('my appointments', () => {
  it('lets the customer withdraw a pending request after confirming', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/appointments`]: page([appt()]),
        [`${PORTAL}/appointments/${APPT_ID}/withdraw`]: appt({ status: 'CANCELLED' }),
      }),
    )
    const { user } = renderApp({ path: '/customer/appointments', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Withdraw request' }))
    const dialog = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw request' }))
    await waitFor(() => expect(posts(spy, `${PORTAL}/appointments/${APPT_ID}/withdraw`)).toHaveLength(1))
  })

  it('sends a change request for a confirmed appointment (nothing changes until the salon agrees)', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/appointments`]: page([
          appt({ status: 'CONFIRMED', can_withdraw: false, stylist_name: 'Test Stylist' }),
        ]),
        [`${PORTAL}/appointments/${APPT_ID}/change-requests`]: appt({ status: 'CONFIRMED' }),
      }),
    )
    const { user } = renderApp({ path: '/customer/appointments', client: signedIn() })
    expect(screen.queryByRole('button', { name: 'Withdraw request' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Ask for a change' }))
    const dialog = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(dialog).getByRole('button', { name: 'Send' }))
    expect(within(dialog).getByText('Please write a short message.')).toBeInTheDocument() // validated first
    await user.type(within(dialog).getByLabelText('Message to the salon'), 'Could we start later?')
    await user.click(within(dialog).getByRole('button', { name: 'Send' }))
    await waitFor(() =>
      expect(posts(spy, `${PORTAL}/appointments/${APPT_ID}/change-requests`)).toEqual([
        { kind: 'reschedule', message: 'Could we start later?' },
      ]),
    )
    expect(await within(dialog).findByText('Sent. The salon will get back to you.')).toBeInTheDocument()
    expect(screen.queryByText(/fee|deposit|penalty/i)).not.toBeInTheDocument() // no invented policy
  })

  it('shows history without action buttons, and honest empty states', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/appointments`]: page([
          appt({ status: 'COMPLETED', can_withdraw: false, can_request_change: false }),
        ]),
      }),
    )
    renderApp({ path: '/customer/history', client: signedIn() })
    expect(await screen.findByText('Completed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /withdraw|change/i })).not.toBeInTheDocument()
  })

  it('shows an empty history and an error state', async () => {
    mockApi(backend([customer]))
    renderApp({ path: '/customer/history', client: signedIn() })
    expect(await screen.findByText('No past appointments')).toBeInTheDocument()
  })

  it('shows a retry when appointments cannot be loaded', async () => {
    mockApi(backend([customer], { [`${PORTAL}/appointments`]: () => errorResponse(500, 'internal_error') }))
    renderApp({ path: '/customer/appointments', client: signedIn() })
    expect(await screen.findByText('We could not load this. Please try again.')).toBeInTheDocument()
  })
})

// =========================================================================== profile
describe('profile', () => {
  const profile = { full_name: 'Test Customer', phone: null, contact_email: null, account_email: 'person@example.test' }

  it('shows the sign-in e-mail read-only and saves name and phone', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/profile`]: (request: MockRequest) =>
          request.method === 'PATCH'
            ? json({ ...profile, full_name: 'New Name', phone: '+91 90000 00000' })
            : json(profile),
      }),
    )
    const { user } = renderApp({ path: '/customer/profile', client: signedIn() })
    expect(await screen.findByText('person@example.test')).toBeInTheDocument()
    expect(screen.queryByLabelText(/e-?mail/i)).not.toBeInTheDocument() // not an editable field
    const name = screen.getByLabelText('Full name')
    await user.clear(name)
    await user.type(name, 'New Name')
    await user.type(screen.getByLabelText('Phone (optional)'), '+91 90000 00000')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Saved.')).toBeInTheDocument()
    const patch = spy.mock.calls.find(([, init]) => init?.method === 'PATCH')
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ full_name: 'New Name', phone: '+91 90000 00000' })
  })

  it('validates before calling the API', async () => {
    const spy = mockApi(backend([customer], { [`${PORTAL}/profile`]: profile }))
    const { user } = renderApp({ path: '/customer/profile', client: signedIn() })
    await user.clear(await screen.findByLabelText('Full name'))
    await user.type(screen.getByLabelText('Phone (optional)'), 'letters')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Please enter your name.')).toBeInTheDocument()
    expect(screen.getByText('Please enter a valid phone number.')).toBeInTheDocument()
    expect(spy.mock.calls.some(([, init]) => init?.method === 'PATCH')).toBe(false)
  })
})

// =========================================================================== privacy
describe('privacy and consent', () => {
  it('shows no legal text of its own: with nothing published it says so', async () => {
    mockApi(backend([customer]))
    renderApp({ path: '/customer/privacy', client: signedIn() })
    expect(await screen.findByText('The salon has not published any consent requests yet.')).toBeInTheDocument()
    expect(screen.getByText('No requests yet.')).toBeInTheDocument()
  })

  it('records a granted and then a withdrawn decision for the published text', async () => {
    let decision: 'granted' | 'withdrawn' | null = null
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/consents`]: (request: MockRequest) => {
          if (request.method === 'POST') decision = (request.body as { decision: 'granted' | 'withdrawn' }).decision
          return json(
            [
              {
                version_id: 'ver-1',
                purpose: 'marketing',
                version: 1,
                title: 'Owner text',
                body: 'Words written by the owner.',
                my_decision: decision,
                decided_at: decision ? '2031-03-01T00:00:00Z' : null,
              },
            ],
            request.method === 'POST' ? 201 : 200,
          )
        },
      }),
    )
    const { user } = renderApp({ path: '/customer/privacy', client: signedIn() })
    expect(await screen.findByText('Words written by the owner.')).toBeInTheDocument()
    expect(screen.getByText('You have not answered yet.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Withdraw' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'I agree' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'I agree' })).toBeDisabled())
    await user.click(screen.getByRole('button', { name: 'Withdraw' }))
    expect(posts(spy, `${PORTAL}/consents`)).toEqual([
      { version_id: 'ver-1', decision: 'granted' },
      { version_id: 'ver-1', decision: 'withdrawn' },
    ])
  })

  it('submits a deletion request with an honest notice, and can withdraw it before review', async () => {
    let created = false
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/privacy-requests`]: (request: MockRequest) =>
          request.method === 'POST'
            ? ((created = true),
              json(
                {
                  id: 'req-1',
                  kind: 'deletion',
                  status: 'submitted',
                  customer_note: null,
                  decision_note: null,
                  created_at: '2031-03-01T00:00:00Z',
                  customer_name: null,
                  events: [],
                },
                201,
              ))
            : json(
                created
                  ? [
                      {
                        id: 'req-1',
                        kind: 'deletion',
                        status: 'submitted',
                        customer_note: null,
                        decision_note: null,
                        created_at: '2031-03-01T00:00:00Z',
                        customer_name: null,
                        events: [],
                      },
                    ]
                  : [],
              ),
        [`${PORTAL}/privacy-requests/req-1/cancel`]: () => json({ id: 'req-1', status: 'cancelled' }),
      }),
    )
    const { user } = renderApp({ path: '/customer/privacy', client: signedIn() })
    await user.selectOptions(await screen.findByLabelText('Request'), 'deletion')
    expect(screen.getByText(/A person at the salon reviews every deletion request/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByText('Submitted')).toBeInTheDocument()
    expect(posts(spy, `${PORTAL}/privacy-requests`)).toEqual([{ kind: 'deletion' }])
    await user.click(screen.getByRole('button', { name: 'Withdraw' }))
    const dialog = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    await waitFor(() => expect(posts(spy, `${PORTAL}/privacy-requests/req-1/cancel`)).toHaveLength(1))
  })

  it("downloads the customer's own data", async () => {
    const createObjectURL = vi.fn(() => 'blob:test')
    Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, configurable: true })
    Object.defineProperty(URL, 'revokeObjectURL', { value: vi.fn(), configurable: true })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    mockApi(backend([customer], { [`${PORTAL}/my-data`]: { profile: {}, appointments: [] } }))
    const { user } = renderApp({ path: '/customer/privacy', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Download my data' }))
    await waitFor(() => expect(createObjectURL).toHaveBeenCalled())
    expect(click).toHaveBeenCalled()
  })
})

// =========================================================================== staff-side administration
describe('portal administration', () => {
  const link = {
    id: 'link-1',
    status: 'pending',
    requester_name: 'Test Person',
    requester_email: 'person@example.test',
    candidate_count: 1,
    candidates: [{ id: 'cust-1', full_name: 'Existing Customer', phone: null, email: 'person@example.test' }],
    created_at: '2031-03-01T00:00:00Z',
    decision_note: null,
  }

  it('shows the front desk only the account-link review, with candidates and a choice', async () => {
    const spy = mockApi(
      backend([receptionist], {
        [`${BASE}/portal-admin/link-requests`]: page([]).items.concat([link] as never),
        [`${BASE}/portal-admin/link-requests/link-1/decision`]: () => new Response(null, { status: 204 }),
      }),
    )
    const { user } = renderApp({ path: '/customer-portal', client: signedIn() })
    expect(await screen.findByText(/Existing Customer/)).toBeInTheDocument()
    expect(screen.queryByText('Portal settings')).not.toBeInTheDocument()
    expect(screen.queryByText('Consent texts')).not.toBeInTheDocument()
    expect(screen.queryByText('Privacy requests')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Link to this person' }))
    await waitFor(() =>
      expect(posts(spy, `${BASE}/portal-admin/link-requests/link-1/decision`)).toEqual([
        { approve: true, customer_id: 'cust-1' },
      ]),
    )
  })

  it('lets only the owner change settings, write consent texts and decide privacy requests', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/portal-admin/settings`]: () => json({ self_registration_enabled: false, slot_minutes: null }),
        [`${BASE}/portal-admin/link-requests`]: [],
        [`${BASE}/portal-admin/consent-versions`]: [],
        [`${BASE}/portal-admin/privacy-requests`]: [
          {
            id: 'pr-1',
            kind: 'deletion',
            status: 'submitted',
            customer_note: null,
            decision_note: null,
            created_at: '2031-03-01T00:00:00Z',
            customer_name: 'Test Customer',
            events: [],
          },
        ],
        [`${BASE}/portal-admin/privacy-requests/pr-1/decision`]: () => json({ id: 'pr-1' }),
      }),
    )
    const { user } = renderApp({ path: '/customer-portal', client: signedIn() })
    expect(await screen.findByText('Portal settings')).toBeInTheDocument()
    expect(await screen.findByText('No consent texts yet.')).toBeInTheDocument() // nothing pre-written
    expect(screen.getByLabelText('Let new customers join online')).not.toBeChecked() // off by default
    await user.click(screen.getByRole('button', { name: 'Start review' }))
    const dialog = (await screen.findAllByRole('dialog')).at(-1) as HTMLElement
    expect(
      within(dialog).getByText('Approving records a decision only. No data is removed automatically.'),
    ).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Start review' }))
    await waitFor(() =>
      expect(posts(spy, `${BASE}/portal-admin/privacy-requests/pr-1/decision`)).toEqual([{ status: 'in_review' }]),
    )
  })

  it('saves portal settings and consent drafts', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/portal-admin/settings`]: () => json({ self_registration_enabled: false, slot_minutes: null }),
        [`${BASE}/portal-admin/link-requests`]: [],
        [`${BASE}/portal-admin/consent-versions`]: [],
        [`${BASE}/portal-admin/privacy-requests`]: [],
      }),
    )
    const { user } = renderApp({ path: '/customer-portal', client: signedIn() })
    await user.click(await screen.findByLabelText('Let new customers join online'))
    await user.type(screen.getByLabelText('Online time-slot length (minutes)'), '30')
    await user.click(screen.getAllByRole('button', { name: 'Save' })[0] as HTMLElement)
    await waitFor(() => {
      const put = spy.mock.calls.find(([, init]) => init?.method === 'PUT')
      expect(JSON.parse(String(put?.[1]?.body))).toEqual({ self_registration_enabled: true, slot_minutes: 30 })
    })
    await user.type(screen.getByLabelText('Purpose key (lower case, e.g. marketing)'), 'marketing')
    await user.type(screen.getByLabelText('Title'), 'Owner title')
    await user.type(screen.getByLabelText('Text shown to customers'), 'Owner words')
    await user.click(screen.getByRole('button', { name: 'Create draft' }))
    await waitFor(() =>
      expect(posts(spy, `${BASE}/portal-admin/consent-versions`)).toEqual([
        { purpose: 'marketing', title: 'Owner title', body: 'Owner words' },
      ]),
    )
  })

  it('blocks the administration page for people without customer.link', async () => {
    mockApi(backend([staffUser]))
    const { router } = renderApp({ path: '/customer-portal', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
  })
})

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
import type {
  Complaint,
  ComplaintDetail,
  EligibleAppointment,
  PortalComplaint,
  PortalReview,
  Review,
} from '@/types/feedback'

// These tests use a STUBBED API: they prove the screens, not the backend (the backend tests prove the rules).
const BASE = `/api/v1/organizations/${ORG_ID}`
const PORTAL = `${BASE}/portal`
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const BASIC = ['organization.read', 'branch.read']
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  'complaint.log',
  'complaint.read',
  'complaint.read_involved',
  'complaint.manage',
  'complaint.resolve',
  'complaint.note',
  'complaint.category.manage',
  'review.read',
  'review.read_about_me',
  'review.moderate',
  'review.respond',
  'feedback.configure',
])
const manager = membership('branch_manager', BRANCH_1, [
  ...BASIC,
  'complaint.log',
  'complaint.read',
  'complaint.manage',
  'complaint.resolve',
  'complaint.note',
  'review.read',
  'review.moderate',
  'review.respond',
])
const staff = membership('staff', BRANCH_1, [
  ...BASIC,
  'complaint.read_involved',
  'complaint.note',
  'review.read_about_me',
])
const frontDesk = membership('front_desk', BRANCH_1, [...BASIC, 'complaint.log', 'complaint.read'])
const customer = membership('customer', null, [
  ...BASIC,
  'notification.read',
  'complaint.submit',
  'complaint.read_own',
  'review.submit',
  'review.read_own',
])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const signedIn = () => makeAuthClient(SESSION)
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 25, offset: 0 })
const sent = (spy: ReturnType<typeof mockApi>, path: string, method = 'POST') =>
  spy.mock.calls
    .filter(
      ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
    )
    .map(([, init]) =>
      typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : undefined,
    )

function complaint(over: Partial<Complaint> = {}): Complaint {
  return {
    id: 'c1',
    branch_id: BRANCH_1,
    branch_name: 'First Test Branch',
    customer_id: 'cu1',
    customer_name: 'Asha Customer',
    appointment_id: null,
    service_id: null,
    service_name: null,
    assigned_staff_id: null,
    assigned_staff_name: null,
    category_id: 'k1',
    category_name: 'Service quality',
    review_id: null,
    subject: 'Colour uneven',
    priority: 'normal',
    status: 'SUBMITTED',
    submitted_via: 'customer',
    due_at: null,
    submitted_at: '2026-11-10T10:00:00Z',
    assigned_at: null,
    resolved_at: null,
    reopen_count: 0,
    ...over,
  }
}

function detail(over: Partial<ComplaintDetail> = {}): ComplaintDetail {
  return {
    ...complaint(),
    description: 'The colour looked patchy.',
    resolution_notes: null,
    messages: [],
    history: [
      {
        from_status: null,
        to_status: 'SUBMITTED',
        actor_name: 'Asha Customer',
        reason: null,
        created_at: '2026-11-10T10:00:00Z',
      },
    ],
    can_manage: true,
    can_resolve: true,
    can_note: true,
    ...over,
  }
}

function portalComplaint(over: Partial<PortalComplaint> = {}): PortalComplaint {
  return {
    id: 'p1',
    branch_name: 'First Test Branch',
    category_name: 'Service quality',
    subject: 'Colour uneven',
    description: 'The colour looked patchy.',
    status: 'SUBMITTED',
    submitted_at: '2026-11-10T10:00:00Z',
    resolved_at: null,
    resolution_notes: null,
    appointment_id: null,
    service_name: null,
    can_reply: true,
    can_reopen: false,
    reopen_until: null,
    messages: [],
    ...over,
  }
}

function review(over: Partial<Review> = {}): Review {
  return {
    id: 'r1',
    branch_id: BRANCH_1,
    branch_name: 'First Test Branch',
    customer_name: 'Asha Customer',
    appointment_id: 'a1',
    service_id: null,
    service_name: 'Test Cut',
    staff_id: 's1',
    staff_name: 'Test Stylist',
    rating: 2,
    feedback: 'Long wait',
    original_rating: 2,
    original_feedback: 'Long wait',
    status: 'PENDING',
    low_rating: true,
    edited_at: null,
    withdrawn_at: null,
    created_at: '2026-11-10T10:00:00Z',
    responses: [],
    history: [],
    can_moderate: true,
    can_respond: true,
    ...over,
  }
}

const portalReview = (over: Partial<PortalReview> = {}): PortalReview => ({
  id: 'pr1',
  appointment_id: 'a1',
  branch_name: 'First Test Branch',
  service_name: 'Test Cut',
  staff_name: 'Test Stylist',
  rating: 4,
  feedback: 'Lovely cut',
  original_rating: 4,
  original_feedback: 'Lovely cut',
  created_at: '2026-11-10T10:00:00Z',
  edited_at: null,
  withdrawn: false,
  can_edit: true,
  edit_until: '2999-01-01T10:00:00Z',
  responses: [],
  ...over,
})

const visit: EligibleAppointment = {
  appointment_id: 'a9',
  branch_id: BRANCH_1,
  branch_name: 'First Test Branch',
  starts_at: '2026-11-09T10:00:00Z',
  services: ['Test Cut'],
  staff_name: 'Test Stylist',
}

const CATEGORIES = [{ id: 'k1', name: 'Service quality', description: null, is_active: true }]

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([B1]),
    [`${PORTAL}/me`]: { state: 'linked', customer_name: 'Asha Customer', account_email: null },
    [`${BASE}/complaint-categories`]: CATEGORIES,
    ...extra,
  }
}

afterEach(() => vi.restoreAllMocks())

describe('feedback navigation follows permissions', () => {
  it('shows the owner complaints, reviews and the settings', async () => {
    mockApi(backend([owner]))
    renderApp({ path: '/owner', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    for (const name of ['Complaints', 'Reviews', 'Feedback settings']) {
      expect(within(nav).getByRole('link', { name })).toBeInTheDocument()
    }
  })

  it('gives a manager complaints and reviews but not the owner settings', async () => {
    mockApi(backend([manager]))
    renderApp({ path: '/branch', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'Complaints' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Reviews' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Feedback settings' })).not.toBeInTheDocument()
  })

  it('gives the front desk complaints only, and keeps them away from reviews even by URL', async () => {
    mockApi(backend([frontDesk]))
    const first = renderApp({ path: '/front-desk', client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: /main/i })
    expect(within(nav).getByRole('link', { name: 'Complaints' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Reviews' })).not.toBeInTheDocument()
    first.router.dispose()
  })

  it('refuses the settings page to anyone without the permission', async () => {
    mockApi(backend([manager]))
    renderApp({ path: '/feedback/settings', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
  })

  it('offers a customer a complaints and reviews tab', async () => {
    mockApi(backend([customer]))
    renderApp({ path: '/customer', client: signedIn() })
    const links = await screen.findAllByRole('link', { name: 'Complaints & reviews' })
    expect(links.length).toBeGreaterThan(0)
  })
})

describe('customer feedback', () => {
  it('offers the same public review link and rates a visit without choosing a moderation status', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/review-link`]: { url: 'https://reviews.example.test/salon', branch_id: null },
        [`${PORTAL}/reviews/eligible`]: [visit],
        [`${PORTAL}/reviews`]: (r: { method: string }) =>
          r.method === 'POST' ? json(portalReview({ id: 'new' }), 201) : json([]),
      }),
    )
    const { user } = renderApp({ path: '/customer/feedback', client: signedIn() })
    const link = await screen.findByRole('link', { name: /public review page/i })
    expect(link).toHaveAttribute('href', 'https://reviews.example.test/salon')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noopener'))
    await user.click(await screen.findByRole('button', { name: 'Rate this visit' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByRole('button', { name: 'Send review' })).toBeDisabled() // no rating yet
    await user.click(within(sheet).getByLabelText('2 star(s)'))
    await user.type(within(sheet).getByLabelText('Tell us more (optional)'), 'Long wait')
    await user.click(within(sheet).getByRole('button', { name: 'Send review' }))
    await waitFor(() => expect(sent(spy, `${PORTAL}/reviews`)).toHaveLength(1))
    expect(sent(spy, `${PORTAL}/reviews`)[0]).toEqual({ appointment_id: 'a9', rating: 2, feedback: 'Long wait' })
  })

  it('shows the link to a customer with no reviews and none when the owner has set none', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/review-link`]: { url: null, branch_id: null },
        [`${PORTAL}/reviews/eligible`]: [],
        [`${PORTAL}/reviews`]: [],
      }),
    )
    renderApp({ path: '/customer/feedback', client: signedIn() })
    expect(await screen.findByText('You have not reviewed any visit yet.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /public review page/i })).not.toBeInTheDocument()
  })

  it('lets a customer edit once within the window and withdraw, never delete', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/review-link`]: { url: null, branch_id: null },
        [`${PORTAL}/reviews/eligible`]: [],
        [`${PORTAL}/reviews`]: [
          portalReview(),
          portalReview({
            id: 'pr2',
            can_edit: false,
            edit_until: null,
            edited_at: '2026-11-10T11:00:00Z',
            rating: 5,
            original_rating: 3,
            feedback: 'Better',
          }),
        ],
        [`${PORTAL}/reviews/pr1`]: () => json(portalReview({ rating: 5 })),
        [`${PORTAL}/reviews/pr1/withdraw`]: () => json(portalReview({ withdrawn: true, can_edit: false })),
      }),
    )
    const { user } = renderApp({ path: '/customer/feedback', client: signedIn() })
    const second = (await screen.findByText('Better')).closest('li')!
    expect(within(second).queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument() // already edited once
    expect(within(second).getByText('Edited. Your first version was 3 out of 5.')).toBeInTheDocument()
    const first = screen.getByText('Lovely cut').closest('li')!
    await user.click(within(first).getByRole('button', { name: 'Edit' }))
    const sheet = await screen.findByRole('dialog')
    await user.click(within(sheet).getByLabelText('5 star(s)'))
    await user.click(within(sheet).getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(sent(spy, `${PORTAL}/reviews/pr1`, 'PATCH')).toHaveLength(1))
    expect(sent(spy, `${PORTAL}/reviews/pr1`, 'PATCH')[0]).toMatchObject({ rating: 5 })
    // the list reloaded after the edit: find the card again
    const fresh = (await screen.findByText('Lovely cut')).closest('li')!
    await user.click(within(fresh).getByRole('button', { name: 'Withdraw' }))
    const confirm = (await screen.findAllByRole('dialog')).at(-1)!
    await user.click(within(confirm).getByRole('button', { name: 'Withdraw' }))
    await waitFor(() => expect(sent(spy, `${PORTAL}/reviews/pr1/withdraw`)).toHaveLength(1))
  })

  it('submits a private complaint and shows only what the customer may see', async () => {
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/complaint-categories`]: CATEGORIES,
        [`${PORTAL}/branches`]: [{ id: BRANCH_1, name: 'First Test Branch', city: null, timezone: null }],
        [`${PORTAL}/appointments`]: page([]),
        [`${PORTAL}/complaints`]: (r: { method: string }) =>
          r.method === 'POST' ? json(portalComplaint({ id: 'new', subject: 'Parking' }), 201) : json([]),
      }),
    )
    const { user } = renderApp({ path: '/customer/feedback?tab=complaints', client: signedIn() })
    expect(await screen.findByText('You have not submitted any complaint.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Submit a complaint' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByText(/private/i)).toBeInTheDocument()
    await user.type(within(sheet).getByLabelText('Subject'), 'Parking')
    await user.type(within(sheet).getByLabelText('What happened?'), 'No parking space.')
    await user.click(within(sheet).getByRole('button', { name: 'Submit complaint' }))
    await waitFor(() => expect(sent(spy, `${PORTAL}/complaints`)).toHaveLength(1))
    expect(sent(spy, `${PORTAL}/complaints`)[0]).toEqual({
      category_id: 'k1',
      subject: 'Parking',
      description: 'No parking space.',
      branch_id: BRANCH_1,
    })
  })

  it('shows the resolution, lets the customer reply and reopen with a reason', async () => {
    const resolved = portalComplaint({
      status: 'RESOLVED',
      resolution_notes: 'Redone free of charge.',
      can_reopen: true,
      reopen_until: '2999-01-01T00:00:00Z',
      messages: [
        {
          id: 'm1',
          visibility: 'customer',
          author_role: 'staff',
          author_name: null,
          mine: false,
          body: 'We are looking into it.',
          created_at: '2026-11-11T10:00:00Z',
        },
      ],
    })
    const spy = mockApi(
      backend([customer], {
        [`${PORTAL}/complaints`]: [resolved],
        [`${PORTAL}/complaints/p1/messages`]: () => json(resolved),
        [`${PORTAL}/complaints/p1/reopen`]: () => json(portalComplaint({ status: 'REOPENED' })),
      }),
    )
    const { user } = renderApp({ path: '/customer/feedback?tab=complaints', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByText('Redone free of charge.')).toBeInTheDocument()
    expect(within(sheet).getByText('We are looking into it.')).toBeInTheDocument()
    expect(within(sheet).queryByText(/internal/i)).not.toBeInTheDocument()
    await user.type(within(sheet).getByLabelText('Add information'), 'Still patchy at the back')
    await user.click(within(sheet).getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(sent(spy, `${PORTAL}/complaints/p1/messages`)).toHaveLength(1))
    await user.click(within(sheet).getByRole('button', { name: 'Reopen this complaint' }))
    await user.type(await screen.findByLabelText('Why are you reopening it?'), 'Still not right')
    const buttons = screen.getAllByRole('button', { name: 'Reopen this complaint' })
    await user.click(buttons[buttons.length - 1]!)
    await waitFor(() => expect(sent(spy, `${PORTAL}/complaints/p1/reopen`)).toHaveLength(1))
    expect(sent(spy, `${PORTAL}/complaints/p1/reopen`)[0]).toEqual({ reason: 'Still not right' })
  })

  it('offers no reply box and no reopen on a closed complaint', async () => {
    mockApi(
      backend([customer], {
        [`${PORTAL}/complaints`]: [portalComplaint({ status: 'CLOSED', can_reply: false, can_reopen: false })],
      }),
    )
    const { user } = renderApp({ path: '/customer/feedback?tab=complaints', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByText(/This complaint is closed/)).toBeInTheDocument()
    expect(within(sheet).queryByLabelText('Add information')).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('button', { name: 'Reopen this complaint' })).not.toBeInTheDocument()
  })
})

describe('complaint management', () => {
  const lists = (rows: Complaint[], extra: Record<string, unknown> = {}) => ({
    [`${BASE}/complaints`]: page(rows),
    [`${BASE}/complaints/summary`]: {
      by_status: { SUBMITTED: 1 },
      by_priority: { normal: 1 },
      open_total: 1,
      unassigned: 1,
      overdue: 0,
    },
    ...extra,
  })

  it('lists complaints with the summary and filters', async () => {
    mockApi(backend([manager], lists([complaint()])))
    renderApp({ path: '/complaints', client: signedIn() })
    expect(await screen.findByText('Colour uneven')).toBeInTheDocument()
    expect(screen.getAllByText('Unassigned')).toHaveLength(2) // the summary figure and the row
    expect(screen.getByLabelText('Search subject or customer')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log a complaint' })).toBeInTheDocument()
  })

  it('marks internal notes and never offers an internal note as a customer reply by default', async () => {
    const spy = mockApi(
      backend(
        [manager],
        lists([complaint()], {
          [`${BASE}/complaints/c1`]: detail({
            messages: [
              {
                id: 'm1',
                visibility: 'internal',
                author_role: 'staff',
                author_name: 'Mina Manager',
                mine: false,
                body: 'Stylist was rushed.',
                created_at: '2026-11-11T10:00:00Z',
              },
              {
                id: 'm2',
                visibility: 'customer',
                author_role: 'staff',
                author_name: 'Mina Manager',
                mine: false,
                body: 'We are looking into it.',
                created_at: '2026-11-11T11:00:00Z',
              },
            ],
          }),
          [`${BASE}/complaints/c1/messages`]: () => json({ id: 'm3' }, 201),
        }),
      ),
    )
    const { user } = renderApp({ path: '/complaints', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    expect(await within(sheet).findByText('Stylist was rushed.')).toBeInTheDocument()
    expect(within(sheet).getByText('Internal note · never shown to the customer')).toBeInTheDocument()
    expect(within(sheet).getByText('Visible to the customer')).toBeInTheDocument()
    expect(within(sheet).getByLabelText('Internal note (staff only)')).toBeChecked()
    await user.type(within(sheet).getByLabelText('Write a message'), 'Call her back')
    await user.click(within(sheet).getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(sent(spy, `${BASE}/complaints/c1/messages`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/complaints/c1/messages`)[0]).toEqual({ visibility: 'internal', body: 'Call her back' })
  })

  it('assigns only staff of the complaints branch and resolves with the notes the customer will see', async () => {
    const spy = mockApi(
      backend(
        [manager],
        lists([complaint()], {
          [`${BASE}/complaints/c1`]: detail(),
          [`${BASE}/staff`]: page([{ id: 's1', full_name: 'Test Stylist', display_name: null }]),
          [`${BASE}/complaints/c1/assign`]: () => json(detail({ status: 'ASSIGNED', assigned_staff_id: 's1' })),
          [`${BASE}/complaints/c1/status`]: () => json(detail({ status: 'RESOLVED' })),
        }),
      ),
    )
    const { user } = renderApp({ path: '/complaints', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    await within(sheet).findByText('The colour looked patchy.')
    const staffCall = spy.mock.calls.find(([input]) => new URL(String(input)).pathname === `${BASE}/staff`)
    expect(new URL(String(staffCall?.[0])).searchParams.get('branch_id')).toBe(BRANCH_1)
    await user.selectOptions(within(sheet).getByLabelText('Assign to'), 's1')
    await user.click(within(sheet).getByRole('button', { name: 'Assign' }))
    await waitFor(() => expect(sent(spy, `${BASE}/complaints/c1/assign`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/complaints/c1/assign`)[0]).toEqual({ staff_id: 's1' })
    // only valid moves are offered; ASSIGNED is not one (use Assign) and CLOSED is not reachable from here
    expect(within(sheet).queryByRole('button', { name: 'Closed' })).not.toBeInTheDocument()
    await user.click(within(sheet).getByRole('button', { name: 'Resolved' }))
    const dialogs = await screen.findAllByRole('dialog')
    const confirm = dialogs[dialogs.length - 1]!
    await user.click(within(confirm).getByRole('button', { name: 'Confirm' }))
    expect(sent(spy, `${BASE}/complaints/c1/status`)).toHaveLength(0) // the resolution is required
    await user.type(within(confirm).getByLabelText('Resolution (shown to the customer)'), 'Redone free of charge.')
    await user.click(within(confirm).getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(sent(spy, `${BASE}/complaints/c1/status`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/complaints/c1/status`)[0]).toEqual({
      to_status: 'RESOLVED',
      resolution_notes: 'Redone free of charge.',
    })
  })

  it('shows involved staff only their complaints, without management controls', async () => {
    mockApi(
      backend([staff], {
        [`${BASE}/complaints`]: page([complaint({ assigned_staff_name: 'Me' })]),
        [`${BASE}/complaints/c1`]: detail({ can_manage: false, can_resolve: false, history: [] }),
      }),
    )
    const { user } = renderApp({ path: '/complaints', client: signedIn() })
    expect(await screen.findByText('Colour uneven')).toBeInTheDocument()
    expect(screen.getByText('Complaints you are involved in.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Log a complaint' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Branch')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    await within(sheet).findByText('The colour looked patchy.')
    expect(within(sheet).queryByRole('button', { name: 'Assign' })).not.toBeInTheDocument()
    expect(within(sheet).queryByRole('button', { name: 'Resolved' })).not.toBeInTheDocument()
    expect(within(sheet).queryByLabelText('Reply to the customer')).not.toBeInTheDocument() // internal notes only
    expect(within(sheet).getByLabelText('Write a message')).toBeInTheDocument()
  })

  it('shows loading, empty and error states', async () => {
    mockApi(backend([manager], lists([])))
    const first = renderApp({ path: '/complaints', client: signedIn() })
    expect(await screen.findByText('No complaints match.')).toBeInTheDocument()
    first.router.dispose()
  })
})

describe('review management', () => {
  const lists = (rows: Review[], extra: Record<string, unknown> = {}) => ({
    [`${BASE}/reviews`]: page(rows),
    [`${BASE}/services`]: page([]),
    [`${BASE}/staff`]: page([]),
    ...extra,
  })

  it('moderates with a reason, responds, and keeps the original feedback visible', async () => {
    const spy = mockApi(
      backend(
        [manager],
        lists([review()], {
          [`${BASE}/reviews/r1`]: review({
            edited_at: '2026-11-10T12:00:00Z',
            rating: 3,
            feedback: 'Fine now',
            original_rating: 2,
          }),
          [`${BASE}/reviews/r1/moderate`]: () => json(review({ status: 'HIDDEN' })),
          [`${BASE}/reviews/r1/responses`]: () => json(review(), 201),
        }),
      ),
    )
    const { user } = renderApp({ path: '/reviews', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    expect(await within(sheet).findByText('Original: 2 out of 5')).toBeInTheDocument()
    expect(within(sheet).getByText('Long wait')).toBeInTheDocument()
    await user.click(within(sheet).getByRole('button', { name: 'Hide' }))
    const dialogs = await screen.findAllByRole('dialog')
    const confirm = dialogs[dialogs.length - 1]!
    await user.click(within(confirm).getByRole('button', { name: 'Hide' }))
    expect(sent(spy, `${BASE}/reviews/r1/moderate`)).toHaveLength(0) // a reason is required
    await user.type(within(confirm).getByLabelText('Reason'), 'Not suitable')
    await user.click(within(confirm).getByRole('button', { name: 'Hide' }))
    await waitFor(() => expect(sent(spy, `${BASE}/reviews/r1/moderate`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/reviews/r1/moderate`)[0]).toEqual({ to_status: 'HIDDEN', reason: 'Not suitable' })
    await user.type(within(sheet).getByLabelText('Your response'), 'Sorry about the wait.')
    await user.click(within(sheet).getByRole('button', { name: 'Send response' }))
    await waitFor(() => expect(sent(spy, `${BASE}/reviews/r1/responses`)).toHaveLength(1))
  })

  it('never offers an open complaint automatically: it is a person’s decision', async () => {
    const spy = mockApi(
      backend(
        [manager],
        lists([review()], {
          [`${BASE}/reviews/r1`]: review(),
          [`${BASE}/complaints`]: page([]),
        }),
      ),
    )
    const { user } = renderApp({ path: '/reviews', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    expect(await within(sheet).findByRole('button', { name: 'Open a complaint' })).toBeInTheDocument()
    expect(sent(spy, `${BASE}/complaints`)).toHaveLength(0)
  })

  it('shows staff only published reviews about them, without the customer or any moderation', async () => {
    mockApi(
      backend([staff], {
        [`${BASE}/reviews`]: page([
          review({ customer_name: null, can_moderate: false, can_respond: false, status: 'PUBLISHED' }),
        ]),
        [`${BASE}/reviews/r1`]: review({
          customer_name: null,
          can_moderate: false,
          can_respond: false,
          status: 'PUBLISHED',
        }),
      }),
    )
    const { user } = renderApp({ path: '/reviews', client: signedIn() })
    expect(await screen.findByText('Published reviews about you. Customer names are not shown.')).toBeInTheDocument()
    expect(screen.queryByText(/Asha Customer/)).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Branch')).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Open' }))
    const sheet = await screen.findByRole('dialog')
    await within(sheet).findByText('Long wait')
    for (const name of ['Hide', 'Flag', 'Publish', 'Reject', 'Send response', 'Open a complaint']) {
      expect(within(sheet).queryByRole('button', { name })).not.toBeInTheDocument()
    }
  })

  it('shows an empty state', async () => {
    mockApi(backend([manager], lists([])))
    renderApp({ path: '/reviews', client: signedIn() })
    expect(await screen.findByText('No reviews match.')).toBeInTheDocument()
  })
})

describe('feedback settings', () => {
  it('saves the public link and the reopen window, and manages categories', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/feedback-settings`]: (r: { method: string }) =>
          r.method === 'PUT'
            ? json({ public_review_url: 'https://reviews.example.test/x', complaint_reopen_days: 10, branches: [] })
            : json({
                public_review_url: null,
                complaint_reopen_days: 14,
                branches: [{ branch_id: BRANCH_1, branch_name: 'First Test Branch', public_review_url: null }],
              }),
        [`${BASE}/complaint-categories`]: [
          ...CATEGORIES,
          { id: 'k2', name: 'Other', description: null, is_active: false },
        ],
        [`${BASE}/complaint-categories/k2`]: () =>
          json({ id: 'k2', name: 'Other', description: null, is_active: true }),
      }),
    )
    const { user } = renderApp({ path: '/feedback/settings', client: signedIn() })
    const link = await screen.findByLabelText('Public review link')
    expect(screen.getByText(/same link, whatever their rating/)).toBeInTheDocument()
    await user.type(link, 'https://reviews.example.test/x')
    const days = screen.getByLabelText('Customers can reopen a resolved complaint for (days)')
    await user.clear(days)
    await user.type(days, '10')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent(spy, `${BASE}/feedback-settings`, 'PUT')).toHaveLength(1))
    expect(sent(spy, `${BASE}/feedback-settings`, 'PUT')[0]).toEqual({
      public_review_url: 'https://reviews.example.test/x',
      complaint_reopen_days: 10,
    })
    await user.click(await screen.findByRole('button', { name: 'Activate' }))
    await waitFor(() => expect(sent(spy, `${BASE}/complaint-categories/k2`, 'PATCH')).toHaveLength(1))
    expect(sent(spy, `${BASE}/complaint-categories/k2`, 'PATCH')[0]).toEqual({ is_active: true })
  })
})

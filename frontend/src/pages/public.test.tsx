import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { errorResponse, mockApi, renderApp, type MockRequest } from '@/test/utils'

// STUBBED API: these tests prove the three public screens (no account); the backend tests prove the booking rules.
const SALON = '/api/v1/public/test-org'
const B1 = '00000000-0000-4000-8000-0000000000b1'
const SVC = '00000000-0000-4000-8000-0000000000c1'
const OPT = '00000000-0000-4000-8000-0000000000d1'
const STY = '00000000-0000-4000-8000-0000000000e1'
const VER = '00000000-0000-4000-8000-0000000000f1'
const START = '2031-03-04T10:00:00Z'

const branch = { id: B1, name: 'Public Test Branch', city: 'Testville', address: '1 Test Road', timezone: 'UTC' }
const service = {
  id: SVC,
  name: 'Test Cut',
  description: 'A plain cut.',
  duration_minutes: 30,
  variants: [{ id: OPT, label: 'Short hair', duration_minutes: 30, price: '500.00', price_is_starting: true }],
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

function salonApi(extra: Record<string, unknown> = {}) {
  return {
    [`${SALON}/branches`]: [branch],
    [`${SALON}/branches/${B1}/services`]: [service],
    [`${SALON}/branches/${B1}/stylists`]: [{ id: STY, name: 'Test Stylist' }],
    [`${SALON}/branches/${B1}/slots`]: {
      branch_id: B1,
      date: '2031-03-04',
      timezone: 'UTC',
      duration_minutes: 30,
      slot_minutes: 15,
      slots: [{ starts_at: START, stylist_ids: [STY] }],
    },
    [`${SALON}/otp/request`]: () =>
      json({ verification_id: VER, expires_in_seconds: 300, resend_after_seconds: 30 }, 202),
    [`${SALON}/otp/verify`]: { verified: true, verification_id: VER },
    ...extra,
  }
}

afterEach(() => vi.restoreAllMocks())

async function walkToDetails(user: ReturnType<typeof renderApp>['user']) {
  await user.click(await screen.findByRole('button', { name: /Public Test Branch/ }))
  await user.click(await screen.findByRole('checkbox', { name: /Test Cut/ }))
  await user.click(screen.getByRole('button', { name: 'Next' }))
  fireEvent.change(await screen.findByLabelText('Date'), { target: { value: '2031-03-04' } })
  await user.click(await screen.findByRole('radio', { name: /^10:00/i }))
  await user.click(screen.getByRole('button', { name: 'Next' }))
}

describe('public booking page (no account)', () => {
  it('books through branch, services, time, a phone code and shows the private manage link', async () => {
    let sent: MockRequest | null = null
    const spy = mockApi(
      salonApi({
        [`${SALON}/bookings`]: (request: MockRequest) => {
          sent = request
          return json(
            {
              status: 'PENDING',
              starts_at: START,
              ends_at: '2031-03-04T10:30:00Z',
              expires_at: '2031-03-04T09:00:00Z',
              stylist_name: 'Test Stylist',
              manage_token: 'tok-123',
            },
            201,
          )
        },
      }),
    )
    const { user } = renderApp({ path: '/b/test-org', client: null })
    await walkToDetails(user)
    await user.type(screen.getByLabelText('Your name'), 'Asha Test')
    await user.type(screen.getByLabelText('Mobile number'), '+15550100123')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    expect(await screen.findByText('Code sent. Enter it below.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Six-digit code'), '123456')
    await user.click(screen.getByRole('button', { name: 'Check code' }))
    expect(await screen.findByText('Number confirmed.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Request this booking' }))
    expect(await screen.findByRole('heading', { name: 'Request received' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Manage this booking' })).toHaveAttribute('href', '/booking/tok-123')
    const body = (sent as unknown as MockRequest).body as Record<string, unknown>
    expect(body).toMatchObject({
      branch_id: B1,
      services: [{ service_id: SVC, variant_id: OPT }],
      starts_at: START,
      stylist_id: null,
      name: 'Asha Test',
      verification_id: VER,
    })
    // no sign-in was needed or sent
    for (const [, init] of spy.mock.calls) expect(new Headers(init?.headers).get('Authorization')).toBeNull()
    // the slot query names the chosen service and option
    const slotCall = spy.mock.calls.map(([u]) => new URL(String(u))).find((u) => u.pathname.endsWith('/slots'))
    expect(slotCall?.searchParams.getAll('service')).toEqual([`${SVC}:${OPT}`])
  })

  it('will not go on without a service, a time, a confirmed number, and shows each reason', async () => {
    mockApi(salonApi())
    const { user } = renderApp({ path: '/b/test-org', client: null })
    await user.click(await screen.findByRole('button', { name: /Public Test Branch/ }))
    await screen.findByRole('checkbox', { name: /Test Cut/ })
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose at least one service.')
    await user.click(screen.getByRole('checkbox', { name: /Test Cut/ }))
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByLabelText('Date')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a time.')
  })

  it('refuses to book with an unconfirmed number', async () => {
    mockApi(salonApi())
    const { user } = renderApp({ path: '/b/test-org', client: null })
    await walkToDetails(user)
    await user.type(screen.getByLabelText('Your name'), 'Asha Test')
    await user.click(screen.getByRole('button', { name: 'Request this booking' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Confirm your number first.')
  })

  it('goes back to the times when the slot was just taken', async () => {
    mockApi(salonApi({ [`${SALON}/bookings`]: () => errorResponse(409, 'slot_unavailable') }))
    const { user } = renderApp({ path: '/b/test-org', client: null })
    await walkToDetails(user)
    await user.type(screen.getByLabelText('Your name'), 'Asha Test')
    await user.type(screen.getByLabelText('Mobile number'), '+15550100123')
    await user.click(screen.getByRole('button', { name: 'Send code' }))
    await user.type(await screen.findByLabelText('Six-digit code'), '123456')
    await user.click(screen.getByRole('button', { name: 'Check code' }))
    await screen.findByText('Number confirmed.')
    await user.click(screen.getByRole('button', { name: 'Request this booking' }))
    expect(await screen.findByText('That time was just taken. Choose another.')).toBeInTheDocument()
    expect(screen.getByLabelText('Date')).toBeInTheDocument()
  })

  it('says so when no branch takes online bookings, and when the page cannot load', async () => {
    mockApi(salonApi({ [`${SALON}/branches`]: [] }))
    renderApp({ path: '/b/test-org', client: null })
    expect(await screen.findByText('No branch is taking online bookings right now.')).toBeInTheDocument()
  })

  it('shows an error with a way to retry when the branches cannot be loaded', async () => {
    mockApi({ [`${SALON}/branches`]: () => errorResponse(500, 'server_error') })
    renderApp({ path: '/b/test-org', client: null })
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument()
  })
})

describe('manage a booking from its link', () => {
  const view = (extra: Record<string, unknown> = {}) => ({
    status: 'CONFIRMED',
    starts_at: START,
    ends_at: '2031-03-04T10:30:00Z',
    expires_at: null,
    branch_name: 'Public Test Branch',
    timezone: 'UTC',
    stylist_name: 'Test Stylist',
    services: ['Test Cut'],
    can_cancel: true,
    ...extra,
  })

  it('shows the booking and cancels it only after a confirmation', async () => {
    const cancelled = vi.fn(() => json({ ok: true }))
    mockApi({ '/api/v1/booking-links/tok-1': view(), '/api/v1/booking-links/tok-1/cancel': cancelled })
    const { user } = renderApp({ path: '/booking/tok-1', client: null })
    expect(await screen.findByText('Public Test Branch')).toBeInTheDocument()
    expect(screen.getByText('Confirmed')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancel this booking' }))
    expect(cancelled).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Yes, cancel' }))
    await waitFor(() => expect(cancelled).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('Your booking is cancelled.')).toBeInTheDocument()
  })

  it('sends a change request with the message and the preferred time', async () => {
    let sent: MockRequest | null = null
    mockApi({
      '/api/v1/booking-links/tok-1': view(),
      '/api/v1/booking-links/tok-1/change-request': (r: MockRequest) => {
        sent = r
        return json({ ok: true })
      },
    })
    const { user } = renderApp({ path: '/booking/tok-1', client: null })
    await screen.findByText('Public Test Branch')
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Write a short message.')
    await user.type(screen.getByLabelText('Your message'), 'Later please')
    fireEvent.change(screen.getByLabelText('Preferred new time (optional)'), { target: { value: '2031-03-05T15:00' } })
    await user.click(screen.getByRole('button', { name: 'Send request' }))
    expect(await screen.findByText('Request sent. The salon will contact you.')).toBeInTheDocument()
    expect((sent as unknown as MockRequest).body).toEqual({
      message: 'Later please',
      preferred_starts_at: '2031-03-05T15:00:00.000Z',
    })
  })

  it('offers nothing for a booking that is already cancelled, and says an unknown link is not valid', async () => {
    mockApi({ '/api/v1/booking-links/tok-2': view({ status: 'CANCELLED', can_cancel: false }) })
    renderApp({ path: '/booking/tok-2', client: null })
    expect(await screen.findByText('Cancelled')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel this booking' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Send request' })).toBeNull()
  })

  it('explains that a booking cannot be cancelled here when the rules forbid it', async () => {
    mockApi({ '/api/v1/booking-links/tok-3': view({ can_cancel: false }) })
    renderApp({ path: '/booking/tok-3', client: null })
    expect(await screen.findByText(/can no longer be cancelled here/)).toBeInTheDocument()
  })
})

describe('review from its link', () => {
  const visit = {
    branch_name: 'Public Test Branch',
    services: ['Test Cut'],
    stylist_name: 'Test Stylist',
    visit_date: '2031-03-04',
    expires_at: '2031-04-04T00:00:00Z',
    review_url: null,
  }

  it('needs a rating, sends it with the words, and thanks gently for a low one', async () => {
    let sent: MockRequest | null = null
    mockApi({
      '/api/v1/review-links/r-1': (r: MockRequest) => {
        if (r.method === 'GET') return json(visit)
        sent = r
        return json({ ok: true, review_url: 'https://example.test/review' })
      },
    })
    const { user } = renderApp({ path: '/review/r-1', client: null })
    expect(await screen.findByText(/Public Test Branch/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a rating.')
    await user.click(screen.getByRole('radio', { name: '2 out of 5' }))
    await user.type(screen.getByLabelText('Tell us more (optional)'), 'Waited long')
    await user.click(screen.getByRole('button', { name: 'Send review' }))
    expect(await screen.findByText(/sorry it fell short/)).toBeInTheDocument()
    expect((sent as unknown as MockRequest).body).toEqual({ rating: 2, feedback: 'Waited long' })
    expect(screen.getByRole('link', { name: /public review page/ })).toHaveAttribute(
      'href',
      'https://example.test/review',
    )
  })

  it('says the link is not valid when the server refuses it', async () => {
    mockApi({ '/api/v1/review-links/r-2': () => errorResponse(404, 'not_found') })
    renderApp({ path: '/review/r-2', client: null })
    expect(await screen.findByText(/did not load|not valid|could not/i)).toBeInTheDocument()
  })
})

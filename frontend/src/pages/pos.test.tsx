import { cleanup, screen, waitFor } from '@testing-library/react'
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
import type { Invoice, InvoicePreview, PosCatalogue } from '@/types/billing'

// STUBBED API with artificial fixtures, These prove the
// Signature screen drives the SAME money logic: same request bodies, same idempotency, same blocking rules.
const BASE = `/api/v1/organizations/${ORG_ID}`
const BR = `${BASE}/branches/${BRANCH_1}`
const CUSTOMER_ID = '00000000-0000-4000-8000-0000000000c1'
const VARIANT_ID = '00000000-0000-4000-8000-0000000000e2'
const SERVICE_ID = '00000000-0000-4000-8000-0000000000e1'
const IST_BRANCH = { ...makeBranch(BRANCH_1, 'First Test Branch', 'T1'), timezone: 'Asia/Kolkata' }

const reception = membership('receptionist', BRANCH_1, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'staff.read',
  'appointment.read',
  'appointment.create',
  'notification.read',
  'invoice.read',
  'invoice.create',
  'payment.record',
  'discount.apply',
  'refund.approve',
  'membership.read',
  'membership.issue',
])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 25, offset: 0 })

const catalogue: PosCatalogue = {
  is_member: false,
  card_not_valid_here: false,
  tax_configured: true,
  services: [
    {
      service_id: SERVICE_ID,
      name: 'Test Cut',
      category: null,
      audience: 'all',
      variants: [
        {
          variant_id: VARIANT_ID,
          label: 'Short',
          regular_price: '1500.00',
          member_price: '1300.00',
          member_available: true,
          is_starting_price: false,
          price_status: 'ok',
          price_code: null,
          price_message: null,
          unit_price: '1500.00',
        },
      ],
    },
  ],
}

function quote(over: Partial<InvoicePreview> = {}): InvoicePreview {
  return {
    customer_id: CUSTOMER_ID,
    is_member: false,
    tax_rate_percent: '12.00',
    sales: [],
    lines: [
      {
        index: 0,
        variant_id: VARIANT_ID,
        description: 'Test Cut - Short',
        quantity: 1,
        price_basis: 'regular',
        unit_price: '1500.00',
        gross_amount: '1500.00',
        discount_amount: '0.00',
        net_amount: '1500.00',
        tax_amount: '160.71',
        status: 'ok',
        code: null,
        message: null,
        regular_price: '1500.00',
      },
    ],
    subtotal: '1500.00',
    discount_total: '0.00',
    total: '1500.00',
    tax_total: '160.71',
    issues: [],
    can_issue: true,
    allow_outstanding_balance: false,
    ...over,
  }
}

const issuedInvoice = { id: 'inv-1', invoice_number: 'T1-000001', total: '1500.00', payment_status: 'paid' } as Invoice

function handlers(extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe([reception]),
    [`${BASE}/branches`]: branchPage([IST_BRANCH]),
    [`${BASE}/customers`]: page([
      {
        id: CUSTOMER_ID,
        full_name: 'Test Customer',
        phone: '+91 90000 00000',
        email: null,
        notes: null,
        status: 'active',
      },
    ]),
    [`${BR}/billing/catalogue`]: catalogue,
    [`${BR}/invoices/preview`]: () => json(quote()),
    ...extra,
  }
}

const sent = (spy: ReturnType<typeof mockApi>, path: string) =>
  spy.mock.calls
    .filter(
      ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === 'POST',
    )
    .map(([, init]) => ({
      headers: new Headers(init?.headers),
      body: typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : undefined,
    }))

async function startBill(user: ReturnType<typeof renderApp>['user']) {
  await user.type(await screen.findByLabelText('Search by name or phone'), 'te')
  await user.click(await screen.findByRole('button', { name: /Test Customer/ }))
  await user.click(await screen.findByRole('button', { name: 'Add Test Cut Short' }))
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('Point of sale', () => {
  it('shows the service menu with regular and member prices and an empty ticket before anything is added', async () => {
    mockApi(handlers())
    renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'New bill' })).toBeInTheDocument()
    const add = await screen.findByRole('button', { name: 'Add Test Cut Short' })
    expect(add).toHaveTextContent('₹1,500.00')
    expect(add).toHaveTextContent('Member ₹1,300.00')
    expect(screen.getByText('Add a service to start the bill.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
  })

  it('bills a customer and sends the single idempotent request', async () => {
    const spy = mockApi(handlers({ [`${BR}/invoices`]: () => json(issuedInvoice, 201) }))
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    expect(await screen.findByText('Total to pay')).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Pay in full by Cash' }))
    const issue = screen.getByRole('button', { name: 'Issue invoice' })
    await waitFor(() => expect(issue).toBeEnabled())
    await user.click(issue)
    expect(await screen.findByRole('heading', { name: /Invoice T1-000001 issued/ })).toBeInTheDocument()
    const [call] = sent(spy, `${BR}/invoices`)
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f]{32}$/)
    expect(call?.body?.payments).toEqual([{ method: 'cash', amount: '1500.00' }])
    // only choices go to the server, never a tax figure or total
    expect(Object.keys(call?.body ?? {}).sort()).toEqual(['customer_id', 'lines', 'payments'])
    expect(call?.body?.lines).toEqual([{ variant_id: VARIANT_ID, quantity: 1 }])
  })

  it('changes the quantity with the stepper and has the server re-price it', async () => {
    const spy = mockApi(handlers())
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    const fewer = await screen.findByRole('button', { name: /One fewer/ })
    expect(fewer).toBeDisabled() // never below one
    await user.click(screen.getByRole('button', { name: /One more/ }))
    await waitFor(() =>
      expect(
        sent(spy, `${BR}/invoices/preview`).some(
          (c) => JSON.stringify((c.body?.lines as { quantity: number }[] | undefined)?.[0]?.quantity) === '2',
        ),
      ).toBe(true),
    )
  })

  it('opens the price choice by itself when the server needs one, and offers the regular price', async () => {
    mockApi(
      handlers({
        [`${BR}/invoices/preview`]: () =>
          json(
            quote({
              can_issue: false,
              lines: [
                {
                  ...quote().lines[0]!,
                  status: 'needs_choice',
                  net_amount: null,
                  message: 'There is no member price for this service.',
                },
              ],
            }),
          ),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    expect(await screen.findByText('There is no member price for this service.')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: /Charge the regular price/ })).toBeInTheDocument()
  })

  it('blocks issuing and says why when the server reports an issue', async () => {
    mockApi(
      handlers({
        [`${BR}/invoices/preview`]: () =>
          json(
            quote({
              can_issue: false,
              issues: [{ code: 'price_missing', message: 'A price is missing.', line_index: 0 }],
            }),
          ),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    expect(await screen.findByText('This bill cannot be issued yet')).toBeInTheDocument()
    expect(screen.getByText('A price is missing.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
  })

  it('does not allow issuing until the payments add up to the total', async () => {
    mockApi(handlers())
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Add payment method' }))
    await user.type(await screen.findByLabelText('Amount (₹)'), '100')
    expect(await screen.findByText('The payments must add up to the total.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
  })

  it('says why a branch without GST cannot bill', async () => {
    mockApi(handlers({ [`${BR}/billing/catalogue`]: { ...catalogue, tax_configured: false } }))
    renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    expect(await screen.findByText('GST is not set up for this branch')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
  })

  it('reuses the idempotency key when the same bill is retried after a failure', async () => {
    let attempts = 0
    const spy = mockApi(
      handlers({
        [`${BR}/invoices`]: () => {
          attempts += 1
          return attempts === 1
            ? json({ error: { code: 'server_error', message: 'x', request_id: 'r' } }, 500)
            : json(issuedInvoice, 201)
        },
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: makeAuthClient(SESSION) })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Pay in full by Cash' }))
    const issue = screen.getByRole('button', { name: 'Issue invoice' })
    await waitFor(() => expect(issue).toBeEnabled())
    await user.click(issue)
    await waitFor(() => expect(attempts).toBe(1))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    expect(await screen.findByRole('heading', { name: /Invoice T1-000001 issued/ })).toBeInTheDocument()
    const keys = sent(spy, `${BR}/invoices`).map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
  })
})

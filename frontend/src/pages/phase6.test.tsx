import { screen, waitFor, within } from '@testing-library/react'
import type { MockRequest } from '@/test/utils'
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
import type { Invoice, InvoicePreview, PosCatalogue } from '@/types/billing'

const BASE = `/api/v1/organizations/${ORG_ID}`
const BR = `${BASE}/branches/${BRANCH_1}`
const CUSTOMER_ID = '00000000-0000-4000-8000-0000000000c1'
const VARIANT_ID = '00000000-0000-4000-8000-0000000000e2'
const SERVICE_ID = '00000000-0000-4000-8000-0000000000e1'
const INVOICE_ID = '00000000-0000-4000-8000-0000000000f1'
const IST_BRANCH = { ...makeBranch(BRANCH_1, 'First Test Branch', 'T1'), timezone: 'Asia/Kolkata' }

const BASIC = [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'staff.read',
  'appointment.read',
  'appointment.create',
  'notification.read',
]
const reception = membership('receptionist', BRANCH_1, [
  ...BASIC,
  'invoice.read',
  'invoice.create',
  'payment.record',
  'discount.apply',
  'refund.approve',
  'membership.read',
  'membership.issue',
])
const accountant = membership('accountant', BRANCH_1, [
  'organization.read',
  'branch.read',
  'invoice.read',
  'report.financial',
  'cash.reconcile',
])
const staffUser = membership('staff', BRANCH_1, ['organization.read', 'branch.read', 'attendance.punch'])
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  'invoice.read',
  'invoice.create',
  'invoice.cancel',
  'payment.record',
  'discount.apply',
  'refund.approve',
  'membership.read',
  'membership.issue',
  'membership.manage',
  'cash.reconcile',
  'report.financial',
  'billing.configure',
])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 25, offset: 0 })
const signedIn = () => makeAuthClient(SESSION)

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

function invoice(over: Partial<Invoice> = {}): Invoice {
  return {
    id: INVOICE_ID,
    branch_id: BRANCH_1,
    invoice_number: 'T1-000001',
    kind: 'service',
    status: 'issued',
    customer_id: CUSTOMER_ID,
    customer_name: 'Test Customer',
    issued_at: '2031-03-03T05:30:00Z',
    total: '1400.00',
    amount_paid: '1400.00',
    amount_refunded: '0.00',
    balance_due: '0.00',
    payment_status: 'paid',
    member_pricing_applied: false,
    appointment_id: null,
    subtotal: '1500.00',
    discount_total: '100.00',
    taxable_total: '1250.00',
    tax_total: '150.00',
    tax_rate_percent: '12.00',
    tax_treatment: 'inclusive',
    service_total: '1400.00',
    sales_total: '0.00',
    client_feedback: null,
    client_source: null,
    seller: { branch_name: 'First Test Branch' },
    customer: { full_name: 'Test Customer', phone: '+91 90000 00000' },
    note: null,
    issued_by_name: 'Front Desk',
    cancelled_at: null,
    cancel_reason: null,
    lines: [
      {
        id: 'l1',
        description: 'Test Cut - Short',
        quantity: 1,
        price_basis: 'regular',
        unit_price: '1500.00',
        gross_amount: '1500.00',
        discount_amount: '100.00',
        net_amount: '1400.00',
        tax_amount: '150.00',
        discount_reason: 'festival offer',
        discount_by_name: 'Front Desk',
        discount_at: '2031-03-03T05:30:00Z',
        pricing_note: null,
        staff_name: 'Test Stylist',
      },
    ],
    payments: [
      {
        id: 'p1',
        kind: 'payment',
        method: 'upi',
        amount: '1400.00',
        reference: null,
        reason: null,
        recorded_by_name: 'Front Desk',
        recorded_at: '2031-03-03T05:31:00Z',
      },
    ],
    ...over,
  }
}

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([IST_BRANCH]),
    ...extra,
  }
}

const sent = (spy: ReturnType<typeof mockApi>, path: string, method = 'POST') =>
  spy.mock.calls
    .filter(
      ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
    )
    .map(([, init]) => ({
      headers: new Headers(init?.headers),
      body: typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : undefined,
    }))

afterEach(() => vi.restoreAllMocks())

async function startBill(user: ReturnType<typeof renderApp>['user']) {
  await user.type(await screen.findByLabelText('Search by name or phone'), 'te')
  await user.click(await screen.findByRole('button', { name: /Test Customer/ }))
  await user.click(await screen.findByRole('button', { name: 'Add Test Cut Short' }))
}

describe('billing navigation and access', () => {
  it('shows the receptionist the billing screens they may use and hides the rest', async () => {
    mockApi(backend([reception]))
    renderApp({ path: '/billing/new', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'New bill' })).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Invoices' }).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('link', { name: 'Membership' }).length).toBeGreaterThan(0)
    expect(screen.queryByRole('link', { name: 'Billing settings' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Daily collection' })).not.toBeInTheDocument()
  })

  it('gives the accountant read-only billing pages', async () => {
    mockApi(backend([accountant]))
    renderApp({ path: '/billing/invoices', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Invoices' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'New bill' })).not.toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Daily collection' }).length).toBeGreaterThan(0)
  })

  it('keeps staff out of every billing page', async () => {
    mockApi(backend([staffUser]))
    const { router } = renderApp({ path: '/billing/invoices', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).not.toBe('/billing/invoices'))
    expect(screen.queryByRole('heading', { name: 'Invoices' })).not.toBeInTheDocument()
  })
})

describe('the point of sale', () => {
  const handlers = (extra: Record<string, unknown> = {}) =>
    backend([reception], {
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
    })

  it('bills a customer, takes a full payment and sends one idempotent request', async () => {
    const spy = mockApi(
      handlers({
        [`${BR}/invoices`]: () => json(invoice({ total: '1500.00', amount_paid: '1500.00' }), 201),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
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
    // the bill never carries tax or totals from the browser: only choices
    expect(Object.keys(call?.body ?? {}).sort()).toEqual(['customer_id', 'lines', 'payments'])
    expect(call?.body?.lines).toEqual([{ variant_id: VARIANT_ID, quantity: 1 }])
  })

  it('sells a product with the bill and sends it as a sale line, with feedback and source', async () => {
    const spy = mockApi(
      handlers({
        [`${BR}/invoices/preview`]: () =>
          json(
            quote({
              sales: [
                {
                  index: 0,
                  description: 'Test Serum',
                  quantity: 2,
                  unit_price: '400.00',
                  net_amount: '800.00',
                  tax_amount: '85.71',
                },
              ],
              subtotal: '2300.00',
              total: '2300.00',
              tax_total: '246.42',
            }),
          ),
        [`${BR}/invoices`]: () =>
          json(invoice({ total: '2300.00', service_total: '1500.00', sales_total: '800.00' }), 201),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Add a product sale' }))
    await user.type(screen.getByLabelText('Product'), 'Test Serum')
    await user.type(screen.getByLabelText('Price (₹)'), '800')
    // the bill shows service total and sales total separately (from the server's figures)
    expect(await screen.findByText('Sales total')).toBeInTheDocument()
    expect(screen.getByText('Service total')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Client feedback (optional)'), 'Very happy')
    await user.type(screen.getByLabelText('Client source (optional)'), 'Instagram')
    await user.click(await screen.findByRole('button', { name: 'Pay in full by Cash' }))
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    await screen.findByRole('heading', { name: /issued/ })
    const body = sent(spy, `${BR}/invoices`)[0]?.body
    expect(body?.sales).toEqual([{ description: 'Test Serum', quantity: 1, unit_price: '800' }])
    expect(body?.client_feedback).toBe('Very happy')
    expect(body?.client_source).toBe('Instagram')
    // still only choices and typed values: no totals or tax from the browser
    expect(Object.keys(body ?? {}).sort()).toEqual(
      ['client_feedback', 'client_source', 'customer_id', 'lines', 'payments', 'sales'].sort(),
    )
  })

  it('offers retail products, fills a configured price and links the sale to the product', async () => {
    const SHAMPOO = '00000000-0000-4000-8000-0000000000d9'
    const spy = mockApi(
      handlers({
        [`${BR}/retail-products`]: [
          { id: SHAMPOO, name: 'Test Retail Shampoo', brand: null, base_unit: 'piece', retail_price: '249.00' },
          { id: 'other', name: 'Unpriced Item', brand: null, base_unit: 'piece', retail_price: null },
        ],
        [`${BR}/invoices`]: () => json(invoice(), 201),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Add a product sale' }))
    await screen.findByRole('option', { name: 'Test Retail Shampoo' })
    await user.selectOptions(screen.getByLabelText('Product from the catalogue (optional)'), SHAMPOO)
    expect(screen.getByLabelText('Product', { exact: true })).toHaveValue('Test Retail Shampoo')
    expect(screen.getByLabelText('Price (₹)')).toHaveValue('249.00') // the configured price is offered
    await user.selectOptions(screen.getByLabelText('Product from the catalogue (optional)'), 'other')
    expect(screen.getByLabelText('Price (₹)')).toHaveValue('249.00') // a product with no price never overwrites with zero
    await user.selectOptions(screen.getByLabelText('Product from the catalogue (optional)'), SHAMPOO)
    await user.click(await screen.findByRole('button', { name: 'Pay in full by Cash' }))
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    await screen.findByRole('heading', { name: /issued/ })
    const [call] = sent(spy, `${BR}/invoices`)
    expect(call?.body?.sales).toEqual([
      { description: 'Test Retail Shampoo', quantity: 1, unit_price: '249.00', product_id: SHAMPOO },
    ])
  })

  it('does not issue until the payments match the total', async () => {
    mockApi(handlers())
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Add payment method' }))
    await user.type(screen.getByLabelText('Amount (₹)'), '1000')
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
    expect(screen.getByText(/The payments must add up to the total/)).toBeInTheDocument()
  })

  it('supports a split between UPI and card', async () => {
    const spy = mockApi(handlers({ [`${BR}/invoices`]: () => json(invoice(), 201) }))
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Add payment method' }))
    await user.click(screen.getByRole('button', { name: 'Add payment method' }))
    const amounts = screen.getAllByLabelText('Amount (₹)')
    const methods = screen.getAllByRole('combobox')
    await user.selectOptions(methods[0] as HTMLElement, 'upi')
    await user.selectOptions(methods[1] as HTMLElement, 'card')
    await user.type(amounts[0] as HTMLElement, '900')
    await user.type(amounts[1] as HTMLElement, '600')
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    await screen.findByRole('heading', { name: /issued/ })
    expect(sent(spy, `${BR}/invoices`)[0]?.body?.payments).toEqual([
      { method: 'upi', amount: '900.00' },
      { method: 'card', amount: '600.00' },
    ])
  })

  it('says why a branch without GST cannot bill and blocks issuing', async () => {
    mockApi(
      handlers({
        [`${BR}/billing/catalogue`]: { ...catalogue, tax_configured: false },
        [`${BR}/invoices/preview`]: () =>
          json(
            quote({
              tax_rate_percent: null,
              total: null,
              subtotal: null,
              tax_total: null,
              discount_total: null,
              can_issue: false,
              issues: [
                { code: 'tax_not_configured', message: 'GST is not configured for this branch.', line_index: null },
              ],
            }),
          ),
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    expect(await screen.findByText('GST is not set up for this branch')).toBeInTheDocument()
    await startBill(user)
    expect(await screen.findByText('GST is not configured for this branch.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
  })

  it('asks the receptionist to confirm the regular price when a member service has no member price', async () => {
    const spy = mockApi(
      handlers({
        [`${BR}/invoices/preview`]: (request: MockRequest) => {
          const lines = (request.body as { lines: { accept_regular_price?: boolean }[] }).lines
          return json(
            lines[0]?.accept_regular_price
              ? quote({ is_member: true })
              : quote({
                  is_member: true,
                  total: null,
                  subtotal: null,
                  can_issue: false,
                  lines: [
                    {
                      ...quote().lines[0]!,
                      status: 'needs_choice',
                      unit_price: null,
                      net_amount: null,
                      code: 'member_price_unresolved',
                      message: 'This service has no member price (the menu shows NA or no value).',
                    },
                  ],
                  issues: [
                    { code: 'member_price_unresolved', message: 'This service has no member price.', line_index: 0 },
                  ],
                }),
          )
        },
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    const box = await screen.findByRole('checkbox', { name: /Charge the regular price/ })
    expect(screen.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
    await user.click(box)
    await waitFor(() =>
      expect(sent(spy, `${BR}/invoices/preview`).at(-1)?.body?.lines).toEqual([
        { variant_id: VARIANT_ID, quantity: 1, accept_regular_price: true },
      ]),
    )
  })

  it('reuses the idempotency key when the same bill is retried after a failure', async () => {
    let calls = 0
    const spy = mockApi(
      handlers({
        [`${BR}/invoices`]: () => {
          calls += 1
          return calls === 1
            ? json({ error: { code: 'internal_error', message: 'x', request_id: 'r' } }, 500)
            : json(invoice(), 201)
        },
      }),
    )
    const { user } = renderApp({ path: '/billing/new', client: signedIn() })
    await startBill(user)
    await user.click(await screen.findByRole('button', { name: 'Pay in full by UPI' }))
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: 'Issue invoice' }))
    await screen.findByRole('heading', { name: /issued/ })
    const keys = sent(spy, `${BR}/invoices`).map((c) => c.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBe(keys[1])
  })
})

describe('invoices', () => {
  const summary = {
    id: INVOICE_ID,
    branch_id: BRANCH_1,
    invoice_number: 'T1-000001',
    kind: 'service' as const,
    status: 'issued' as const,
    customer_id: CUSTOMER_ID,
    customer_name: 'Test Customer',
    issued_at: '2031-03-03T05:30:00Z',
    total: '1400.00',
    amount_paid: '1400.00',
    amount_refunded: '0.00',
    balance_due: '0.00',
    payment_status: 'paid' as const,
    member_pricing_applied: false,
  }
  const handlers = (who: ReturnType<typeof membership>[]) =>
    backend(who, {
      [`${BASE}/customers`]: page([]),
      [`${BASE}/invoices`]: page([summary]),
      [`${BASE}/invoices/${INVOICE_ID}`]: invoice(),
    })

  it('shows lines, discount reason, the ledger and the actions a receptionist may take', async () => {
    mockApi(handlers([reception]))
    const { user } = renderApp({ path: '/billing/invoices', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'T1-000001' }))
    const sheet = await screen.findByRole('dialog')
    expect(within(sheet).getByText(/festival offer/)).toBeInTheDocument()
    expect(within(sheet).getByText(/Payment · UPI/)).toBeInTheDocument()
    expect(within(sheet).getByRole('button', { name: 'Open PDF' })).toBeInTheDocument()
    expect(within(sheet).getByRole('button', { name: 'Refund' })).toBeInTheDocument()
    expect(within(sheet).queryByRole('button', { name: 'Cancel invoice' })).not.toBeInTheDocument()
  })

  it('lets an owner cancel and sends the reason', async () => {
    const spy = mockApi({
      ...handlers([owner]),
      [`${BASE}/invoices/${INVOICE_ID}/cancel`]: () => json(invoice({ status: 'cancelled' })),
    })
    const { user } = renderApp({ path: '/billing/invoices', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'T1-000001' }))
    const sheet = await screen.findByRole('dialog')
    await user.click(within(sheet).getByRole('button', { name: 'Cancel invoice' }))
    const dialogs = await screen.findAllByRole('dialog')
    const confirm = dialogs.at(-1) as HTMLElement
    await user.type(within(confirm).getByRole('textbox'), 'entered twice')
    await user.click(within(confirm).getByRole('button', { name: 'Cancel invoice' }))
    await waitFor(() =>
      expect(sent(spy, `${BASE}/invoices/${INVOICE_ID}/cancel`)[0]?.body).toEqual({ reason: 'entered twice' }),
    )
  })

  it('records a refund with a reason and an idempotency key', async () => {
    const spy = mockApi({
      ...handlers([reception]),
      [`${BASE}/invoices/${INVOICE_ID}/refunds`]: () => json(invoice({ amount_refunded: '100.00' }), 201),
    })
    const { user } = renderApp({ path: '/billing/invoices', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'T1-000001' }))
    const sheet = await screen.findByRole('dialog')
    await user.click(within(sheet).getByRole('button', { name: 'Refund' }))
    const form = await within(sheet).findByRole('form', { name: 'Refund' })
    const refundButton = within(form).getByRole('button', { name: 'Refund' })
    expect(refundButton).toBeDisabled()
    await user.type(within(form).getByLabelText('Refund amount (₹)'), '100')
    await user.type(within(form).getByLabelText('Reason for the refund'), 'service redone')
    await user.click(refundButton)
    await waitFor(() => expect(sent(spy, `${BASE}/invoices/${INVOICE_ID}/refunds`)).toHaveLength(1))
    const call = sent(spy, `${BASE}/invoices/${INVOICE_ID}/refunds`)[0]
    expect(call?.body).toEqual({ method: 'cash', amount: '100.00', reason: 'service redone' })
    expect(call?.headers.get('Idempotency-Key')).toBeTruthy()
  })
})

describe('collections and settings', () => {
  it('lists the day by method and explains a branch without a time zone', async () => {
    mockApi(
      backend([accountant], {
        [`${BR}/billing/summary`]: () =>
          json({
            business_date: '2031-03-03',
            timezone: 'Asia/Kolkata',
            invoices_issued: 2,
            membership_invoices: 0,
            invoices_cancelled: 0,
            invoiced_total: '1600.00',
            discount_total: '0.00',
            tax_total: '171.43',
            membership_fees: '0.00',
            outstanding_from_day: '0.00',
            methods: [
              { method: 'cash', received: '1000.00', refunded: '0.00', net: '1000.00' },
              { method: 'upi', received: '600.00', refunded: '0.00', net: '600.00' },
              { method: 'card', received: '0.00', refunded: '0.00', net: '0.00' },
            ],
            received_total: '1600.00',
            refunded_total: '0.00',
            net_total: '1600.00',
            reconciliation: null,
          }),
      }),
    )
    renderApp({ path: '/billing/collections', client: signedIn() })
    const row = (await screen.findByRole('row', { name: /UPI/ })) as HTMLElement
    expect(within(row).getAllByText('₹600.00').length).toBeGreaterThan(0)
    expect(screen.getByRole('form', { name: 'Cash count' })).toBeInTheDocument()
  })

  it('shows the missing time zone instead of guessing a business day', async () => {
    mockApi(
      backend([accountant], {
        [`${BR}/billing/summary`]: () =>
          json(
            {
              error: {
                code: 'invalid_request',
                message: 'no zone',
                request_id: 'r',
                reason: 'branch_timezone_missing',
              },
            },
            422,
          ),
      }),
    )
    renderApp({ path: '/billing/collections', client: signedIn() })
    expect(await screen.findByText(/no time zone yet/)).toBeInTheDocument()
  })

  it('lets only the owner configure GST, and sends nothing that was not typed', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BR}/billing/tax-settings`]: (request: MockRequest) =>
          request.method === 'PUT'
            ? json({
                branch_id: BRANCH_1,
                legal_name: null,
                address: null,
                gst_registration_number: null,
                tax_rate_percent: '5.00',
                configured: true,
              })
            : json({
                branch_id: BRANCH_1,
                legal_name: null,
                address: null,
                gst_registration_number: null,
                tax_rate_percent: null,
                configured: false,
              }),
        [`${BASE}/billing/settings`]: {
          membership_fee: '100.00',
          membership_fee_is_default: true,
          membership_branch_scope: null,
          membership_fee_tax: null,
          allow_outstanding_balance: false,
          discount_limit_percent: null,
          refund_limit_amount: null,
        },
      }),
    )
    const { user } = renderApp({ path: '/billing/settings', client: signedIn() })
    const rate = await screen.findByLabelText('GST rate (%)')
    expect(rate).toHaveValue('') // no assumed rate
    expect(screen.getByLabelText('Membership fee (₹)')).toHaveValue('100.00')
    // the owner's membership decisions start undecided and nothing is sent until one is chosen
    expect(screen.getByLabelText('Where a membership card is valid')).toHaveValue('')
    expect(screen.getByLabelText('GST on the membership fee')).toHaveValue('')
    await user.type(rate, '5')
    await user.click(screen.getAllByRole('button', { name: 'Save' })[0] as HTMLElement)
    await waitFor(() => expect(sent(spy, `${BR}/billing/tax-settings`, 'PUT')).toHaveLength(1))
    expect(sent(spy, `${BR}/billing/tax-settings`, 'PUT')[0]?.body).toEqual({
      legal_name: null,
      address: null,
      gst_registration_number: null,
      tax_rate_percent: '5',
    })
  })
  it('sends the membership scope and fee tax only once the owner picks them', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/billing/settings`]: (request: MockRequest) =>
          request.method === 'PUT'
            ? json({
                membership_fee: '100.00',
                membership_fee_is_default: false,
                membership_branch_scope: 'issuing_branch',
                membership_fee_tax: 'not_applied',
                allow_outstanding_balance: false,
                discount_limit_percent: null,
                refund_limit_amount: null,
              })
            : json({
                membership_fee: '100.00',
                membership_fee_is_default: true,
                membership_branch_scope: null,
                membership_fee_tax: null,
                allow_outstanding_balance: false,
                discount_limit_percent: null,
                refund_limit_amount: null,
              }),
        [`${BR}/billing/tax-settings`]: {
          branch_id: BRANCH_1,
          legal_name: null,
          address: null,
          gst_registration_number: null,
          tax_rate_percent: null,
          configured: false,
        },
      }),
    )
    const { user } = renderApp({ path: '/billing/settings', client: signedIn() })
    await user.selectOptions(await screen.findByLabelText('Where a membership card is valid'), 'issuing_branch')
    await user.selectOptions(screen.getByLabelText('GST on the membership fee'), 'not_applied')
    await user.click(screen.getAllByRole('button', { name: 'Save' })[1] as HTMLElement)
    await waitFor(() => expect(sent(spy, `${BASE}/billing/settings`, 'PUT')).toHaveLength(1))
    expect(sent(spy, `${BASE}/billing/settings`, 'PUT')[0]?.body).toMatchObject({
      membership_branch_scope: 'issuing_branch',
      membership_fee_tax: 'not_applied',
    })
  })
})

import type { Page, Route } from '@playwright/test'

/** Synthetic ids and people only. Nothing here is real data. */
export const ORG_ID = '00000000-0000-4000-8000-0000000000a0'
export const BRANCH_ID = '00000000-0000-4000-8000-0000000000b1'
export const CUSTOMER_ID = '00000000-0000-4000-8000-0000000000c1'
export const SERVICE_ID = '00000000-0000-4000-8000-0000000000e1'
export const VARIANT_ID = '00000000-0000-4000-8000-0000000000e2'
export const INVOICE_ID = '00000000-0000-4000-8000-0000000000f1'

export const API = 'http://127.0.0.1:8000'
export const BASE = `/api/v1/organizations/${ORG_ID}`
export const BR = `${BASE}/branches/${BRANCH_ID}`

export const RECEPTION_PERMISSIONS = [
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
]

export interface Captured {
  method: string
  path: string
  headers: Record<string, string>
  body: Record<string, unknown> | null
}

/** A signed-in session for the fake sign-in service (supabase-js reads it from browser storage). */
export async function signIn(page: Page): Promise<void> {
  const session = {
    access_token: 'e2e.fake.token',
    refresh_token: 'e2e-refresh',
    token_type: 'bearer',
    expires_in: 36000,
    expires_at: Math.floor(Date.now() / 1000) + 36000,
    user: {
      id: 'profile-1',
      aud: 'authenticated',
      role: 'authenticated',
      email: 'reception@example.test',
      app_metadata: {},
      user_metadata: { full_name: 'Test Receptionist' },
      created_at: '2026-01-01T00:00:00Z',
    },
  }
  await page.addInitScript((value) => {
    window.localStorage.setItem('sb-127-auth-token', JSON.stringify(value))
  }, session)
  // Any call to the fake sign-in service (token refresh, user lookup) is answered locally.
  await page.route('http://127.0.0.1:54321/**', (route) => route.fulfill({ status: 200, json: session }))
}

// The page (port 5199) and the stubbed API (port 8000) are different origins, so the browser needs CORS headers.
const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
  'access-control-expose-headers': 'Idempotent-Replay,Content-Disposition',
}
const reply = (route: Route, data: unknown, status = 200) => route.fulfill({ status, json: data, headers: CORS })

export interface ApiStub {
  calls: Captured[]
  sent: (method: string, path: string) => Captured[]
}

/** Stubs the backend for a receptionist at one branch. Records every request so tests can inspect what was sent. */
export async function stubReceptionApi(
  page: Page,
  extra: Record<string, (c: Captured) => unknown> = {},
): Promise<ApiStub> {
  const calls: Captured[] = []
  const branch = {
    id: BRANCH_ID,
    organization_id: ORG_ID,
    name: 'First Test Branch',
    branch_code: 'T1',
    address: null,
    city: 'Testville',
    state: null,
    country: null,
    status: 'active',
    timezone: 'Asia/Kolkata',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
  const catalogue = {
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
  const quote = {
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
  }
  const invoice = {
    id: INVOICE_ID,
    branch_id: BRANCH_ID,
    invoice_number: 'T1-000001',
    kind: 'service',
    status: 'issued',
    customer_id: CUSTOMER_ID,
    customer_name: 'Test Customer',
    issued_at: '2031-03-03T05:30:00Z',
    total: '1500.00',
    amount_paid: '1500.00',
    amount_refunded: '0.00',
    balance_due: '0.00',
    payment_status: 'paid',
    member_pricing_applied: false,
    appointment_id: null,
    subtotal: '1500.00',
    discount_total: '0.00',
    taxable_total: '1339.29',
    tax_total: '160.71',
    tax_rate_percent: '12.00',
    tax_treatment: 'inclusive',
    service_total: '1500.00',
    sales_total: '0.00',
    client_feedback: null,
    client_source: null,
    seller: { branch_name: 'First Test Branch' },
    customer: { full_name: 'Test Customer', phone: '+91 90000 00000' },
    note: null,
    issued_by_name: 'Test Receptionist',
    cancelled_at: null,
    cancel_reason: null,
    lines: [],
    payments: [],
  }
  const handlers: Record<string, (c: Captured) => unknown> = {
    '/api/v1/me': () => ({
      profile: { id: 'profile-1', full_name: 'Test Receptionist', email: 'reception@example.test' },
      organizations: [{ id: ORG_ID, name: 'Test Organization', slug: 'test-org', status: 'active' }],
      memberships: [
        { organization_id: ORG_ID, branch_id: BRANCH_ID, role_key: 'receptionist', permissions: RECEPTION_PERMISSIONS },
      ],
    }),
    [`${BASE}/branches`]: () => ({ items: [branch], total: 1, limit: 25, offset: 0 }),
    [`${BASE}/customers`]: () => ({
      items: [
        {
          id: CUSTOMER_ID,
          full_name: 'Test Customer',
          phone: '+91 90000 00000',
          email: null,
          notes: null,
          status: 'active',
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
    }),
    [`${BASE}/notifications`]: () => ({ items: [], total: 0, limit: 25, offset: 0 }),
    [`${BR}/billing/catalogue`]: () => catalogue,
    [`${BR}/invoices/preview`]: () => quote,
    [`${BR}/invoices`]: () => invoice,
    [`${BASE}/invoices/${INVOICE_ID}`]: () => invoice,
    ...extra,
  }
  await page.route(`${API}/**`, async (route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: CORS })
    const url = new URL(request.url())
    let body: Record<string, unknown> | null = null
    try {
      body = request.postDataJSON() as Record<string, unknown> | null
    } catch {
      body = null
    }
    const captured: Captured = { method: request.method(), path: url.pathname, headers: request.headers(), body }
    calls.push(captured)
    if (url.pathname === `${BASE}/invoices/${INVOICE_ID}/pdf`) {
      return route.fulfill({
        status: 200,
        contentType: 'application/pdf',
        headers: CORS,
        body: '%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF',
      })
    }
    const handler = handlers[url.pathname]
    if (!handler) return reply(route, { error: { code: 'not_found', message: 'No stub', request_id: 'e2e' } }, 404)
    return reply(route, handler(captured), request.method() === 'POST' && url.pathname === `${BR}/invoices` ? 201 : 200)
  })
  return {
    calls,
    sent: (method, path) => calls.filter((c) => c.method === method && c.path === path),
  }
}

import { expect, test, type Page, type Route } from '@playwright/test'
import { API, BASE, BRANCH_ID, ORG_ID, signIn } from './support'

/**
 * The inventory workflows in a real browser. As in the billing tests the API is stubbed in the browser, so these
 * prove the browser behaviour and the exact requests the page sends, not the server (pytest covers the server).
 */
const PRODUCT = '00000000-0000-4000-8000-0000000000d1'
const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': 'GET,POST,PUT,PATCH,DELETE,OPTIONS',
}
const MANAGER = [
  'organization.read',
  'branch.read',
  'product.read',
  'inventory.read',
  'inventory.receive',
  'inventory.adjust',
  'inventory.consume',
  'inventory.report',
]
const RECEPTION = ['organization.read', 'branch.read', 'invoice.create']

interface Sent {
  method: string
  path: string
  headers: Record<string, string>
  body: Record<string, unknown> | null
}

async function stub(page: Page, role: string, permissions: string[]) {
  const calls: Sent[] = []
  const level = {
    branch_id: BRANCH_ID,
    product_id: PRODUCT,
    product_name: 'Test Colour Tube',
    brand: null,
    kind: 'consumable',
    base_unit: 'g',
    category: null,
    quantity: '120.000',
    min_stock: null,
    is_available: true,
    is_negative: false,
    is_low: false,
    tracks_expiry: false,
    expired_quantity: '0.000',
  }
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
  const handlers: Record<string, unknown> = {
    '/api/v1/me': {
      profile: { id: 'profile-1', full_name: 'Test Manager', email: 'manager@example.test' },
      organizations: [{ id: ORG_ID, name: 'Test Organization', slug: 'test-org', status: 'active' }],
      memberships: [{ organization_id: ORG_ID, branch_id: BRANCH_ID, role_key: role, permissions }],
    },
    [`${BASE}/branches`]: { items: [branch], total: 1, limit: 25, offset: 0 },
    [`${BASE}/notifications`]: { items: [], total: 0, limit: 25, offset: 0 },
    [`${BASE}/inventory/products`]: { items: [level], total: 1, limit: 200, offset: 0 },
    [`${BASE}/stock/movements`]: { items: [], total: 0, limit: 15, offset: 0 },
    [`${BASE}/purchase-orders`]: { items: [], total: 0, limit: 100, offset: 0 },
    [`${BASE}/branches/${BRANCH_ID}/stock/entries`]: [],
    [`${BASE}/branches/${BRANCH_ID}/goods-receipts`]: { id: 'r1', lines: [] },
  }
  await page.route(`${API}/**`, async (route: Route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: CORS })
    const url = new URL(request.url())
    let body: Record<string, unknown> | null = null
    try {
      body = request.postDataJSON() as Record<string, unknown> | null
    } catch {
      body = null
    }
    calls.push({ method: request.method(), path: url.pathname, headers: request.headers(), body })
    const data = handlers[url.pathname]
    if (data === undefined) {
      return route.fulfill({
        status: 404,
        headers: CORS,
        json: { error: { code: 'not_found', message: 'No stub', request_id: 'e2e' } },
      })
    }
    return route.fulfill({ status: request.method() === 'POST' ? 201 : 200, headers: CORS, json: data })
  })
  return { sent: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) }
}

test.describe('inventory in the browser', () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page)
  })

  async function pick(page: Page) {
    await page.getByLabel('Product 1').waitFor()
    await expect(page.getByRole('option', { name: /Test Colour Tube/ })).toBeAttached()
    await page.getByLabel('Product 1').selectOption(PRODUCT)
  }

  test('a manager confirms goods received with one idempotent request', async ({ page }) => {
    const api = await stub(page, 'branch_manager', MANAGER)
    await page.goto('/inventory/inward')
    await expect(page.getByRole('heading', { name: 'Stock inward' })).toBeVisible()
    await pick(page)
    await page.getByLabel('Quantity', { exact: true }).fill('250')
    await expect(page.getByLabel('Unit', { exact: true })).toHaveValue('g')
    await page.getByRole('button', { name: 'Confirm receipt' }).click()
    await expect(page.getByText(/Receipt confirmed/)).toBeVisible()
    const sent = api.sent('POST', `${BASE}/branches/${BRANCH_ID}/goods-receipts`)
    expect(sent).toHaveLength(1)
    expect(sent[0]?.headers['idempotency-key']).toMatch(/^[0-9a-f]{32}$/)
    expect(sent[0]?.body?.lines).toEqual([{ product_id: PRODUCT, quantity: '250', unit: 'g' }])
  })

  test('outward stock needs a reason and is reachable by keyboard', async ({ page }) => {
    const api = await stub(page, 'branch_manager', MANAGER)
    await page.goto('/inventory/outward')
    await pick(page)
    await page.getByLabel('Quantity', { exact: true }).fill('30')
    const record = page.getByRole('button', { name: 'Record' })
    await expect(record).toBeDisabled()
    await page.getByLabel('Reason (required)').fill('spilled')
    await expect(record).toBeEnabled()
    await record.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByText('Recorded.')).toBeVisible()
    const sent = api.sent('POST', `${BASE}/branches/${BRANCH_ID}/stock/entries`)
    expect(sent[0]?.body).toMatchObject({ movement_type: 'outward', reason: 'spilled' })
  })

  test('a receptionist sees no inventory screens', async ({ page }) => {
    await stub(page, 'receptionist', RECEPTION)
    await page.goto('/inventory')
    await expect(page.getByRole('link', { name: 'Stock inward' })).toHaveCount(0)
    await expect(page.getByRole('heading', { name: 'Inventory' })).toHaveCount(0)
  })
})

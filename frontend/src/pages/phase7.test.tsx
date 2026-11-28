import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MockRequest } from '@/test/utils'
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
import type { Dashboard, Level } from '@/types/inventory'

const BASE = `/api/v1/organizations/${ORG_ID}`
const IST = { ...makeBranch(BRANCH_1, 'First Test Branch', 'T1'), timezone: 'Asia/Kolkata' }
const PRODUCT = '00000000-0000-4000-8000-0000000000d1'
const GROUP_PRODUCT = '00000000-0000-4000-8000-0000000000d2'
const MAPPING = '00000000-0000-4000-8000-0000000000e1'
const APPT_SERVICE = '00000000-0000-4000-8000-0000000000e2'

const BASIC = ['organization.read', 'branch.read', 'catalogue.read', 'product.read']
const manager = membership('branch_manager', BRANCH_1, [
  ...BASIC,
  'inventory.read',
  'inventory.product.manage',
  'inventory.purchase.create',
  'inventory.receive',
  'inventory.adjust',
  'inventory.consume',
  'inventory.transfer',
  'inventory.import.preview',
  'inventory.report',
])
const accountant = membership('accountant', BRANCH_1, [...BASIC, 'inventory.read', 'inventory.report'])
const reception = membership('receptionist', BRANCH_1, ['organization.read', 'branch.read', 'invoice.create'])
const owner = membership('owner', null, [
  ...OWNER_PERMISSIONS,
  ...BASIC,
  'inventory.read',
  'inventory.configure',
  'inventory.supplier.manage',
  'inventory.import.preview',
  'inventory.import.approve',
  'inventory.receive',
  'inventory.adjust',
])

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 25, offset: 0 })
const signedIn = () => makeAuthClient(SESSION)

const level = (over: Partial<Level> = {}): Level => ({
  branch_id: BRANCH_1,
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
  ...over,
})

const dashboard = (over: Partial<Dashboard> = {}): Dashboard => ({
  branch_id: BRANCH_1,
  products_tracked: 3,
  products_with_stock: 2,
  low_stock: [],
  negative_stock: [level({ quantity: '-50.000', is_negative: true })],
  expired_batches: [],
  expiring_soon: [],
  recent_movements: [],
  consumption_last_30_days: [],
  receipts_last_30_days: { receipts: 1, lines: 2 },
  pending_retail_postings: 0,
  branches: [],
  low_stock_threshold_note: 'x',
  ...over,
})

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([IST]),
    [`${BASE}/inventory/products`]: page([
      level(),
      level({ product_id: GROUP_PRODUCT, product_name: 'Other Tube', quantity: '10.000' }),
    ]),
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

async function pickProduct(user: ReturnType<typeof renderApp>['user']) {
  const select = await screen.findByLabelText('Product 1')
  await screen.findByRole('option', { name: /Test Colour Tube/ }) // the product list loads after the form appears
  await user.selectOptions(select, PRODUCT)
}

afterEach(() => vi.restoreAllMocks())

describe('inventory navigation and access', () => {
  it('shows a manager the inventory screens their rights allow and hides the owner-only ones', async () => {
    mockApi(backend([manager], { [`${BASE}/inventory/overview`]: dashboard() }))
    renderApp({ path: '/inventory', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Inventory' })).toBeInTheDocument()
    for (const name of ['Stock inward', 'Stock outward', 'Service usage', 'Transfers', 'Stock import']) {
      expect(screen.getAllByRole('link', { name }).length).toBeGreaterThan(0)
    }
    expect(screen.queryByRole('link', { name: 'Inventory settings' })).not.toBeInTheDocument()
  })

  it('gives the accountant read-only inventory screens and the receptionist none', async () => {
    mockApi(backend([accountant], { [`${BASE}/inventory/overview`]: dashboard() }))
    const first = renderApp({ path: '/inventory', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Inventory' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Stock inward' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Stock outward' })).not.toBeInTheDocument()
    first.router.dispose()
    vi.restoreAllMocks()
    mockApi(backend([reception]))
    renderApp({ path: '/inventory/inward', client: signedIn() })
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Stock inward' })).not.toBeInTheDocument())
  })
})

describe('inventory overview', () => {
  it('flags negative stock, explains that thresholds are never invented and shows empty states', async () => {
    mockApi(backend([manager], { [`${BASE}/inventory/overview`]: dashboard() }))
    renderApp({ path: '/inventory', client: signedIn() })
    expect(await screen.findByText('Negative stock', { selector: 'h2' })).toBeInTheDocument()
    expect(screen.getByText(/-50 g/)).toBeInTheDocument()
    expect(screen.getByText(/A product with no minimum is never reported as low/)).toBeInTheDocument()
    expect(screen.getByText('Nothing is below its minimum (or no minimums are set).')).toBeInTheDocument()
  })

  it('shows the product catalogue with stock and flags', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/inventory/products`]: page([
          level({ is_negative: true, quantity: '-4.000' }),
          level({ product_id: GROUP_PRODUCT, product_name: 'Low Tube', is_low: true, min_stock: '50.000' }),
        ]),
      }),
    )
    renderApp({ path: '/inventory/products', client: signedIn() })
    expect(await screen.findByRole('link', { name: 'Test Colour Tube' })).toBeInTheDocument()
    const table = within(screen.getByRole('table'))
    expect(table.getByText('Negative')).toBeInTheDocument()
    expect(table.getByText('Low')).toBeInTheDocument()
  })
})

describe('stock forms', () => {
  it('records goods received with one idempotent request and only the typed values', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/purchase-orders`]: page([]),
        [`${BASE}/branches/${BRANCH_1}/goods-receipts`]: () => json({ id: 'r1', lines: [] }, 201),
      }),
    )
    const { user } = renderApp({ path: '/inventory/inward', client: signedIn() })
    await screen.findByRole('heading', { name: 'Stock inward' })
    await pickProduct(user)
    await user.type(screen.getByLabelText('Quantity'), '250')
    expect(screen.getByLabelText('Unit')).toHaveValue('g')
    await user.click(screen.getByRole('button', { name: 'Confirm receipt' }))
    expect(await screen.findByText(/Receipt confirmed/)).toBeInTheDocument()
    const [call] = sent(spy, `${BASE}/branches/${BRANCH_1}/goods-receipts`)
    expect(call?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f]{32}$/)
    expect(call?.body?.lines).toEqual([{ product_id: PRODUCT, quantity: '250', unit: 'g' }])
    expect(Object.keys(call?.body ?? {}).sort()).toEqual(['lines', 'received_on'])
  })

  it('labels the unit cost as the price of ONE chosen unit and follows the unit (decision D1: never the line total)', async () => {
    mockApi(backend([manager], { [`${BASE}/purchase-orders`]: page([]) }))
    const { user } = renderApp({ path: '/inventory/inward', client: signedIn() })
    await pickProduct(user)
    expect(screen.getByLabelText('Unit cost per g (optional)')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Unit'), 'kg')
    expect(screen.getByLabelText('Unit cost per kg (optional)')).toBeInTheDocument()
    expect(screen.getByText(/The price of ONE kg, not the total of the line/)).toBeInTheDocument()
  })

  it('only offers the units that fit the product and refuses an incomplete line', async () => {
    mockApi(backend([manager], { [`${BASE}/purchase-orders`]: page([]) }))
    const { user } = renderApp({ path: '/inventory/inward', client: signedIn() })
    await pickProduct(user)
    const units = within(screen.getByLabelText('Unit'))
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(units).toEqual(['g', 'kg']) // a gram product never offers ml or pieces
    expect(screen.getByRole('button', { name: 'Confirm receipt' })).toBeDisabled()
  })

  it('needs a reason for outward stock and says negative stock is flagged, not blocked', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/stock/movements`]: page([]),
        [`${BASE}/branches/${BRANCH_1}/stock/entries`]: () => json([], 201),
      }),
    )
    const { user } = renderApp({ path: '/inventory/outward', client: signedIn() })
    await pickProduct(user)
    await user.type(screen.getByLabelText('Quantity'), '30')
    expect(
      screen.getByText(/Stock may go below zero; it is then flagged for review, never blocked/),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record' })).toBeDisabled()
    await user.type(screen.getByLabelText('Reason (required)'), 'spilled')
    await user.click(screen.getByRole('button', { name: 'Record' }))
    await screen.findByText('Recorded.')
    const [call] = sent(spy, `${BASE}/branches/${BRANCH_1}/stock/entries`)
    expect(call?.body).toMatchObject({ movement_type: 'outward', reason: 'spilled' })
    expect(call?.headers.get('Idempotency-Key')).toBeTruthy()
  })
})

describe('service usage', () => {
  const pending = {
    trigger: 'appointment_completed',
    items: [
      {
        appointment_service_id: APPT_SERVICE,
        invoice_line_id: null,
        service_name: 'Test Colour Service',
        variant_label: 'Short',
        service_date: '2026-11-17',
        staff_name: 'Test Stylist',
        reference: 'abc12345',
        has_approved_mapping: true,
      },
    ],
  }
  const preview = {
    service_name: 'Test Colour Service',
    variant_label: 'Short',
    service_date: '2026-11-17',
    already_confirmed: false,
    message: null,
    components: [
      {
        mapping_id: MAPPING,
        component_name: 'Colour group',
        quantity_mode: 'actual',
        quantity: null,
        quantity_min: null,
        quantity_max: null,
        unit: null,
        needs_entry: true,
        source_text: 'DEPENDS',
        options: [
          { product_id: PRODUCT, name: 'Test Colour Tube', brand: null, base_unit: 'g', stock: '120.000' },
          { product_id: GROUP_PRODUCT, name: 'Other Tube', brand: null, base_unit: 'g', stock: '10.000' },
        ],
      },
    ],
  }

  it('never guesses: a DEPENDS amount and the product used must be entered before confirming', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/consumption/pending`]: pending,
        [`${BASE}/consumption`]: (request: MockRequest) =>
          request.method === 'POST'
            ? json({ id: 'c1', status: 'confirmed', service_name: 'x', warnings: [], lines: [] }, 201)
            : json(page([])),
        [`${BASE}/consumption/preview`]: preview,
      }),
    )
    const { user } = renderApp({ path: '/inventory/consumption', client: signedIn() })
    expect(await screen.findByText('Test Colour Service')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm usage' }))
    expect(await screen.findByText(/The amount varies: enter what was actually used/)).toBeInTheDocument()
    const confirm = screen.getAllByRole('button', { name: 'Confirm usage' }).at(-1) as HTMLElement
    expect(confirm).toBeDisabled() // nothing entered yet
    await user.selectOptions(screen.getByLabelText('Product actually used'), GROUP_PRODUCT)
    expect(confirm).toBeDisabled() // still no quantity
    await user.type(screen.getByLabelText('Actual quantity used'), '30')
    await user.selectOptions(screen.getByLabelText('Unit'), 'g')
    await waitFor(() => expect(confirm).toBeEnabled())
    await user.click(confirm)
    await waitFor(() => expect(sent(spy, `${BASE}/consumption`)).toHaveLength(1))
    const [call] = sent(spy, `${BASE}/consumption`)
    expect(call?.body).toEqual({
      appointment_service_id: APPT_SERVICE,
      entries: [{ mapping_id: MAPPING, product_id: GROUP_PRODUCT, quantity: '30', unit: 'g' }],
    })
    expect(call?.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('says plainly when no approved mapping applies', async () => {
    mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/consumption/pending`]: pending,
        [`${BASE}/consumption`]: page([]),
        [`${BASE}/consumption/preview`]: {
          ...preview,
          components: [],
          message: 'No approved product mapping applies to this service, so there is nothing to record.',
        },
      }),
    )
    const { user } = renderApp({ path: '/inventory/consumption', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Confirm usage' }))
    expect(await screen.findByText(/nothing to record/)).toBeInTheDocument()
  })
})

describe('inventory settings and import', () => {
  it('starts every policy undecided and sends only what the owner chooses', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/inventory/settings`]: (request: MockRequest) =>
          json({
            consumption_trigger: request.method === 'PUT' ? 'invoice_issued' : null,
            effective_consumption_trigger: 'appointment_completed',
            consumption_trigger_is_default: true,
            retail_stock_posting: null,
            overuse_tolerance_percent: null,
            expiry_alert_days: null,
            kits_may_be_partial: null,
          }),
      }),
    )
    const { user } = renderApp({ path: '/inventory/settings', client: signedIn() })
    const trigger = await screen.findByLabelText('When is service usage waiting for confirmation?')
    expect(trigger).toHaveValue('')
    expect(screen.getByLabelText('When does a retail sale take stock?')).toHaveValue('')
    expect(screen.getByLabelText(/Overuse tolerance/)).toHaveValue('')
    expect(screen.getByLabelText('A kit may be used partly')).toHaveValue('')
    await user.selectOptions(trigger, 'invoice_issued')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(sent(spy, `${BASE}/inventory/settings`, 'PUT')).toHaveLength(1))
    expect(sent(spy, `${BASE}/inventory/settings`, 'PUT')[0]?.body).toEqual({
      consumption_trigger: 'invoice_issued', // the undecided kit policy is NOT sent as "no"
    })
  })

  it('shows the import safeguards and previews without approving', async () => {
    const spy = mockApi(
      backend([manager], {
        [`${BASE}/branches/${BRANCH_1}/inventory/imports/inspect`]: {
          filename: 'stock.csv',
          sha256: 'a'.repeat(64),
          units_note: 'Stock sheets usually carry no unit.',
          sheets: [
            { name: 'CSV', rows: 2, column_letters: ['A', 'B'], sample: [{ row: 1, cells: ['PRODUCTS', 'QTY'] }] },
          ],
        },
        [`${BASE}/branches/${BRANCH_1}/inventory/imports/preview`]: {
          batch: {
            id: 'b1',
            branch_id: BRANCH_1,
            source_filename: 'stock.csv',
            sheet_name: 'CSV',
            status: 'previewed',
            as_of_date: null,
            summary: {
              clean: 1,
              excluded: 1,
              section_labels: 0,
              blank_rows: 0,
              excluded_by_reason: {},
              same_file_already_approved: false,
            },
          },
          clean_rows: [
            {
              row: 2,
              name: 'Test Colour Tube',
              product_name: 'Test Colour Tube',
              quantity: '50',
              unit: 'g',
              base_quantity: '50.000',
              base_unit: 'g',
            },
          ],
          excluded_rows: [{ row: 3, name: 'Mystery', quantity_raw: '-4', reasons: ['negative_value'], notes: [] }],
        },
      }),
    )
    const { user } = renderApp({ path: '/inventory/import', client: signedIn() })
    expect(await screen.findByText(/Nothing is imported blindly/)).toBeInTheDocument()
    await user.upload(
      screen.getByLabelText('Stock sheet (.xlsx or .csv)'),
      new File(['PRODUCTS,QTY\nTest Colour Tube,50\n'], 'stock.csv', { type: 'text/csv' }),
    )
    await user.click(await screen.findByRole('button', { name: 'Preview' }))
    expect(await screen.findByText('1 rows are clean, 1 rows are excluded.')).toBeInTheDocument()
    expect(screen.getByText(/negative_value/)).toBeInTheDocument()
    // a manager may preview but never sees the approval controls
    expect(screen.queryByRole('button', { name: 'Approve and import clean rows' })).not.toBeInTheDocument()
    expect(screen.getByText('Only a person with the approval right can import these rows.')).toBeInTheDocument()
    expect(sent(spy, `${BASE}/inventory/imports/b1/approve`)).toHaveLength(0)
    const preview = sent(spy, `${BASE}/branches/${BRANCH_1}/inventory/imports/preview`)
    expect(preview).toHaveLength(1)
  })

  it('lists recent imports and lets an approver reject a preview without importing', async () => {
    const batch = (status: string) => ({
      id: 'b1',
      branch_id: BRANCH_1,
      source_filename: 'stock.csv',
      sheet_name: 'CSV',
      status,
      as_of_date: null,
      summary: {
        clean: 1,
        excluded: 0,
        section_labels: 0,
        blank_rows: 0,
        excluded_by_reason: {},
        same_file_already_approved: false,
      },
    })
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/inventory/imports`]: page([{ ...batch('approved'), id: 'old', source_filename: 'older.csv' }]),
        [`${BASE}/branches/${BRANCH_1}/inventory/imports/inspect`]: {
          filename: 'stock.csv',
          sha256: 'a'.repeat(64),
          units_note: 'n',
          sheets: [{ name: 'CSV', rows: 2, column_letters: ['A', 'B'], sample: [] }],
        },
        [`${BASE}/branches/${BRANCH_1}/inventory/imports/preview`]: {
          batch: batch('previewed'),
          clean_rows: [
            {
              row: 2,
              name: 'Tube',
              product_name: 'Tube',
              quantity: '5',
              unit: 'g',
              base_quantity: '5',
              base_unit: 'g',
            },
          ],
          excluded_rows: [],
        },
        [`${BASE}/inventory/imports/b1/reject`]: json(batch('rejected')),
      }),
    )
    const { user } = renderApp({ path: '/inventory/import', client: signedIn() })
    expect(await screen.findByText('older.csv')).toBeInTheDocument()
    expect(screen.getByText('Imported')).toBeInTheDocument()
    await user.upload(
      screen.getByLabelText('Stock sheet (.xlsx or .csv)'),
      new File(['PRODUCTS,QTY\nTube,5\n'], 'stock.csv', { type: 'text/csv' }),
    )
    await user.click(await screen.findByRole('button', { name: 'Preview' }))
    await user.click(await screen.findByRole('button', { name: 'Reject this preview' }))
    expect(await screen.findByText('Preview rejected. Nothing was imported.')).toBeInTheDocument()
    expect(sent(spy, `${BASE}/inventory/imports/b1/reject`)).toHaveLength(1)
    expect(sent(spy, `${BASE}/inventory/imports/b1/approve`)).toHaveLength(0)
  })
})

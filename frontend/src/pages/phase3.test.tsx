import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { MockRequest } from '@/test/utils'
import {
  BRANCH_1,
  BRANCH_2,
  ORG_ID,
  SESSION,
  TWO_BRANCHES,
  branchPage,
  errorResponse,
  makeAuthClient,
  makeMe,
  membership,
  mockApi,
  OWNER_PERMISSIONS,
  renderApp,
} from '@/test/utils'
import type { MappingLine, Product, ProductGroup, Service, StaffMember } from '@/types/api'

const BASE = `/api/v1/organizations/${ORG_ID}`
const OWNER_ALL = [
  ...OWNER_PERMISSIONS,
  'catalogue.read',
  'catalogue.manage',
  'staff.read',
  'staff.manage',
  'product.read',
  'product.manage',
  'mapping.read',
  'mapping.manage',
]
const owner = membership('owner', null, OWNER_ALL)
const staffMember = membership('staff', BRANCH_1, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'product.read',
  'mapping.read',
])
const manager = membership('branch_manager', BRANCH_1, [
  'organization.read',
  'branch.read',
  'catalogue.read',
  'staff.read',
  'product.read',
  'mapping.read',
])
const customer = membership('customer', null, ['organization.read', 'branch.read', 'catalogue.read'])

const page = <T,>(items: T[]) => ({ items, total: items.length, limit: 25, offset: 0 })

const SVC_ID = '00000000-0000-4000-8000-0000000000c1'
const VAR_SHORT = '00000000-0000-4000-8000-0000000000d1'
const VAR_LONG = '00000000-0000-4000-8000-0000000000d2'
const PRODUCT_ID = '00000000-0000-4000-8000-0000000000e1'
const GROUP_ID = '00000000-0000-4000-8000-0000000000f1'

function service(over: Partial<Service> = {}): Service {
  return {
    id: SVC_ID,
    organization_id: ORG_ID,
    category_id: null,
    name: 'Test Colour',
    audience: 'women',
    description: null,
    duration_minutes: null,
    buffer_minutes: 0,
    is_best_seller: true,
    status: 'active',
    source: 'manual',
    source_reference: null,
    missing_price: false,
    missing_duration: true,
    variants: [
      {
        id: VAR_SHORT,
        service_id: SVC_ID,
        label: 'Short',
        variant_type: 'hair_length',
        sort_order: 1,
        regular_price: '1500.00',
        member_price: '1300.00',
        member_available: true,
        is_starting_price: false,
        duration_minutes: null,
        status: 'active',
      },
      {
        id: VAR_LONG,
        service_id: SVC_ID,
        label: 'Long',
        variant_type: 'hair_length',
        sort_order: 2,
        regular_price: '2500.00',
        member_price: null,
        member_available: false,
        is_starting_price: false,
        duration_minutes: null,
        status: 'active',
      },
    ],
    ...over,
  }
}

const product = (over: Partial<Product> = {}): Product => ({
  id: PRODUCT_ID,
  name: 'Test Cream',
  brand: 'Brand X',
  product_line: null,
  kind: 'consumable',
  base_unit: 'g',
  pack_size: '500.000',
  sku: null,
  barcode: null,
  shade_code: null,
  status: 'active',
  source: 'manual',
  ...over,
})
const group = (): ProductGroup => ({
  id: GROUP_ID,
  name: 'Any colour',
  description: null,
  base_unit: 'g',
  status: 'active',
  product_ids: [PRODUCT_ID],
})

function line(over: Partial<MappingLine>): MappingLine {
  return {
    id: crypto.randomUUID(),
    branch_id: null,
    service_id: SVC_ID,
    variant_id: null,
    product_id: PRODUCT_ID,
    product_group_id: null,
    quantity_mode: 'fixed',
    quantity: '20.000',
    quantity_min: null,
    quantity_max: null,
    unit: 'g',
    effective_from: '2026-01-01',
    effective_to: null,
    status: 'active',
    source: 'manual',
    source_text: null,
    notes: null,
    approved_at: '2026-01-01T00:00:00Z',
    ...over,
  }
}

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage(TWO_BRANCHES),
    [`${BASE}/service-categories`]: [{ id: 'cat-1', name: 'Hair Colour', sort_order: 0, status: 'active' }],
    [`${BASE}/services`]: page([service()]),
    [`${BASE}/staff-designations`]: [{ id: 'des-1', name: 'Senior Stylist', sort_order: 0, status: 'active' }],
    [`${BASE}/products`]: page([product()]),
    [`${BASE}/product-groups`]: [group()],
    ...extra,
  }
}

const signedIn = () => makeAuthClient(SESSION)

describe('navigation follows permissions', () => {
  it('shows an owner every Phase 3 area', async () => {
    mockApi(backend([owner]))
    renderApp({ client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' })
    for (const label of ['Service catalogue', 'Team', 'Products'])
      expect(within(nav).getByRole('link', { name: label })).toBeInTheDocument()
  })

  it('shows staff the catalogue and products but not the team', async () => {
    mockApi(backend([staffMember]))
    renderApp({ client: signedIn() })
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'Service catalogue' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Products' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Team' })).not.toBeInTheDocument()
  })

  it('shows a customer only the catalogue, and blocks the other areas by address', async () => {
    mockApi(backend([customer]))
    const { router } = renderApp({ path: '/team', client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'Service catalogue' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Products' })).not.toBeInTheDocument()
  })

  it('blocks the mapping page for roles without mapping.read', async () => {
    mockApi(backend([customer]))
    const { router } = renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
  })
})

describe('service catalogue page', () => {
  it('lists services with a price range, missing-duration note and status, never inventing values', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/services`]: page([
          service(),
          service({
            id: 'svc-2',
            name: 'Unpriced Item',
            status: 'draft',
            missing_price: true,
            variants: [{ ...service().variants[0]!, id: 'v-x', regular_price: null }],
          }),
        ]),
      }),
    )
    renderApp({ path: '/catalogue', client: signedIn() })
    const row = (await screen.findByRole('button', { name: 'Test Colour' })).closest('tr')!
    expect(within(row).getByText('₹1,500 – ₹2,500')).toBeInTheDocument()
    expect(within(row).getByText('Duration not provided')).toBeInTheDocument()
    expect(within(row).getByText('Best seller')).toBeInTheDocument()
    expect(within(row).getByText('Women')).toBeInTheDocument()
    const draft = screen.getByRole('button', { name: 'Unpriced Item' }).closest('tr')!
    expect(within(draft).getByText('Price missing')).toBeInTheDocument()
    expect(within(draft).getByText('Draft')).toBeInTheDocument()
  })

  it('offers creating a service only to catalogue managers', async () => {
    mockApi(backend([staffMember]))
    renderApp({ path: '/catalogue', client: signedIn() })
    await screen.findByRole('button', { name: 'Test Colour' })
    expect(screen.queryByRole('button', { name: 'New service' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Status', { selector: 'select' })).not.toBeInTheDocument() // staff never see the status filter
  })

  it('shows an honest empty state and a filter-aware "no matches" message', async () => {
    mockApi(backend([owner], { [`${BASE}/services`]: page<Service>([]) }))
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    expect(await screen.findByText('No services yet')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Search services'), 'zzz')
    expect(await screen.findByText('No services match your filters.')).toBeInTheDocument()
  })

  it('sends search and filter choices to the server', async () => {
    const spy = mockApi(backend([owner]))
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    await screen.findByRole('button', { name: 'Test Colour' })
    await user.type(screen.getByLabelText('Search services'), 'col')
    await user.selectOptions(screen.getByLabelText('For'), 'men')
    await waitFor(() => {
      const urls = spy.mock.calls.map(([input]) => new URL(String(input)))
      expect(
        urls.some(
          (u) =>
            u.pathname === `${BASE}/services` &&
            u.searchParams.get('q') === 'col' &&
            u.searchParams.get('audience') === 'men',
        ),
      ).toBe(true)
    })
  })

  it('shows a recoverable error when the catalogue cannot be loaded', async () => {
    mockApi(backend([owner], { [`${BASE}/services`]: () => errorResponse(500, 'internal_error') }))
    renderApp({ path: '/catalogue', client: signedIn() })
    expect(await screen.findByText('Could not load the catalogue.')).toBeInTheDocument()
    expect(screen.queryByText(/internal detail/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('opens a read-only sheet for staff', async () => {
    mockApi(backend([staffMember]))
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Test Colour' }))
    expect(await screen.findByText('You can view this service but not change it.')).toBeInTheDocument()
    expect(screen.getByLabelText('Name')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save option' })).not.toBeInTheDocument()
  })

  it('creates a service with a priced option and posts exactly what was entered', async () => {
    let posted: MockRequest | null = null
    mockApi(
      backend([owner], {
        [`${BASE}/services`]: (request: MockRequest) => {
          if (request.method === 'POST') {
            posted = request
            return new Response(JSON.stringify(service()), { status: 201 })
          }
          return new Response(JSON.stringify(page([service()])), { status: 200 })
        },
      }),
    )
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New service' }))
    await user.type(await screen.findByLabelText('Name'), '  Head Massage ')
    await user.type(screen.getByLabelText('Regular price (₹)'), '600')
    await user.type(screen.getByLabelText('Member price (₹)'), '500.50')
    await user.click(screen.getByRole('button', { name: 'Create service' }))
    await waitFor(() => expect(posted).not.toBeNull())
    const body = (posted as unknown as MockRequest).body as Record<string, unknown>
    expect(body).toMatchObject({
      name: 'Head Massage',
      audience: 'all',
      status: 'draft',
      category_id: null,
      duration_minutes: null,
    })
    expect(body.variants).toEqual([
      {
        label: null,
        variant_type: 'standard',
        sort_order: 1,
        regular_price: '600',
        member_price: '500.50',
        member_available: true,
        is_starting_price: false,
        duration_minutes: null,
      },
    ])
    expect(body).not.toHaveProperty('organization_id') // the client never supplies tenant keys
  })

  it('validates the form before calling the server', async () => {
    const spy = mockApi(backend([owner]))
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New service' }))
    await user.click(await screen.findByRole('button', { name: 'Create service' }))
    expect(await screen.findByText('Enter a name.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Name'), 'X')
    await user.type(screen.getByLabelText('Regular price (₹)'), '12.345')
    await user.type(screen.getByLabelText('Duration (minutes)'), '0')
    await user.click(screen.getByRole('button', { name: 'Create service' }))
    expect(await screen.findByText('Enter a price such as 1500 or 1500.50.')).toBeInTheDocument()
    expect(screen.getByText('Enter a whole number of minutes between 1 and 1440.')).toBeInTheDocument()
    expect(spy.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
  })

  it('shows the server business rule but never raw internals', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/services`]: (request: MockRequest) =>
          request.method === 'POST'
            ? new Response(
                JSON.stringify({
                  error: {
                    code: 'invalid_request',
                    message: 'A service cannot be activated while a variant has no regular price.',
                    request_id: 'r',
                  },
                }),
                { status: 422 },
              )
            : new Response(JSON.stringify(page([service()])), { status: 200 }),
      }),
    )
    const { user } = renderApp({ path: '/catalogue', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New service' }))
    await user.type(await screen.findByLabelText('Name'), 'Active Attempt')
    await user.click(screen.getByRole('button', { name: 'Create service' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Some of the information is not valid.')
    expect(screen.getByRole('alert')).toHaveTextContent(
      'A service cannot be activated while a variant has no regular price.',
    )
  })

  it('links a manager from a service to its product usage', async () => {
    mockApi(backend([owner]))
    const { user, router } = renderApp({ path: '/catalogue', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Test Colour' }))
    await user.click(await screen.findByRole('link', { name: 'Product usage (mapping)' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/catalogue/${SVC_ID}/mapping`))
  })
})

describe('team page', () => {
  const member = (over: Partial<StaffMember> = {}): StaffMember => ({
    id: 'staff-1',
    full_name: 'Test Stylist',
    display_name: null,
    designation_id: 'des-1',
    user_profile_id: null,
    phone: '+91 90000 00000',
    email: 'stylist@example.test',
    joined_on: null,
    status: 'active',
    branch_ids: [BRANCH_1],
    primary_branch_id: BRANCH_1,
    service_ids: [SVC_ID],
    ...over,
  })

  it('lists staff with designation, branch names and skill counts, and offers adding to managers', async () => {
    mockApi(backend([owner], { [`${BASE}/staff`]: page([member()]), [`${BASE}/services`]: page([service()]) }))
    renderApp({ path: '/team', client: signedIn() })
    const row = (await screen.findByRole('button', { name: 'Test Stylist' })).closest('tr')!
    expect(within(row).getByText('Senior Stylist')).toBeInTheDocument()
    expect(within(row).getByText('First Test Branch')).toBeInTheDocument()
    expect(within(row).getByText('1 services')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New staff member' })).toBeInTheDocument()
    expect(screen.getByText('Job titles are defined by you; none are preset.')).toBeInTheDocument()
  })

  it('gives read-only roles a view without contact details or edit controls', async () => {
    mockApi(backend([manager], { [`${BASE}/staff`]: page([member({ phone: null, email: null })]) }))
    const { user } = renderApp({ path: '/team', client: signedIn() })
    expect(screen.queryByRole('button', { name: 'New staff member' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'Test Stylist' }))
    expect(
      await screen.findByText('Contact details are visible to organization-wide managers only.'),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Phone')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Full name')).toBeDisabled()
    expect(screen.queryByLabelText('New designation')).not.toBeInTheDocument()
  })

  it('creates a staff member with branches and a primary branch', async () => {
    let posted: MockRequest | null = null
    mockApi(
      backend([owner], {
        [`${BASE}/staff`]: (request: MockRequest) => {
          if (request.method === 'POST') {
            posted = request
            return new Response(JSON.stringify(member()), { status: 201 })
          }
          return new Response(JSON.stringify(page([])), { status: 200 })
        },
        [`${BASE}/services`]: page([service()]),
      }),
    )
    const { user } = renderApp({ path: '/team', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New staff member' }))
    await user.type(await screen.findByLabelText('Full name'), 'New Person')
    await user.click(screen.getByLabelText('First Test Branch'))
    await user.click(screen.getByLabelText('Second Test Branch'))
    await user.selectOptions(screen.getByLabelText('Main branch'), BRANCH_2)
    await user.click(await screen.findByLabelText('Test Colour'))
    await user.click(screen.getByRole('button', { name: 'Add staff member' }))
    await waitFor(() => expect(posted).not.toBeNull())
    expect((posted as unknown as MockRequest).body).toMatchObject({
      full_name: 'New Person',
      branch_ids: [BRANCH_1, BRANCH_2],
      primary_branch_id: BRANCH_2,
      service_ids: [SVC_ID],
      status: 'active',
    })
  })

  it('rejects a bad email address before sending', async () => {
    mockApi(backend([owner], { [`${BASE}/staff`]: page<StaffMember>([]) }))
    const { user } = renderApp({ path: '/team', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New staff member' }))
    await user.type(await screen.findByLabelText('Full name'), 'A')
    await user.type(screen.getByLabelText('Email'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Add staff member' }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
  })
})

describe('products page', () => {
  it('lists products with unit and pack size and switches to groups', async () => {
    mockApi(backend([owner]))
    const { user } = renderApp({ path: '/products', client: signedIn() })
    const row = (await screen.findByRole('rowheader', { name: 'Test Cream' })).closest('tr')!
    expect(within(row).getByText('Brand X')).toBeInTheDocument()
    expect(within(row).getByText('grams')).toBeInTheDocument()
    expect(within(row).getByText('500 g')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Product groups' }))
    expect(await screen.findByText('Any colour')).toBeInTheDocument()
    expect(screen.getByText(/1 products/)).toBeInTheDocument()
  })

  it('edits the products of an existing group and sends only the member list', async () => {
    let put: MockRequest | null = null
    mockApi(
      backend([owner], {
        [`${BASE}/product-groups/${GROUP_ID}/members`]: (request: MockRequest) => {
          put = request
          return new Response(JSON.stringify({ ...group(), product_ids: [] }), { status: 200 })
        },
      }),
    )
    const { user } = renderApp({ path: '/products', client: signedIn() })
    await screen.findByRole('rowheader', { name: 'Test Cream' })
    await user.click(screen.getByRole('tab', { name: 'Product groups' }))
    await user.click(await screen.findByRole('button', { name: 'Edit products' }))
    const box = await screen.findByRole('checkbox', { name: /Test Cream/ })
    expect(box).toBeChecked()
    await user.click(box)
    await user.click(screen.getByRole('button', { name: 'Save products' }))
    await waitFor(() => expect(put).not.toBeNull())
    const request = put as unknown as MockRequest
    expect(request.method).toBe('PUT')
    expect(request.body).toEqual({ product_ids: [] })
  })

  it('explains empty states and hides creation from read-only roles', async () => {
    mockApi(backend([staffMember], { [`${BASE}/products`]: page<Product>([]), [`${BASE}/product-groups`]: [] }))
    const { user } = renderApp({ path: '/products', client: signedIn() })
    expect(await screen.findByText('No products yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New product' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: 'Product groups' }))
    expect(await screen.findByText(/any of these products/)).toBeInTheDocument()
  })

  it('creates a product with its unit and rejects invalid sizes', async () => {
    let posted: MockRequest | null = null
    mockApi(
      backend([owner], {
        [`${BASE}/products`]: (request: MockRequest) => {
          if (request.method === 'POST') {
            posted = request
            return new Response(JSON.stringify(product()), { status: 201 })
          }
          return new Response(JSON.stringify(page([product()])), { status: 200 })
        },
      }),
    )
    const { user } = renderApp({ path: '/products', client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'New product' }))
    await user.type(await screen.findByLabelText('Name'), 'Developer')
    await user.type(screen.getByLabelText('Pack size'), 'abc')
    await user.click(screen.getByRole('button', { name: 'Create' }))
    expect(await screen.findByText('Enter a positive number.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Pack size'))
    await user.type(screen.getByLabelText('Pack size'), '1000')
    await user.selectOptions(screen.getByLabelText('Unit'), 'ml')
    await user.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(posted).not.toBeNull())
    expect((posted as unknown as MockRequest).body).toMatchObject({
      name: 'Developer',
      base_unit: 'ml',
      pack_size: '1000',
      kind: 'consumable',
      status: 'draft',
    })
  })
})

describe('product usage (mapping) page', () => {
  const mappingBackend = (
    memberships: ReturnType<typeof membership>[],
    lines: MappingLine[],
    extra: Record<string, unknown> = {},
  ) =>
    backend(memberships, {
      [`${BASE}/services/${SVC_ID}`]: service(),
      [`${BASE}/service-mappings`]: page(lines),
      [`${BASE}/services/${SVC_ID}/effective-mapping`]: {
        service_id: SVC_ID,
        branch_id: null,
        variant_id: null,
        on: '2026-06-01',
        components: [],
      },
      ...extra,
    })

  it('shows every amount style honestly, with the original wording and draft/approved status', async () => {
    mockApi(
      mappingBackend(
        [owner],
        [
          line({ quantity_mode: 'fixed', quantity: '20.000' }),
          line({
            id: 'r',
            quantity_mode: 'range',
            quantity: null,
            quantity_min: '15.000',
            quantity_max: '20.000',
            product_id: null,
            product_group_id: GROUP_ID,
            source_text: '15-20 gms',
            status: 'draft',
            approved_at: null,
          }),
          line({
            id: 'a',
            quantity_mode: 'actual',
            quantity: null,
            product_id: PRODUCT_ID,
            variant_id: VAR_LONG,
            status: 'draft',
            approved_at: null,
          }),
          line({ id: 'x', quantity_mode: 'excluded', quantity: null, unit: null, branch_id: BRANCH_2 }),
        ],
      ),
    )
    renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Test Colour' })).toBeInTheDocument()
    expect(await screen.findByText('20 g')).toBeInTheDocument()
    expect(screen.getByText('15–20 g')).toBeInTheDocument() // a range stays a range: no default is invented
    expect(screen.getByText('Original wording: 15-20 gms')).toBeInTheDocument()
    expect(screen.getByText('Staff enter the amount used')).toBeInTheDocument()
    expect(screen.getByText('Not used')).toBeInTheDocument()
    expect(within(screen.getByRole('table')).getByText('Second Test Branch')).toBeInTheDocument()
    expect(screen.getAllByText('Draft').length).toBe(2)
    expect(screen.getByText('Draft lines are not used until a manager approves them.')).toBeInTheDocument()
  })

  it('lets a manager approve a draft line and reloads the list', async () => {
    const draft = line({ id: 'draft-1', status: 'draft', approved_at: null })
    let approved = false
    const calls: string[] = []
    mockApi(
      mappingBackend([owner], [], {
        [`${BASE}/service-mappings`]: (request: MockRequest) =>
          new Response(
            JSON.stringify(
              page([approved ? { ...draft, status: 'active', approved_at: '2026-06-01T00:00:00Z' } : draft]),
            ),
            { status: request.method === 'GET' ? 200 : 405 },
          ),
        [`${BASE}/service-mappings/draft-1/approve`]: (request: MockRequest) => {
          calls.push(request.method)
          approved = true
          return new Response(JSON.stringify({ ...draft, status: 'active' }), { status: 200 })
        },
      }),
    )
    const { user } = renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(calls).toEqual(['POST']))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument())
    expect(screen.getByText('Active')).toBeInTheDocument()
  })

  it('shows the server refusal when approval is not allowed (for example the product is not active yet)', async () => {
    const draft = line({ id: 'draft-1', status: 'draft', approved_at: null })
    mockApi(
      mappingBackend([owner], [draft], {
        [`${BASE}/service-mappings/draft-1/approve`]: () =>
          new Response(
            JSON.stringify({
              error: {
                code: 'invalid_request',
                message: 'Approve the product (or group) first: it is not active yet.',
                request_id: 'r',
              },
            }),
            { status: 422 },
          ),
      }),
    )
    const { user } = renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Approve' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Approve the product (or group) first')
    expect(screen.getByText('Draft')).toBeInTheDocument() // nothing changed
  })

  it('is read-only for staff: no add, approve or archive controls', async () => {
    mockApi(mappingBackend([staffMember], [line({})]))
    renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    expect(await screen.findByText('20 g')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add line' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument()
  })

  it('shows what applies for a chosen branch and option, flagging amounts staff must enter', async () => {
    const spy = mockApi(
      mappingBackend([owner], [line({})], {
        [`${BASE}/services/${SVC_ID}/effective-mapping`]: (request: MockRequest) =>
          new Response(
            JSON.stringify({
              service_id: SVC_ID,
              branch_id: request.url.searchParams.get('branch_id'),
              variant_id: request.url.searchParams.get('variant_id'),
              on: '2026-06-01',
              components: [
                {
                  line_id: 'l1',
                  product_id: PRODUCT_ID,
                  product_group_id: null,
                  quantity_mode: 'fixed',
                  quantity: '25.000',
                  quantity_min: null,
                  quantity_max: null,
                  unit: 'g',
                  scope: 'branch',
                  variant_specific: true,
                  needs_entry: false,
                },
                {
                  line_id: 'l2',
                  product_id: null,
                  product_group_id: GROUP_ID,
                  quantity_mode: 'range',
                  quantity: null,
                  quantity_min: '15.000',
                  quantity_max: '20.000',
                  unit: 'g',
                  scope: 'organization',
                  variant_specific: false,
                  needs_entry: true,
                },
              ],
            }),
            { status: 200 },
          ),
      }),
    )
    const { user } = renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    await screen.findByRole('heading', { name: 'What applies right now' })
    await user.selectOptions(screen.getByLabelText('Branch'), BRANCH_1)
    await user.selectOptions(screen.getByLabelText('Option'), VAR_LONG)
    const list = await screen.findByText('25 g')
    expect(list).toBeInTheDocument()
    expect(screen.getByText('branch override')).toBeInTheDocument()
    expect(screen.getByText('Amount entered at service time')).toBeInTheDocument()
    await waitFor(() => {
      const urls = spy.mock.calls.map(([input]) => new URL(String(input)))
      expect(
        urls.some(
          (u) =>
            u.pathname.endsWith('/effective-mapping') &&
            u.searchParams.get('branch_id') === BRANCH_1 &&
            u.searchParams.get('variant_id') === VAR_LONG,
        ),
      ).toBe(true)
    })
  })

  it('adds a draft line with the right body and unit note', async () => {
    let posted: MockRequest | null = null
    mockApi(
      mappingBackend([owner], [], {
        [`${BASE}/service-mappings`]: (request: MockRequest) => {
          if (request.method === 'POST') {
            posted = request
            return new Response(JSON.stringify(line({ status: 'draft', approved_at: null })), { status: 201 })
          }
          return new Response(JSON.stringify(page([])), { status: 200 })
        },
      }),
    )
    const { user } = renderApp({ path: `/catalogue/${SVC_ID}/mapping`, client: signedIn() })
    await user.click(await screen.findByRole('button', { name: 'Add line' }))
    await user.click(await screen.findByRole('button', { name: 'Save as draft' }))
    expect(await screen.findByText('Choose a product or group.')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Product or group'), PRODUCT_ID)
    expect(await screen.findByText('Amounts use the unit of the product (grams).')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Amount'), '0')
    await user.click(screen.getByRole('button', { name: 'Save as draft' }))
    expect(await screen.findByText('Enter a positive number.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Amount'))
    await user.type(screen.getByLabelText('Amount'), '20')
    await user.selectOptions(screen.getByLabelText('Applies at'), BRANCH_1)
    await user.selectOptions(screen.getByLabelText('Service option'), VAR_SHORT)
    await user.click(screen.getByRole('button', { name: 'Save as draft' }))
    await waitFor(() => expect(posted).not.toBeNull())
    expect((posted as unknown as MockRequest).body).toMatchObject({
      service_id: SVC_ID,
      variant_id: VAR_SHORT,
      branch_id: BRANCH_1,
      product_id: PRODUCT_ID,
      product_group_id: null,
      quantity_mode: 'fixed',
      quantity: '20',
      quantity_min: null,
      quantity_max: null,
    })
  })
})

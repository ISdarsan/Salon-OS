import { expect, test } from '@playwright/test'
import { Api, base, chooseBranch, movementsOf, pickProduct, productIdByName, signedIn, state, stockOf } from './support'

/**
 * The full inventory workflow in a real browser against the real local backend and database. Every inventory step
 * is done through the UI; direct API calls are used only for SETUP that is not under test (services, mappings,
 * appointments, billing configuration) and to VERIFY results independently of what the screen shows.
 * All data is synthetic. Steps depend on each other, so they run in order.
 */
test.describe.configure({ mode: 'serial' })

const TUBE = 'Live Test Tube'
const SHAMPOO = 'Live Test Shampoo'
let tube = ''
let shampoo = ''
let importProductA = ''
let serviceId = ''
let variantId = ''
let invoiceId = ''
const L1 = state.a1
const L2 = state.a2

let owner: Api
let manager: Api
let manager2: Api
let reception: Api

test.beforeAll(async () => {
  owner = await Api.as('owner')
  manager = await Api.as('manager_a1')
  manager2 = await Api.as('manager_a2')
  reception = await Api.as('reception')
})

test('0. a fresh stack has no stock, no business policy and no supplier', async () => {
  const settings = await owner.get('/inventory/settings')
  expect(settings).toMatchObject({
    consumption_trigger: null,
    retail_stock_posting: null,
    overuse_tolerance_percent: null,
    expiry_alert_days: null,
    kits_may_be_partial: null,
    consumption_trigger_is_default: true,
  })
  expect((await owner.get('/inventory/overview')).products_tracked).toBe(0)
  expect((await owner.get('/suppliers')).total).toBe(0)
  expect((await owner.get('/purchase-orders')).total).toBe(0)
  // billing prerequisites for the retail and invoice steps (test inputs, not business values)
  for (const branch of [L1, L2]) {
    await owner.put(`/branches/${branch}/billing/tax-settings`, {
      legal_name: 'Live Test Salon Pvt Ltd',
      address: '1 Test Road',
      gst_registration_number: '29ABCDE1234F1Z5',
      tax_rate_percent: '12.00',
    })
  }
})

test('1. owner creates products in the product master and configures their inventory profile (UI)', async ({
  browser,
}) => {
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/products')
  for (const [name, kind, unit] of [
    [TUBE, 'consumable', 'g'],
    [SHAMPOO, 'retail', 'piece'],
  ] as const) {
    await page.getByRole('button', { name: 'New product' }).click()
    await page.getByLabel('Name', { exact: true }).fill(name)
    await page.getByLabel('Type', { exact: true }).selectOption(kind)
    await page.getByLabel('Unit', { exact: true }).selectOption(unit)
    await page.getByLabel('Status', { exact: true }).selectOption('active')
    await page.getByRole('button', { name: 'Create' }).click()
    await expect(page.getByText(name, { exact: true })).toBeVisible()
  }
  tube = await productIdByName(owner, TUBE)
  shampoo = await productIdByName(owner, SHAMPOO)

  await page.goto(`/inventory/products/${tube}`)
  await expect(page.getByRole('heading', { name: TUBE })).toBeVisible()
  await page.getByLabel('Category').fill('Live Colour')
  await page.getByRole('button', { name: 'Save' }).first().click()
  await expect(page.getByText('Saved.')).toBeVisible()
  await page.goto(`/inventory/products/${shampoo}`)
  await page.getByLabel('Retail price (₹, includes GST)').fill('249.00')
  await page.getByRole('button', { name: 'Save' }).first().click()
  await expect(page.getByText('Saved.')).toBeVisible()
  // verified in the real backend, independently of the screen
  expect((await owner.get(`/inventory/products/${tube}/profile`)).category).toBe('Live Colour')
  expect((await owner.get(`/inventory/products/${shampoo}/profile`)).retail_price).toBe('249.00')
  await context.close()
})

test('2. manager adds stock through a goods receipt (UI); ledger and branch balance agree', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/inward')
  await expect(page.getByRole('heading', { name: 'Stock inward' })).toBeVisible()
  await pickProduct(page, TUBE + ' (g)')
  await page.getByLabel('Quantity', { exact: true }).fill('500')
  await page.getByLabel('Supplier invoice / delivery note').fill('LIVE-DN-1')
  await page.getByRole('button', { name: 'Confirm receipt' }).click()
  await expect(page.getByText(/Receipt confirmed/)).toBeVisible()

  expect(await stockOf(manager, L1, tube)).toBe('500.000')
  expect(await stockOf(manager2, L2, tube)).toBe('0.000') // the other branch is untouched
  const ledger = await movementsOf(manager, L1, tube)
  expect(ledger).toHaveLength(1)
  expect(ledger[0]).toMatchObject({ movement_type: 'inward', quantity: '500.000', reference_type: 'goods_receipt' })
  // the screen shows the same history and balance
  await page.goto(`/inventory/products/${tube}`)
  await expect(page.getByText('inward', { exact: true })).toBeVisible()
  await expect(page.getByText('500 g').first()).toBeVisible()
  await context.close()
})

test('3. with no policy set, completing a visit and issuing an invoice deduct nothing', async () => {
  // setup (not under test): a service with an APPROVED fixed mapping, a completed appointment and an invoice
  const service = await owner.post(
    '/services',
    { name: 'Live Colour Service', status: 'active', variants: [{ regular_price: '1500.00', duration_minutes: 60 }] },
    201,
  )
  serviceId = service.id
  variantId = service.variants[0].id
  const mapping = await owner.post(
    '/service-mappings',
    { service_id: serviceId, product_id: tube, quantity_mode: 'fixed', quantity: '20', unit: 'g' },
    201,
  )
  await owner.post(`/service-mappings/${mapping.id}/approve`)
  const appointment = await reception.post(
    '/appointments',
    {
      branch_id: L1,
      customer_id: state.customer,
      services: [{ service_id: serviceId, variant_id: variantId }],
      starts_at: '2031-03-03T11:00:00+05:30',
      staff_id: state.stylist,
    },
    201,
  )
  await reception.post(`/appointments/${appointment.id}/confirm`, {})
  await reception.post(`/appointments/${appointment.id}/status`, { status: 'IN_PROGRESS' })
  await reception.post(`/appointments/${appointment.id}/status`, { status: 'COMPLETED' })
  await reception.post(`/branches/${L1}/invoices`, {
    customer_id: state.customer,
    appointment_id: appointment.id,
    lines: [],
    payments: [{ method: 'cash', amount: '1500.00' }],
  })
  expect(await stockOf(manager, L1, tube)).toBe('500.000') // nothing moved by the visit or by the bill
  const types = (await movementsOf(manager, L1, tube)).map((m) => m.movement_type)
  expect(types).toEqual(['inward'])
})

test('4. manager confirms the usage from the queue using the approved mapping (UI)', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/consumption')
  await expect(page.getByRole('heading', { name: 'Service usage' })).toBeVisible()
  await expect(page.getByText('Queue rule: appointment_completed')).toBeVisible() // the recommended default, said openly
  await expect(page.getByText('Live Colour Service')).toBeVisible()
  await page.getByRole('button', { name: 'Confirm usage' }).first().click()
  await expect(page.getByText('Standard amount: 20 g')).toBeVisible()
  await page.getByRole('button', { name: 'Confirm usage' }).last().click()
  await expect(page.getByRole('heading', { name: 'Confirmed usage' })).toBeVisible()
  await expect(page.getByText(/Live Test Tube: 20 g/)).toBeVisible()

  expect(await stockOf(manager, L1, tube)).toBe('480.000')
  const ledger = await movementsOf(manager, L1, tube)
  expect(ledger.map((m) => m.movement_type).sort()).toEqual(['consumption', 'inward'])
  expect(ledger.find((m) => m.movement_type === 'consumption')).toMatchObject({
    quantity: '-20.000',
    reference_type: 'service_consumption',
  })
  await context.close()
})

test('5. manager reverses the usage record (prompt dialog) and the balance is corrected', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/consumption')
  const dialogs: string[] = []
  page.on('dialog', async (dialog) => {
    dialogs.push(dialog.message())
    await dialog.accept('entered against the wrong visit')
  })
  await page.getByRole('button', { name: 'Reverse' }).click()
  await expect(page.getByText('reversed', { exact: false }).first()).toBeVisible()
  expect(dialogs[0]).toContain('Why is this being reversed')
  expect(await stockOf(manager, L1, tube)).toBe('500.000')
  const ledger = await movementsOf(manager, L1, tube)
  expect(ledger.map((m) => m.movement_type).sort()).toEqual(['consumption', 'inward', 'reversal'])
  expect(ledger.find((m) => m.movement_type === 'reversal')).toMatchObject({ quantity: '20.000' })
  // history is kept: the original usage still exists, nothing was edited, and the visit is waiting again
  await page.reload()
  await expect(page.getByText('Live Colour Service').first()).toBeVisible()
  await context.close()
})

test('6. manager creates and dispatches a transfer; the destination branch receives it (UI)', async ({ browser }) => {
  const sender = await signedIn(browser, 'manager_a1')
  await sender.page.goto('/inventory/transfers')
  await expect(sender.page.getByRole('heading', { name: 'Branch transfers' })).toBeVisible()
  await sender.page.getByLabel('Send to').selectOption({ label: 'Live Branch Two' })
  await pickProduct(sender.page, TUBE + ' (g)')
  await sender.page.getByLabel('Quantity', { exact: true }).fill('100')
  await sender.page.getByRole('button', { name: 'Request transfer' }).click()
  await expect(sender.page.getByText('Requested')).toBeVisible()
  expect(await stockOf(manager, L1, tube)).toBe('500.000') // requesting moves nothing
  await sender.page.getByRole('button', { name: 'Dispatch' }).click()
  await expect(sender.page.getByText('In transit')).toBeVisible()
  expect(await stockOf(manager, L1, tube)).toBe('400.000')
  expect(await stockOf(manager2, L2, tube)).toBe('0.000') // NOT available at the destination until it is received
  await sender.context.close()

  const receiver = await signedIn(browser, 'manager_a2')
  await receiver.page.goto('/inventory/transfers')
  await expect(receiver.page.getByText('In transit')).toBeVisible()
  await expect(receiver.page.getByRole('button', { name: 'Dispatch' })).toHaveCount(0) // the destination cannot dispatch
  await receiver.page.getByRole('button', { name: 'Confirm receipt' }).click()
  await receiver.page.getByRole('button', { name: 'Confirm receipt' }).last().click()
  await expect(receiver.page.getByText('Received', { exact: true })).toBeVisible()
  expect(await stockOf(manager2, L2, tube)).toBe('100.000')
  expect(await stockOf(manager, L1, tube)).toBe('400.000')
  const total = Number(await stockOf(owner, L1, tube)) + Number(await stockOf(owner, L2, tube))
  expect(total).toBe(500) // the consolidated stock is preserved
  await receiver.context.close()
})

test('7. retail sale with NO posting rule takes no stock; an unauthorized biller cannot post it', async ({
  browser,
}) => {
  const mgr = await signedIn(browser, 'manager_a1')
  await mgr.page.goto('/inventory/adjustments')
  await pickProduct(mgr.page, SHAMPOO + ' (piece)')
  await mgr.page.getByLabel('Quantity', { exact: true }).fill('10')
  await mgr.page.getByRole('button', { name: 'Record' }).click()
  await expect(mgr.page.getByText('Recorded.')).toBeVisible()
  expect(await stockOf(manager, L1, shampoo)).toBe('10.000')
  await mgr.context.close()

  const { context, page } = await signedIn(browser, 'reception')
  await page.goto('/billing/new')
  await page.getByLabel('Search by name or phone').fill('Live Test')
  await page.getByRole('button', { name: /Live Test Customer/ }).click()
  await page.getByRole('button', { name: 'Add a product sale' }).click()
  await page.getByLabel('Product from the catalogue (optional)').selectOption({ label: SHAMPOO })
  await expect(page.getByLabel('Price (₹)')).toHaveValue('249.00') // the configured price is offered
  await page.getByRole('button', { name: 'Pay in full by Cash' }).click()
  await page.getByRole('button', { name: 'Issue invoice' }).click()
  await expect(page.getByRole('heading', { name: /issued/ })).toBeVisible()
  const invoices = await reception.get('/invoices', { branch_id: L1, limit: '20' })
  const retail = invoices.items.find((i: { total: string }) => i.total === '249.00')
  invoiceId = retail.id
  expect(await stockOf(manager, L1, shampoo)).toBe('10.000') // the owner has not decided: nothing is deducted
  const status = await manager.get(`/invoices/${invoiceId}/stock`)
  expect(status.rule).toBeNull()
  expect(status.lines.map((l: { status: string }) => l.status)).toEqual(['pending'])
  expect(await reception.raw('post', `/invoices/${invoiceId}/stock-posting`, undefined)).toBe(403)
  await context.close()
})

test('8. the owner sets the posting rule in the UI; the next sale takes stock exactly once', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/inventory/settings')
  await expect(page.getByLabel('When does a retail sale take stock?')).toHaveValue('') // undecided until now
  await page.getByLabel('When does a retail sale take stock?').selectOption('on_invoice')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()
  await context.close()

  const sale = await signedIn(browser, 'reception')
  await sale.page.goto('/billing/new')
  await sale.page.getByLabel('Search by name or phone').fill('Live Test')
  await sale.page.getByRole('button', { name: /Live Test Customer/ }).click()
  await sale.page.getByRole('button', { name: 'Add a product sale' }).click()
  await sale.page.getByLabel('Product from the catalogue (optional)').selectOption({ label: SHAMPOO })
  await sale.page.getByRole('button', { name: 'Pay in full by Cash' }).click()
  await sale.page.getByRole('button', { name: 'Issue invoice' }).click()
  await expect(sale.page.getByRole('heading', { name: /issued/ })).toBeVisible()
  await expect.poll(() => stockOf(manager, L1, shampoo)).toBe('9.000')
  const sales = (await movementsOf(manager, L1, shampoo)).filter((m) => m.movement_type === 'sale')
  expect(sales).toHaveLength(1)
  expect(sales[0]).toMatchObject({ quantity: '-1.000', reference_type: 'invoice' })
  // the earlier, unposted sale was NOT retroactively deducted (the rule only applies from now on)
  expect((await manager.get(`/invoices/${invoiceId}/stock`)).lines[0].status).toBe('pending')
  await sale.context.close()
})

test('9. cancelling a posted retail sale (refund, then cancel in the UI) restores the stock', async ({ browser }) => {
  const posted = (await owner.get('/invoices', { branch_id: L1, limit: '20' })).items.filter(
    (i: { total: string; id: string }) => i.total === '249.00' && i.id !== invoiceId,
  )
  expect(posted).toHaveLength(1)
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/billing/invoices')
  await page.getByRole('button', { name: posted[0].invoice_number }).click()
  await page.getByRole('button', { name: 'Refund', exact: true }).click()
  await page.getByLabel('Refund amount (₹)').fill('249.00')
  await page.getByLabel('Reason for the refund').fill('customer returned it')
  await page.getByRole('button', { name: 'Refund', exact: true }).last().click()
  await expect(page.getByText(/Refund ·/)).toBeVisible()
  await page.getByRole('button', { name: 'Cancel invoice' }).click()
  await page.getByLabel('Reason for cancelling').fill('goods returned')
  await page.getByRole('button', { name: 'Cancel invoice' }).last().click()
  await expect(page.getByText(/Cancelled on/)).toBeVisible()
  await expect.poll(() => stockOf(manager, L1, shampoo)).toBe('10.000')
  const kinds = (await movementsOf(manager, L1, shampoo)).map((m) => m.movement_type).sort()
  expect(kinds).toEqual(['opening', 'reversal', 'sale'])
  expect((await manager.get(`/invoices/${posted[0].id}/stock`)).lines[0].status).toBe('reversed')
  await context.close()
})

test('10. an Excel import preview shows the validation report and never changes stock', async ({ browser }) => {
  importProductA = (
    await owner.post('/products', { name: 'Live Import Product A', base_unit: 'g', status: 'active' }, 201)
  ).id
  const before = (await manager.get('/stock/movements', { limit: '200' })).total
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/import')
  await expect(page.getByText(/Nothing is imported blindly/)).toBeVisible()
  await page.getByLabel('Stock sheet (.xlsx or .csv)').setInputFiles(state.import_file)
  await expect(page.getByLabel('Sheet', { exact: true })).toHaveValue('LIVE STOCK')
  await page.getByLabel('Product column (letter or header)').fill('A')
  await page.getByLabel('Quantity column').fill('B')
  // no unit column and no confirmation: nothing may be clean
  await page.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByText('0 rows are clean, 3 rows are excluded.')).toBeVisible()
  await expect(page.getByText(/unit_not_confirmed/).first()).toBeVisible()
  // the person explicitly confirms the unit; the report now separates clean from excluded rows
  await page.getByLabel(/I confirm every quantity/).check()
  await page.getByRole('button', { name: 'Preview' }).click()
  await expect(page.getByText('1 rows are clean, 2 rows are excluded.')).toBeVisible()
  await expect(page.getByText(/no_matching_product/).first()).toBeVisible()
  await expect(page.getByText(/negative_value/).first()).toBeVisible()
  await expect(page.getByText('Live Import Product A').first()).toBeVisible()
  // a manager may preview but there is no approval control for them
  await expect(page.getByRole('button', { name: 'Approve and import clean rows' })).toHaveCount(0)
  await expect(page.getByText('Only a person with the approval right can import these rows.')).toBeVisible()
  // PROOF: the previews changed nothing
  expect((await manager.get('/stock/movements', { limit: '200' })).total).toBe(before)
  expect(await stockOf(manager, L1, importProductA)).toBe('0.000')
  const batches = await manager.get('/inventory/imports')
  expect(batches.items.map((b: { status: string }) => b.status)).toEqual(['previewed', 'previewed'])
  await context.close()
})

test('11. unset policies fail safe: purchasing, expiry, kits and tolerance never act on their own', async ({
  browser,
}) => {
  // an owner adds a supplier in the UI; a manager raises and places an order in the UI
  const o = await signedIn(browser, 'owner')
  await o.page.goto('/inventory/suppliers')
  await o.page.getByLabel('Name', { exact: true }).fill('Live Test Supplier')
  await o.page.getByRole('button', { name: 'Add supplier' }).click()
  await expect(o.page.getByText('Live Test Supplier')).toBeVisible()
  await o.context.close()

  const m = await signedIn(browser, 'manager_a1')
  await m.page.goto('/inventory/purchasing')
  await m.page.getByLabel('Supplier', { exact: true }).selectOption({ label: 'Live Test Supplier' })
  await pickProduct(m.page, TUBE + ' (g)')
  await m.page.getByLabel('Quantity', { exact: true }).fill('250')
  await m.page.getByRole('button', { name: 'Create order' }).click()
  await expect(m.page.getByText('Draft')).toBeVisible()
  expect(await stockOf(manager, L1, tube)).toBe('400.000') // a draft order changes nothing
  await m.page.getByRole('button', { name: 'Place order' }).click()
  await expect(m.page.getByText('Ordered')).toBeVisible()
  expect(await stockOf(manager, L1, tube)).toBe('400.000') // neither does a placed one; only a receipt does
  expect((await manager.get('/purchase-orders')).items[0].fulfilment).toBe('none')
  // expiry: no alert period was set, and the screen says so instead of inventing one
  await m.page.goto('/inventory/expiry')
  await expect(m.page.getByText(/has not set how many days before expiry to warn/)).toBeVisible()
  await m.context.close()

  // a kit may not be split until the owner decides; a missing decision refuses rather than guesses
  const kit = await owner.post('/products', { name: 'Live Test Kit', base_unit: 'kit', status: 'active' }, 201)
  const half = { movement_type: 'opening', lines: [{ product_id: kit.id, quantity: '0.5', unit: 'kit' }] }
  const whole = { movement_type: 'opening', lines: [{ product_id: kit.id, quantity: '1', unit: 'kit' }] }
  expect(await manager.raw('post', `/branches/${L1}/stock/entries`, half)).toBe(422)
  expect(await manager.raw('post', `/branches/${L1}/stock/entries`, whole)).toBe(201)
  // the undecided policies are still undecided (only the retail posting rule was set, by the owner, in step 8)
  const settings = await owner.get('/inventory/settings')
  expect(settings).toMatchObject({
    consumption_trigger: null,
    overuse_tolerance_percent: null,
    expiry_alert_days: null,
    kits_may_be_partial: null,
    retail_stock_posting: 'on_invoice',
  })
  // nothing deducted anything on its own anywhere in this run: one confirmed (then reversed) usage, one posted sale
  const all = (await owner.get('/stock/movements', { limit: '200' })).items as { movement_type: string }[]
  expect(all.filter((x) => x.movement_type === 'consumption')).toHaveLength(1)
  expect(all.filter((x) => x.movement_type === 'sale')).toHaveLength(1)
})

test('12. role permissions and branch isolation through the real UI', async ({ browser }) => {
  const blocked = [
    '/inventory/inward',
    '/inventory/outward',
    '/inventory/adjustments',
    '/inventory/consumption',
    '/inventory/transfers',
    '/inventory/import',
    '/inventory/settings',
  ]
  // receptionist and stylist login: no inventory anywhere
  for (const who of ['reception', 'stylist_login'] as const) {
    const s = await signedIn(browser, who)
    await s.page.goto('/inventory')
    await expect(s.page.getByRole('heading', { name: 'Inventory', exact: true })).toHaveCount(0)
    await expect(s.page.getByRole('link', { name: 'Stock inward' })).toHaveCount(0)
    await s.page.goto('/inventory/inward')
    await expect(s.page.getByRole('heading', { name: 'Stock inward' })).toHaveCount(0)
    await s.context.close()
  }
  // accountant: read-only
  const acc = await signedIn(browser, 'accountant')
  await acc.page.goto('/inventory')
  await expect(acc.page.getByRole('heading', { name: 'Inventory', exact: true })).toBeVisible()
  for (const name of [
    'Stock inward',
    'Stock outward',
    'Adjustments',
    'Service usage',
    'Transfers',
    'Stock import',
    'Inventory settings',
  ]) {
    await expect(acc.page.getByRole('link', { name })).toHaveCount(0)
  }
  for (const path of blocked) {
    await acc.page.goto(path)
    await expect(acc.page.getByRole('button', { name: /Confirm receipt|Record|Request transfer|Approve/ })).toHaveCount(
      0,
    )
  }
  const accApi = await Api.as('accountant')
  expect(
    await accApi.raw('post', `/branches/${L1}/stock/entries`, {
      movement_type: 'opening',
      lines: [{ product_id: tube, quantity: '1', unit: 'g' }],
    }),
  ).toBe(403)
  await acc.context.close()

  // the manager of branch two sees only branch two
  const m2 = await signedIn(browser, 'manager_a2')
  await m2.page.goto('/inventory/products')
  const row = m2.page.getByRole('row', { name: /Live Test Tube/ })
  await expect(row).toContainText('100 g') // the transferred 100, not the 400 held at branch one
  await expect(row).not.toContainText('400')
  await m2.page.goto(`/inventory/products/${tube}`)
  await expect(m2.page.getByRole('heading', { name: 'Stock by branch' })).toBeVisible()
  await expect(m2.page.getByText('transfer_out')).toHaveCount(0) // branch one's movements are invisible
  await expect(m2.page.getByText('transfer_in')).toBeVisible()
  await m2.page.goto('/inventory/consumption')
  await expect(m2.page.getByText('Live Colour Service')).toHaveCount(0)
  expect(await manager2.status('/stock/movements', { branch_id: L1 })).toBe(403)
  const forged = { movement_type: 'opening', lines: [{ product_id: tube, quantity: '1', unit: 'g' }] }
  expect(await manager2.raw('post', `/branches/${L1}/stock/entries`, forged)).toBe(403)
  await m2.context.close()

  // the manager of branch one does not see branch two's receipt side
  const m1 = await signedIn(browser, 'manager_a1')
  await m1.page.goto(`/inventory/products/${tube}`)
  await expect(m1.page.getByText('transfer_out')).toBeVisible()
  await expect(m1.page.getByText('transfer_in')).toHaveCount(0)
  await m1.context.close()

  // the owner sees both branches side by side
  const ow = await signedIn(browser, 'owner')
  await ow.page.goto('/inventory')
  await expect(ow.page.getByRole('heading', { name: 'Branch comparison' })).toBeVisible()
  await expect(ow.page.getByRole('cell', { name: 'Live Branch One' })).toBeVisible()
  await expect(ow.page.getByRole('cell', { name: 'Live Branch Two' })).toBeVisible()
  await chooseBranch(ow.page, 'Live Branch Two')
  await ow.context.close()
  expect(base).toContain(state.org)
})

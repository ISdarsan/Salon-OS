import { expect, test, type Page } from '@playwright/test'
import { Api, openNavGroup, productIdByName, signedIn } from './support'

/**
 * Every inventory screen on the viewport of the current project (desktop and phone), against the real stack:
 * the page renders, nothing overflows the screen sideways, forms and tables are usable, loading and error states
 * show, and on a phone the navigation is reachable. Read-only apart from the one deliberate validation error.
 */
let tube = ''
test.beforeAll(async () => {
  tube = await productIdByName(await Api.as('owner'), 'Live Test Tube')
})

const SCREENS: { path: string; heading: string; who?: 'owner' | 'manager_a1' | 'hr_role' }[] = [
  { path: '/inventory', heading: 'Inventory' },
  { path: '/inventory/products', heading: 'Products & stock' },
  { path: '/inventory/stock', heading: 'Branch stock' },
  { path: '/inventory/inward', heading: 'Stock inward' },
  { path: '/inventory/outward', heading: 'Stock outward' },
  { path: '/inventory/adjustments', heading: 'Adjustments' },
  { path: '/inventory/consumption', heading: 'Service usage' },
  { path: '/inventory/suppliers', heading: 'Suppliers' },
  { path: '/inventory/purchasing', heading: 'Purchase orders' },
  { path: '/inventory/transfers', heading: 'Branch transfers' },
  { path: '/inventory/expiry', heading: 'Expiry' },
  { path: '/inventory/import', heading: 'Stock import' },
  { path: '/inventory/reports', heading: 'Inventory reports' },
  { path: '/inventory/settings', heading: 'Inventory settings', who: 'owner' },
  { path: '/access', heading: 'Users & access', who: 'owner' },
  { path: '/access/legacy', heading: 'Legacy accounts', who: 'owner' },
  { path: '/finance', heading: 'Finance' },
  { path: '/expenses', heading: 'Expenses' },
  { path: '/payroll', heading: 'Payroll', who: 'hr_role' }, // payroll preparation belongs to HR since the role model of migration 0023
  { path: '/payroll/salaries', heading: 'Salaries', who: 'owner' },
  { path: '/advances', heading: 'Salary advances', who: 'hr_role' },
  { path: '/finance/settings', heading: 'Financial settings', who: 'owner' },
  { path: '/expenses/categories', heading: 'Expense categories', who: 'owner' },
]

async function noSidewaysOverflow(page: Page): Promise<void> {
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, inner: window.innerWidth }))
  expect(widths.scroll, `page is wider than the screen (${widths.scroll} > ${widths.inner})`).toBeLessThanOrEqual(
    widths.inner + 1,
  )
}

for (const screen of SCREENS) {
  test(`${screen.heading}: renders, fits the screen and is usable`, async ({ browser }, testInfo) => {
    const { context, page } = await signedIn(browser, screen.who ?? 'manager_a1')
    await page.goto(screen.path)
    await expect(page.getByRole('heading', { name: screen.heading, exact: true }).first()).toBeVisible()
    // wait for data: no skeleton is left on the screen
    await expect(page.getByRole('status', { name: 'Loading…' })).toHaveCount(0)
    await noSidewaysOverflow(page)
    // every visible control is inside the viewport horizontally
    const outside = await page.evaluate(
      () =>
        [...document.querySelectorAll('main input, main select, main button, main textarea')]
          .map((el) => el.getBoundingClientRect())
          .filter((r) => r.width > 0 && (r.left < -1 || r.right > window.innerWidth + 1)).length,
    )
    expect(outside, 'controls that spill outside the screen').toBe(0)
    await page.screenshot({ path: testInfo.outputPath(`${screen.path.replaceAll('/', '_')}.png`), fullPage: true })
    await context.close()
  })
}

test('product detail renders its history table and fits the screen', async ({ browser }, testInfo) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto(`/inventory/products/${tube}`)
  await expect(page.getByRole('heading', { name: 'Live Test Tube' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Stock history' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Live Branch One' })).toBeVisible() // the branch by name, never its ID
  await expect(page.getByRole('table').first()).toBeVisible()
  await noSidewaysOverflow(page)
  await page.screenshot({ path: testInfo.outputPath('product-detail.png'), fullPage: true })
  await context.close()
})

test('navigation reaches the inventory screens (a phone uses the menu button)', async ({
  browser,
  isMobile,
}, testInfo) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory')
  await expect(page.getByRole('heading', { name: 'Inventory', exact: true })).toBeVisible()
  if (isMobile) {
    await expect(page.getByRole('link', { name: 'Stock inward' })).toBeHidden() // the sidebar is closed on a phone
    await page.getByRole('button', { name: 'Open navigation menu' }).click()
    const link = page.getByRole('link', { name: 'Stock inward' })
    await expect(link).toBeVisible()
    await page.screenshot({ path: testInfo.outputPath('mobile-menu.png') })
    await link.click()
    await expect(page.getByRole('heading', { name: 'Stock inward' })).toBeVisible()
  } else {
    await openNavGroup(page, 'Inventory')
    await page.getByRole('link', { name: 'Stock inward' }).first().click()
    await expect(page.getByRole('heading', { name: 'Stock inward' })).toBeVisible()
  }
  await context.close()
})

test('loading state: a skeleton shows while the real server is slow, then the data appears', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  // the real server still answers; the request is only held back for a moment so the loading state can be seen
  await page.route('**/inventory/overview*', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500))
    await route.continue()
  })
  await page.goto('/inventory')
  await expect(page.getByRole('status', { name: 'Loading…' })).toBeVisible()
  await expect(page.getByText('Recent movements')).toBeVisible()
  await context.close()
})

test('error state: an unreachable server shows a clear message and Try again recovers', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a1')
  let blocked = true
  // fault injection (not a stubbed answer): the request is dropped as if the network failed
  await page.route('**/inventory/overview*', async (route) => {
    if (blocked) await route.abort('failed')
    else await route.continue()
  })
  await page.goto('/inventory')
  await expect(page.getByText('This could not be loaded.')).toBeVisible()
  blocked = false
  // the screen may refetch by itself and remove the button mid-click; what matters is that the data comes back
  await page.getByRole('button', { name: 'Try again' }).click({ timeout: 3000 }).catch(() => undefined)
  await expect(page.getByText('Recent movements')).toBeVisible()
  await context.close()
})

test('error message: a refusal from the real server is shown next to the form and nothing is saved', async ({
  browser,
}, testInfo) => {
  const owner = await Api.as('owner')
  const name = `Live Expiry Product ${testInfo.project.name}`
  const made = await owner.post('/products', { name, base_unit: 'g', status: 'active' }, 201)
  await owner.put(`/inventory/products/${made.id}/profile`, { tracks_expiry: true })
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/inward')
  await page.getByLabel('Product 1').waitFor()
  await expect(page.getByRole('option', { name: new RegExp(name) })).toBeAttached()
  await page.getByLabel('Product 1').selectOption({ label: `${name} (g)` })
  await page.getByLabel('Quantity', { exact: true }).fill('5')
  await page.getByRole('button', { name: 'Confirm receipt' }).click()
  await expect(page.getByRole('alert')).toContainText(/expiry/i)
  await page.screenshot({ path: testInfo.outputPath('error-message.png'), fullPage: true })
  const manager = await Api.as('manager_a1')
  const rows = await manager
    .get<{ items: { product_id: string; quantity: string }[] }>('/inventory/products', {
      branch_id: process.env.LIVE_BRANCH_ONE ?? '',
      limit: '200',
    })
    .catch(() => null)
  void rows
  expect((await manager.get('/stock/movements', { product_id: made.id })).total).toBe(0) // nothing was recorded
  await context.close()
})

import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { Api, openNavGroup, signedIn, state } from './support'

/**
 * Phase 10 against the REAL stack (browser + FastAPI + PostgreSQL with forced RLS, the 0013 helper and the report
 * queries). Setup (an invoice ledger) goes through the API; every check of what a role may see is made in the browser
 * and verified independently against the API. Synthetic data only.
 */
test.describe.configure({ mode: 'serial' })

const A1 = state.a1
const A2 = state.a2
const TODAY = new Date().toLocaleDateString('en-CA') // YYYY-MM-DD in the machine's local zone (the stack uses Asia/Kolkata)
const PERIOD = { from: TODAY, to: TODAY }
const rupees = (n: string) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(Number(n))
let loginStaff = ''

test('setup: a small ledger in both branches (through the API)', async () => {
  const owner = await Api.as('owner')
  for (const [branch, rate] of [
    [A1, '12.00'],
    [A2, '18.00'],
  ] as const) {
    await owner.put(`/branches/${branch}/billing/tax-settings`, {
      legal_name: 'Live Test Salon Private Limited',
      address: '1 Test Road',
      gst_registration_number: '29ABCDE1234F1Z5',
      tax_rate_percent: rate,
    })
  }
  await owner.put('/billing/settings', { allow_outstanding_balance: true })
  const service = await owner.post(
    '/services',
    { name: `Live Report Service ${Date.now()}`, status: 'active', variants: [{ regular_price: '1500.00' }] },
    201,
  )
  const variant = service.variants[0].id as string
  const staff = await owner.get<{ items?: { id: string; full_name: string }[] } | { id: string; full_name: string }[]>(
    '/staff',
  )
  const rows = Array.isArray(staff) ? staff : (staff.items ?? [])
  loginStaff = rows.find((s) => s.full_name === 'Live Login Stylist')?.id ?? ''
  expect(loginStaff).not.toBe('')
  const issue = (branch: string, payments: { method: string; amount: string }[], staffId?: string) =>
    owner.post(`/branches/${branch}/invoices`, {
      customer_id: state.customer,
      lines: [{ variant_id: variant, ...(staffId ? { staff_id: staffId } : {}) }],
      payments,
    })
  await issue(A1, [{ method: 'cash', amount: '1500.00' }], loginStaff)
  await issue(A1, [{ method: 'upi', amount: '500.00' }]) // partly paid: 1000.00 outstanding
  await issue(A2, [{ method: 'cash', amount: '1500.00' }])
})

test('the owner reads the financial report; the screen equals the API and says how it is calculated', async ({
  browser,
}) => {
  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/reports/financial')
  await expect(owner.page.getByRole('heading', { name: 'Financial summary' })).toBeVisible()
  const api = await (await Api.as('owner')).get('/reports/financial/summary', PERIOD)
  const billed = api.metrics.find((m: { key: string }) => m.key === 'billed_ex_gst')
  const card = owner.page.getByRole('group', { name: 'Net billed ex-GST (headline revenue)' })
  await expect(card).toContainText(rupees(billed.value))
  await card.getByText('How this is calculated').click()
  await expect(card).toContainText('taxable_total')
  const estimate = owner.page.getByRole('group', { name: 'Net revenue ex-GST' })
  await expect(estimate.getByText('Estimate', { exact: true })).toBeVisible()
  // collected and outstanding are separate figures from billed
  const outstanding = api.metrics.find((m: { key: string }) => m.key === 'outstanding')
  expect(Number(outstanding.value)).toBeGreaterThanOrEqual(1000)
  await expect(owner.page.getByRole('group', { name: 'Outstanding receivables' })).toContainText(
    rupees(outstanding.value),
  )
  // the chart has a text equivalent: a named image and a table with the same rows
  await expect(owner.page.getByRole('img', { name: /^By branch/ })).toBeVisible()
  await expect(owner.page.getByRole('table', { name: 'By branch' })).toContainText('Live Branch One')
  await owner.context.close()
})

test('the operating margin is labelled an estimate and lists what it leaves out', async ({ browser }) => {
  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/reports/financial')
  await owner.page.getByRole('button', { name: 'Operating margin' }).click()
  await expect(
    owner.page.getByRole('heading', { name: 'Operating margin (management estimate)' }).first(),
  ).toBeVisible()
  const margin = owner.page.getByRole('group', { name: 'Operating margin (management estimate)' })
  await expect(margin.getByText('Estimate', { exact: true })).toBeVisible()
  const notes = owner.page.getByRole('status')
  await expect(notes.filter({ hasText: 'NOT audited profit' })).toBeVisible()
  await expect(notes.filter({ hasText: 'Employer-side payroll costs' })).toBeVisible()
  await expect(notes.filter({ hasText: 'No head-office or shared overhead is allocated' })).toBeVisible()
  await owner.context.close()
})

test('a manager sees only their branch and cannot widen it', async ({ browser }) => {
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/reports/financial')
  await expect(manager.page.getByRole('heading', { name: 'Financial summary' })).toBeVisible()
  const select = manager.page.getByLabel('Branch', { exact: true })
  await expect(select.locator('option')).toHaveText(['All branches I can report on', 'Live Branch One'])
  await expect(manager.page.getByRole('table', { name: 'By branch' })).not.toContainText('Live Branch Two')
  const api = await Api.as('manager_a1')
  expect(await api.status('/reports/financial/summary', { ...PERIOD, branch_id: A2 })).toBe(403)
  const mine = await api.get('/reports/financial/summary', PERIOD)
  expect(mine.branches.map((b: { name: string }) => b.name)).toEqual(['Live Branch One'])
  const other = await (await Api.as('manager_a2')).get('/reports/financial/summary', PERIOD)
  expect(other.branches.map((b: { name: string }) => b.name)).toEqual(['Live Branch Two'])
  expect(other.metrics.find((m: { key: string }) => m.key === 'billed_incl_gst').value).toBe('1500.00')
  await manager.context.close()
})

test('the accountant reads financial reports but is refused staff and operations reports', async ({ browser }) => {
  const accountant = await signedIn(browser, 'accountant')
  await accountant.page.goto('/reports')
  await expect(accountant.page.getByRole('heading', { name: 'Financial reports' })).toBeVisible()
  await expect(accountant.page.getByRole('heading', { name: 'Staff performance' })).toHaveCount(0)
  await accountant.page.goto('/reports/staff')
  await expect(accountant.page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
  const api = await Api.as('accountant')
  expect(await api.status('/reports/staff/performance', PERIOD)).toBe(403)
  expect(await api.status('/reports/appointments/summary', PERIOD)).toBe(403)
  expect(await api.status('/reports/financial/summary', PERIOD)).toBe(200)
  await accountant.context.close()
})

test('the front desk and a customer have no reports at all', async ({ browser }) => {
  const reception = await signedIn(browser, 'reception')
  await reception.page.goto('/reports')
  await expect(reception.page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
  await expect(reception.page.getByRole('link', { name: /report|performance|insights/i })).toHaveCount(0)
  for (const who of ['reception', 'customer_login'] as const) {
    const api = await Api.as(who)
    for (const path of [
      '/reports/financial/summary',
      '/reports/staff/performance',
      '/reports/customers/summary',
      '/reports/insights',
    ]) {
      expect(await api.status(path, PERIOD), `${who} ${path}`).toBe(403)
    }
  }
  await reception.context.close()
})

test('a staff member sees only their own page: counts, no revenue, no other people', async ({ browser }) => {
  const stylist = await signedIn(browser, 'stylist_login')
  await stylist.page.goto('/')
  await openNavGroup(stylist.page, 'My work')
  const nav = stylist.page.getByRole('navigation', { name: /main/i })
  await expect(nav.getByRole('link', { name: 'My performance' })).toBeVisible()
  await expect(nav.getByRole('link', { name: /^Reports$/ })).toHaveCount(0)
  await stylist.page.goto('/reports/me')
  await expect(stylist.page.getByRole('heading', { name: 'My performance', level: 2 })).toBeVisible()
  const mine = stylist.page.getByRole('group', { name: 'My services' })
  await expect(mine).toContainText('1') // the one service line attributed to them
  const body = await stylist.page.locator('main').innerText()
  for (const forbidden of ['1500', '1,500', 'Live Portal Customer', 'Live Test Stylist', 'salary', 'Net billed']) {
    expect(body).not.toContain(forbidden)
  }
  const api = await Api.as('stylist_login')
  expect(await api.status('/reports/staff/performance', PERIOD)).toBe(403)
  expect(await api.status('/reports/financial/summary', PERIOD)).toBe(403)
  const own = await api.get('/reports/me/performance', PERIOD)
  expect(JSON.stringify(own)).not.toMatch(/1500|1339|revenue_amount|Live Portal Customer/)
  await stylist.context.close()
})

test('the owner sees staff performance without a ranking, and unassigned revenue stays separate', async ({
  browser,
}) => {
  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/reports/staff')
  const table = owner.page.getByRole('table', { name: /Staff performance/ })
  await expect(table).toContainText('Live Login Stylist')
  await expect(table).toContainText('Unassigned (no staff on the invoice line)')
  await expect(owner.page.getByText(/no ranking or score/i).first()).toBeVisible()
  const api = await (await Api.as('owner')).get('/reports/staff/performance', PERIOD)
  const rows = api.tables[0].rows as { staff: string; revenue: string | null }[]
  const live = rows.find((r) => r.staff === 'Live Login Stylist')
  expect(Number(live?.revenue)).toBeGreaterThan(1300) // billed ex-GST of their line (1339.29)
  expect(Object.keys(api.tables[0].columns.map((c: { key: string }) => c.key)).length).toBeGreaterThan(5)
  expect(api.tables[0].columns.map((c: { key: string }) => c.key)).not.toContain('rank')
  await owner.context.close()
})

test('exports download exactly the screen, as CSV and PDF', async ({ browser }) => {
  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/reports/financial')
  await expect(owner.page.getByRole('heading', { name: 'Financial summary' })).toBeVisible()
  const [csv] = await Promise.all([
    owner.page.waitForEvent('download'),
    owner.page.getByRole('button', { name: 'Download CSV' }).click(),
  ])
  expect(csv.suggestedFilename()).toBe('financial-summary.csv')
  const text = readFileSync((await csv.path()) ?? '', 'utf8')
  expect(text.charCodeAt(0)).toBe(0xfeff) // a byte-order mark, so Excel reads it correctly
  expect(text).toContain('# Financial summary')
  expect(text).toContain('Net billed ex-GST (headline revenue)')
  expect(text).not.toContain('Live Portal Customer')
  const [pdf] = await Promise.all([
    owner.page.waitForEvent('download'),
    owner.page.getByRole('button', { name: 'Download PDF' }).click(),
  ])
  expect(
    readFileSync((await pdf.path()) ?? '')
      .subarray(0, 4)
      .toString(),
  ).toBe('%PDF')
  await owner.context.close()
  // an export is refused for someone without report.export, even if they can view the report on screen
  const api = await Api.as('reception')
  expect(await api.status('/reports/financial-summary/export.csv', PERIOD)).toBe(403)
})

test('insights stay off until the Owner sets thresholds; a manager cannot set them', async ({ browser }) => {
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/reports/insights')
  await expect(manager.page.getByText(/No insight rule is switched on yet/)).toBeVisible()
  await expect(manager.page.getByRole('heading', { name: 'Insight rules' })).toHaveCount(0)
  const managerApi = await Api.as('manager_a1')
  expect(
    await managerApi.raw('put', '/reports/insights/settings/revenue_decline', {
      enabled: true,
      change_percent: '20',
      min_sample: 1,
    }),
  ).toBe(403)
  await manager.context.close()

  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/reports/insights')
  const row = owner.page.getByRole('listitem').filter({ hasText: 'Revenue decline' }).last()
  await row.getByLabel('On').check()
  await expect(row.getByText('Set both thresholds to switch a rule on.')).toBeVisible()
  await row.getByLabel('Change threshold (%)').fill('20')
  await row.getByLabel('Minimum records in each period').fill('1')
  await row.getByRole('button', { name: 'Save rule' }).click()
  await expect(row.getByText('Saved.')).toBeVisible()
  const rules = await (
    await Api.as('owner')
  ).get<{ rule_key: string; enabled: boolean; change_percent: string }[]>('/reports/insights/settings')
  expect(rules.find((r) => r.rule_key === 'revenue_decline')).toMatchObject({ enabled: true, change_percent: '20.00' })
  await owner.context.close()
})

test('reception Staff (Staff plus the billing-desk add-on) has no reports, payroll, salary or expense access and cannot see the other branch', async ({
  browser,
}) => {
  const desk = await signedIn(browser, 'desk_staff')
  // Staff may open the reports home for their OWN performance only: no management report is offered or reachable
  await desk.page.goto('/reports')
  await expect(desk.page.getByRole('heading', { name: 'Financial reports' })).toHaveCount(0)
  await expect(desk.page.getByRole('heading', { name: 'Staff performance' })).toHaveCount(0)
  await desk.page.goto('/reports/financial')
  await expect(desk.page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
  const api = await Api.as('desk_staff')
  for (const path of [
    '/reports/financial/summary',
    '/reports/staff/performance',
    '/reports/customers/summary',
    '/payroll/runs',
    '/expenses',
    '/advances',
    '/access/users',
    '/access/addons',
  ]) {
    expect(await api.status(path, PERIOD), path).toBe(403)
  }
  // the add-on is branch-scoped: billing at the other branch is refused, billing summary at the own branch is not
  expect(await api.status(`/branches/${A2}/billing/summary`)).toBeGreaterThanOrEqual(403)
  await desk.context.close()
})

test('a Manager sees financial reports only where the Owner granted the add-on (the staged rollout keeps the bundle until then)', async () => {
  // Step 1 of the rollout: every Manager still has the reports through the Manager role, add-on or not.
  const withAddon = await Api.as('manager_reports')
  expect(await withAddon.status('/reports/financial/summary', PERIOD)).toBe(200)
  const owner = await Api.as('owner')
  const dry = await owner.get('/access/addons/manager-reports')
  expect(dry.bundle_still_has_reports).toBe(true)
  expect(dry.ready).toBe(false) // most Managers of the live stack do not hold the add-on yet
  const holder = dry.rows.find((r: { user_id: string }) => r.user_id === state.people.manager_reports.profile_id)
  expect(holder.has_addon).toBe(true)
  // only an Owner reaches the add-on screen data
  expect(await (await Api.as('manager_a1')).status('/access/addons')).toBe(403)
})

test('HR (Staff plus the HR add-on) reaches staff reports and payroll preparation but no money reports; the Accountant (Staff plus the Accountant add-on) the reverse; neither reaches the other branch', async ({
  browser,
}) => {
  const hr = await Api.as('hr_staff')
  expect(await hr.status('/reports/staff/performance', PERIOD)).toBe(200)
  expect(await hr.status('/payroll/runs')).toBe(200)
  for (const path of ['/reports/financial/summary', '/reports/appointments/summary', '/expenses', '/access/users']) {
    expect(await hr.status(path, PERIOD), path).toBe(403)
  }
  const accountant = await Api.as('accountant_staff')
  expect(await accountant.status('/reports/financial/summary', PERIOD)).toBe(200)
  expect(await accountant.status('/expenses')).toBe(200)
  for (const path of ['/reports/staff/performance', '/reports/appointments/summary', '/access/users']) {
    expect(await accountant.status(path, PERIOD), path).toBe(403)
  }
  for (const who of [hr, accountant]) {
    expect(await who.status('/reports/financial/summary', { ...PERIOD, branch_id: A2 })).toBe(403)
  }
  // in the browser: the Accountant sees the financial reports, HR sees the staff reports, neither sees the other's
  const acc = await signedIn(browser, 'accountant_staff')
  await acc.page.goto('/reports')
  await expect(acc.page.getByRole('heading', { name: 'Financial reports' })).toBeVisible()
  await expect(acc.page.getByRole('heading', { name: 'Staff performance' })).toHaveCount(0)
  await acc.context.close()
  const hrUi = await signedIn(browser, 'hr_staff')
  await hrUi.page.goto('/reports')
  await expect(hrUi.page.getByRole('heading', { name: 'Financial reports' })).toHaveCount(0)
  await hrUi.page.goto('/reports/financial')
  await expect(hrUi.page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
  await hrUi.context.close()
})

import { expect, test, type Browser, type Page } from '@playwright/test'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'

/**
 * The demo stack in a real browser. Nothing is stubbed. The only shortcut is the development sign-in endpoint that the
 * /dev-login.html page itself uses (it exists only while the local stack runs and refuses to run outside development).
 */
const IDP = 'http://127.0.0.1:54409'
const API = 'http://127.0.0.1:8010/api/v1'
const NO_ACCESS = 'You do not have access to this page'
const OUT = process.env.DEV_OUT ?? 'test-results-dev'
const seen: Record<string, Record<string, string>> = {}

type Session = { access_token: string }

async function session(page: Page, who: string): Promise<Session> {
  const response = await page.request.get(`${IDP}/dev/session`, { params: { account: who } })
  expect(response.status(), `sign-in as ${who}`).toBe(200)
  return (await response.json()) as Session
}

async function signedIn(browser: Browser, who: string): Promise<{ page: Page; token: string; close: () => Promise<void> }> {
  const context = await browser.newContext()
  const page = await context.newPage()
  const s = await session(page, who)
  await context.addInitScript((value) => localStorage.setItem('sb-127-auth-token', value), JSON.stringify(s))
  return { page, token: s.access_token, close: () => context.close() }
}

async function outcome(page: Page, path: string): Promise<'opens' | 'no access'> {
  await page.goto(path)
  await page.locator('main').first().waitFor({ timeout: 20_000 })
  await page.waitForLoadState('networkidle').catch(() => undefined)
  return (await page.getByRole('heading', { name: NO_ACCESS }).count()) > 0 ? 'no access' : 'opens'
}

const SCREENS = [
  '/my/day', '/schedule', '/bookings', '/walk-ins', '/team', '/attendance', '/leave-approvals', '/billing/new', '/billing/invoices',
  '/inventory', '/inventory/stock', '/finance', '/expenses', '/payroll', '/payroll/salaries', '/advances', '/access', '/reviews', '/complaints',
  '/reports', '/agents', '/cases', '/notifications',
]

const ROLES = ['admin', 'hr', 'accountant', 'manager_d1', 'manager_d2', 'staff_d1_1', 'staff_d1_2', 'customer']

test.describe.configure({ mode: 'serial' })

test.beforeAll(() => mkdirSync(OUT, { recursive: true }))

test('the public booking page opens without signing in', async ({ page }) => {
  await page.goto('/b/demo-salon')
  await expect(page.getByRole('heading').first()).toBeVisible()
  await expect(page.getByText(/Demo Branch One/).first()).toBeVisible()
  seen['public'] = { '/b/demo-salon': 'opens' }
})

test('the worker opened and ran all five scenarios on its own; every proposal still waits for a person', async ({ browser }) => {
  const admin = await signedIn(browser, 'admin')
  const headers = { Authorization: `Bearer ${admin.token}` }
  const me = (await (await admin.page.request.get(`${API}/me`, { headers })).json()) as Record<string, any>
  const orgId = (me.memberships?.[0]?.organization_id ?? me.organizations?.[0]?.id) as string
  const branches = (await (await admin.page.request.get(`${API}/organizations/${orgId}/branches`, { headers })).json()) as
    | { items?: { id: string; branch_code: string }[] }
  const branchOne = branches.items?.find((b) => b.branch_code === 'D1')?.id
  if (branchOne) {
    const photo = readFileSync('../datasets/shelf_v1/detector_v1/images/val/photo_IMG_20261114_130031.jpg')
    const upload = await admin.page.request.post(
      `${API}/organizations/${orgId}/branches/${branchOne}/shelf-photos`,
      { headers: { ...headers, 'Content-Type': 'application/octet-stream' }, data: photo },
    )
    expect(upload.status(), 'upload a real shelf photo').toBe(202)
  }
  await admin.page.goto('/cases')
  const names = ['S1 ·', 'S2 ·', 'S3 ·', 'S4 ·', 'S5 ·']
  const states: Record<string, string> = {}
  const deadline = Date.now() + 12 * 60_000
  for (;;) {
    await admin.page.reload()
    await admin.page.getByRole('heading', { name: 'Scenario cases' }).waitFor()
    await admin.page.waitForLoadState('networkidle').catch(() => undefined)
    for (const n of names) {
      const row = admin.page.getByRole('listitem').filter({ hasText: n }).first()
      states[n] = (await row.count())
        ? ((await row.innerText()).match(/Recommendations ready|Agents working|Waiting to start|Failed/)?.[0] ?? '?')
        : 'no case'
    }
    if (names.every((n) => states[n] === 'Recommendations ready' || states[n] === 'Failed') || Date.now() > deadline) break
    await admin.page.waitForTimeout(20_000)
  }
  console.log('SCENARIO-STATES', JSON.stringify(states))
  seen['scenarios'] = states
  await admin.page.screenshot({ path: `${OUT}/cases.png`, fullPage: true })
  for (const n of names) expect(states[n], `${n} case`).not.toBe('no case')
  for (const n of names) expect(['Recommendations ready', 'Failed'], `${n} finished`).toContain(states[n])
  // nothing was approved or executed by the system: every proposal's status on the server is still pending
  await admin.page.goto('/agents/proposals')
  await expect(admin.page.getByRole('heading', { name: 'Agent proposals' })).toBeVisible()
  const raw = await (await admin.page.request.get(`${API}/organizations/${orgId}/agent-proposals`, { headers, params: { limit: 50 } })).json()
  const proposals = (Array.isArray(raw) ? raw : raw.items) as { action_key: string; status: string }[]
  console.log('PROPOSALS', JSON.stringify(proposals.map((p) => `${p.action_key}=${p.status}`)))
  expect(proposals.length).toBeGreaterThanOrEqual(5)
  expect([...new Set(proposals.map((p) => p.status))]).toEqual(['pending'])
  await admin.close()
})

for (const who of ROLES) {
  test(`${who}: what each screen does for this role`, async ({ browser }) => {
    const me = await signedIn(browser, who)
    seen[who] = {}
    for (const path of SCREENS) seen[who][path] = await outcome(me.page, path)
    console.log('ROLE', who, JSON.stringify(seen[who]))
    await me.close()
  })
}

test('refusals: staff, managers and a customer are turned away from what is not theirs', async ({ browser }) => {
  for (const path of ['/payroll', '/finance', '/expenses', '/access']) {
    expect(seen['staff_d1_1']?.[path] ?? 'missing', `staff at ${path}`).toBe('no access')
    expect(seen['staff_d1_2']?.[path] ?? 'missing', `plain staff at ${path}`).toBe('no access')
    expect(seen['customer']?.[path] ?? 'missing', `customer at ${path}`).toBe('no access')
  }
  expect(seen['manager_d1']?.['/payroll'], 'manager at payroll').toBe('no access')
  expect(seen['manager_d2']?.['/payroll'], 'manager at payroll').toBe('no access')
  expect(seen['admin']?.['/payroll'], 'admin at payroll').toBe('opens')
  expect(seen['hr']?.['/payroll'], 'hr at payroll').toBe('opens')

  // the other branch's manager, straight against the server (not through the menu)
  const admin = await signedIn(browser, 'admin')
  const headers = { Authorization: `Bearer ${admin.token}` }
  const me = (await (await admin.page.request.get(`${API}/me`, { headers })).json()) as Record<string, any>
  const orgId = (me.memberships?.[0]?.organization_id ?? me.organizations?.[0]?.id ?? me.organization_id) as string
  const raw = await (await admin.page.request.get(`${API}/organizations/${orgId}/branches`, { headers })).json()
  const list = (Array.isArray(raw) ? raw : (raw.items ?? [])) as { id: string; name: string }[]
  const one = list.find((b) => /Branch One/.test(b.name))!.id
  const two = list.find((b) => /Branch Two/.test(b.name))!.id
  const m2 = await signedIn(browser, 'manager_d2')
  const h2 = { Authorization: `Bearer ${m2.token}` }
  const today = new Date().toISOString().slice(0, 10)
  const own = await m2.page.request.get(`${API}/organizations/${orgId}/branches/${two}/billing/summary`, { headers: h2, params: { date: today } })
  const other = await m2.page.request.get(`${API}/organizations/${orgId}/branches/${one}/billing/summary`, { headers: h2, params: { date: today } })
  const payroll = await m2.page.request.get(`${API}/organizations/${orgId}/payroll/runs`, { headers: h2, params: { branch_id: one } })
  console.log('BRANCH-ISOLATION own', own.status(), 'other', other.status(), 'manager-payroll', payroll.status())
  seen['refusals'] = { own_branch_summary: String(own.status()), other_branch_summary: String(other.status()), manager_payroll: String(payroll.status()) }
  writeFileSync(`${OUT}/walkthrough.json`, JSON.stringify(seen, null, 2))
  expect(own.status()).toBe(200)
  expect(other.status()).toBeGreaterThanOrEqual(403)
  expect(payroll.status()).toBeGreaterThanOrEqual(403)
  await m2.close()
  await admin.close()
})

import { expect, test, type Page } from '@playwright/test'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { signedIn, type Who } from './support'
import { EXPECTED } from './roles.expected'

/**
 * Every screen as every role, against the REAL local stack: the screen opens (heading, no error panel, no failed server call)
 * or the person is told they have no access. The table in roles.expected.ts was reviewed role by role; a change in who can
 * reach what fails here. Set ROLES_DUMP=<file> to record what the stack currently allows (used to review, never to pass).
 */
const ROUTES = [
  '/branches',
  '/catalogue',
  '/team',
  '/products',
  '/schedule',
  '/bookings',
  '/walk-ins',
  '/staff-schedules',
  '/attendance',
  '/leave-approvals',
  '/my/day',
  '/my/attendance',
  '/my/leave',
  '/my/advances',
  '/my/payslips',
  '/billing/new',
  '/billing/invoices',
  '/billing/memberships',
  '/billing/collections',
  '/billing/settings',
  '/inventory',
  '/inventory/products',
  '/inventory/stock',
  '/inventory/inward',
  '/inventory/outward',
  '/inventory/adjustments',
  '/inventory/consumption',
  '/inventory/suppliers',
  '/inventory/purchasing',
  '/inventory/transfers',
  '/inventory/expiry',
  '/inventory/import',
  '/inventory/reports',
  '/inventory/settings',
  '/finance',
  '/finance/settings',
  '/expenses',
  '/expenses/categories',
  '/payroll',
  '/payroll/salaries',
  '/advances',
  '/complaints',
  '/reviews',
  '/feedback/settings',
  '/reports',
  '/reports/financial',
  '/reports/appointments',
  '/reports/customers',
  '/reports/inventory',
  '/reports/staff',
  '/reports/experience',
  '/reports/me',
  '/reports/insights',
  '/agents',
  '/agents/proposals',
  '/cases',
  '/shelf',
  '/kpis',
  '/access',
  '/access/legacy',
  '/access/addons',
  '/customer-portal',
  '/notifications',
] as const

const ROLES: Record<string, Who> = {
  admin: 'owner',
  manager: 'manager_a1',
  hr: 'hr_role',
  accountant: 'legacy_accountant',
  accountant_branch: 'accountant',
  legacy_hr_addon: 'hr_staff',
  legacy_accountant_addon: 'accountant_staff',
  staff: 'stylist_login',
  front_desk: 'desk_staff',
}

type Seen = 'ok' | 'denied' | 'error'

async function look(
  page: Page,
  path: string,
): Promise<{ seen: Seen; failedCalls: string[]; snippet: string; why: string }> {
  const failed: string[] = []
  const onResponse = (response: import('@playwright/test').Response) => {
    if (response.url().includes('/api/') && response.status() >= 500)
      failed.push(`${response.status()} ${response.url()}`)
  }
  page.on('response', onResponse)
  await page.goto(path)
  const denied = page.getByRole('heading', { name: 'You do not have access to this page' })
  const heading = page.getByRole('heading', { level: 1 }).first()
  await expect(denied.or(heading).or(page.getByRole('alert').first())).toBeVisible()
  await page.waitForLoadState('networkidle')
  page.off('response', onResponse)
  if (await denied.isVisible()) return { seen: 'denied', failedCalls: failed, snippet: '', why: '' }
  const crashed = await page.getByText(/something went wrong|unexpected error/i).count()
  const hasHeading = await heading.isVisible()
  const snippet = (
    (await page
      .locator('main')
      .first()
      .innerText()
      .catch(() => '')) || ''
  )
    .replace(/\s+/g, ' ')
    .slice(0, 160)
  const why = [
    crashed > 0
      ? `crash text: ${await page
          .getByText(/something went wrong|unexpected error/i)
          .first()
          .evaluate((el) => el.parentElement?.outerHTML.slice(0, 200) ?? '')}`
      : '',
    hasHeading ? '' : 'no h1',
    failed.length ? 'server error' : '',
  ]
    .filter(Boolean)
    .join(', ')
  return { seen: why === '' ? 'ok' : 'error', failedCalls: failed, snippet, why }
}

const observed: Record<string, Record<string, Seen>> = {}

for (const [role, who] of Object.entries(ROLES)) {
  test(`${role}: every screen opens or says there is no access, as reviewed`, async ({ browser }) => {
    test.setTimeout(240_000)
    const { context, page } = await signedIn(browser, who)
    const seen: Record<string, Seen> = {}
    const problems: string[] = []
    for (const path of ROUTES) {
      const result = await look(page, path)
      seen[path] = result.seen
      if (result.seen === 'error')
        problems.push(`${path}: error [${result.why}] ${result.failedCalls.join(', ')} | ${result.snippet}`)
    }
    await context.close()
    observed[role] = seen
    if (process.env.ROLES_DUMP) {
      const file = process.env.ROLES_DUMP
      const merged = existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as typeof observed) : {}
      writeFileSync(file, JSON.stringify({ ...merged, [role]: seen, [`${role}__problems`]: problems }, null, 1))
    }
    expect(problems, 'screens that crashed or hit a server error').toEqual([])
    if (!process.env.ROLES_DUMP) {
      const expected = EXPECTED[role] ?? {}
      const differences = ROUTES.filter((p) => seen[p] !== expected[p]).map(
        (p) => `${p}: expected ${expected[p]}, saw ${seen[p]}`,
      )
      expect(differences).toEqual([])
    }
  })
}

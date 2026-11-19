import { expect, test } from '@playwright/test'
import { Api, signedIn, state } from './support'

/**
 * Phase 8 against the REAL stack (browser + FastAPI + PostgreSQL with RLS and the 0010 triggers). Every step is done
 * through the screens; direct API calls only verify the result. Synthetic data only.
 */
test.describe.configure({ mode: 'serial' })

const A1 = state.a1
const MONTH = new Date().toISOString().slice(0, 7)

test('an expense is recorded and submitted by a manager, approved by the owner and paid by the manager', async ({
  browser,
}) => {
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/expenses')
  await expect(manager.page.getByRole('heading', { name: 'Expenses' })).toBeVisible()
  await manager.page.getByRole('button', { name: 'Record expense' }).click()
  const sheet = manager.page.getByRole('dialog')
  await sheet.getByLabel('What was it for?').fill('Live towels')
  await sheet.getByLabel('Amount').fill('1200.00')
  await sheet.getByLabel('Receipt reference').fill('Folder 1')
  await sheet.getByRole('button', { name: 'Save and submit' }).click()
  const row = manager.page.getByRole('listitem').filter({ hasText: 'Live towels' })
  await expect(row).toContainText('Submitted')
  await expect(row.getByRole('button', { name: 'Approve' })).toHaveCount(0) // nobody approves their own expense

  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/expenses')
  const ownerRow = owner.page.getByRole('listitem').filter({ hasText: 'Live towels' })
  await ownerRow.getByRole('button', { name: 'Approve' }).click()
  await expect(ownerRow).toContainText('Approved')

  await manager.page.reload()
  await row.getByRole('button', { name: 'Record payment' }).click()
  const pay = manager.page.getByRole('dialog')
  await pay.getByLabel('Payment method').selectOption('upi')
  await pay.getByRole('button', { name: 'Record payment' }).click()
  await expect(row).toContainText('Paid')

  const api = await Api.as('manager_a1')
  const listed = await api.get('/expenses', { branch_id: A1 })
  expect(listed.find((e: { title: string }) => e.title === 'Live towels')).toMatchObject({
    status: 'PAID',
    amount: '1200.00',
    payment_method: 'upi',
  })
  const summary = await (await Api.as('owner')).get('/finance/summary', { month: MONTH })
  expect(Number(summary.expenses.paid)).toBeGreaterThanOrEqual(1200)
  await manager.context.close()
  await owner.context.close()
})

test('payroll is calculated by the manager, approved and finalized by the owner', async ({ browser }) => {
  const ownerApi = await Api.as('owner')
  await ownerApi.post(
    '/salaries',
    { staff_id: state.stylist, branch_id: A1, monthly_salary: '21000.00', effective_from: '2026-01-01' },
    201,
  )
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/payroll')
  await manager.page.getByLabel('Payroll month').fill(MONTH)
  await manager.page.getByRole('button', { name: 'Calculate payroll' }).click()
  await expect(manager.page.getByText('Live Test Stylist')).toBeVisible()
  await expect(manager.page.getByText(/No statutory deductions/)).toBeVisible()
  await expect(manager.page.getByRole('button', { name: 'Approve payroll' })).toHaveCount(0)
  await manager.page.getByRole('button', { name: 'Submit for approval' }).click()
  await expect(manager.page.getByRole('button', { name: 'Submit for approval' })).toHaveCount(0) // the step is done
  const runUrl = manager.page.url()

  const owner = await signedIn(browser, 'owner')
  await owner.page.goto(runUrl.replace(/^https?:\/\/[^/]+/, ''))
  await owner.page.getByRole('button', { name: 'Approve payroll' }).click()
  await expect(owner.page.getByRole('button', { name: 'Approve payroll' })).toHaveCount(0)
  await owner.page.getByRole('button', { name: 'Finalize', exact: true }).click()
  const confirm = owner.page.getByRole('dialog')
  await expect(confirm).toContainText('cannot be undone')
  await confirm.getByRole('button', { name: 'Finalize', exact: true }).click()
  await expect
    .poll(async () => (await ownerApi.get('/payroll/runs', { branch_id: A1, period: MONTH }))[0]?.status)
    .toBe('FINALIZED')
  const runs = await ownerApi.get('/payroll/runs', { branch_id: A1, period: MONTH })
  expect(runs[0]).toMatchObject({ status: 'FINALIZED', employee_count: 1 })
  // a branch-two manager cannot open it, even directly
  expect(await (await Api.as('manager_a2')).status(`/payroll/runs/${runs[0].id}`)).toBe(404)

  // payments are recorded per employee: a partial payment leaves the payroll partly paid, never paid
  await owner.page.reload()
  await owner.page.getByRole('button', { name: 'Record payment' }).click()
  let sheet = owner.page.getByRole('dialog')
  await sheet.getByLabel('Amount paid (₹)').fill('1000.00')
  await sheet.getByLabel(/^Reference/).fill('LIVE-UTR-1')
  await sheet.getByRole('button', { name: 'Record payment' }).click()
  await expect(sheet).toBeHidden()
  await expect.poll(async () => (await ownerApi.get(`/payroll/runs/${runs[0].id}`)).status).toBe('PARTIALLY_PAID')
  const partly = await ownerApi.get(`/payroll/runs/${runs[0].id}`)
  expect(partly.paid_total).toBe('1000.00')
  expect(Number(partly.outstanding_total)).toBeGreaterThan(0)
  await expect(owner.page.getByRole('list', { name: 'Payments' })).toContainText('LIVE-UTR-1')

  // the rest of what is payable (the amount defaults to the outstanding balance): now the payroll is paid
  await owner.page.getByRole('button', { name: 'Record payment' }).click()
  sheet = owner.page.getByRole('dialog')
  await sheet.getByRole('button', { name: 'Record payment' }).click()
  await expect(sheet).toBeHidden()
  await expect.poll(async () => (await ownerApi.get(`/payroll/runs/${runs[0].id}`)).status).toBe('PAID')
  const paid = await ownerApi.get(`/payroll/runs/${runs[0].id}`)
  expect(paid.outstanding_total).toBe('0.00')
  expect(paid.paid_total).toBe(paid.payable_total)
  expect(await ownerApi.get(`/payroll/runs/${runs[0].id}/payments`)).toHaveLength(2)
  await expect(owner.page.getByRole('button', { name: 'Record payment' })).toHaveCount(0)
  await manager.context.close()
  await owner.context.close()
})

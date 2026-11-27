import { expect, test } from '@playwright/test'
import { Api, chooseBranch, signedIn, state } from './support'

/**
 * Phase 8 against the REAL stack (browser + FastAPI + PostgreSQL with RLS and the 0010 triggers). Every step is done
 * through the screens; direct API calls only verify the result. Synthetic data only.
 */
test.describe.configure({ mode: 'serial' })

const A1 = state.a1
const MONTH = new Date().toISOString().slice(0, 7)

test('an expense is recorded and submitted by a manager, verified and paid by the Accountant', async ({ browser }) => {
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
  // a Manager neither verifies nor approves nor pays (the role model of migration 0023)
  for (const name of ['Verify', 'Approve (above limit)', 'Record payment'])
    await expect(row.getByRole('button', { name })).toHaveCount(0)

  const accountant = await signedIn(browser, 'legacy_accountant')
  await accountant.page.goto('/expenses')
  const accountantRow = accountant.page.getByRole('listitem').filter({ hasText: 'Live towels' })
  await accountantRow.getByRole('button', { name: 'Verify' }).click()
  await expect(accountantRow).toContainText('Verified')
  await accountantRow.getByRole('button', { name: 'Record payment' }).click()
  const pay = accountant.page.getByRole('dialog')
  await pay.getByLabel('Payment method').selectOption('upi')
  await pay.getByRole('button', { name: 'Record payment' }).click()
  await expect(accountantRow).toContainText('Paid')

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
  await accountant.context.close()
})

test('payroll is prepared by HR, approved and finalized by the owner', async ({ browser }) => {
  const ownerApi = await Api.as('owner')
  await ownerApi.post(
    '/salaries',
    { staff_id: state.stylist, branch_id: A1, monthly_salary: '21000.00', effective_from: '2026-01-01' },
    201,
  )
  const manager = await signedIn(browser, 'hr_role') // HR prepares payroll since the role model of migration 0023
  await manager.page.goto('/payroll')
  await chooseBranch(manager.page, 'Live Branch One') // HR works across branches: pick one
  await manager.page.getByLabel('Payroll month').fill(MONTH)
  await manager.page.getByRole('button', { name: 'Calculate payroll' }).click()
  await expect(manager.page.getByText('Live Test Stylist')).toBeVisible()
  await expect(manager.page.getByText(/No statutory deductions/)).toBeVisible()
  await expect(manager.page.getByRole('button', { name: 'Approve payroll' })).toHaveCount(0)
  // Real rules: a run cannot leave draft while days are unresolved or a person has no salary. HR clears them first (HR resolves days; the
  // Admin sets salaries), then recalculates, exactly as in production.
  const hrApi = await Api.as('hr_role')
  type Detail = {
    unresolved_days: { staff_id: string; work_date: string }[]
    blocking_exceptions: { staff_id: string; kind: string }[]
  }
  const runId = manager.page.url().split('/').pop()!.split('?')[0]!
  for (let round = 0; round < 4; round++) {
    const detail = await hrApi.get<Detail>(`/payroll/runs/${runId}`)
    if (!detail.unresolved_days.length && !detail.blocking_exceptions.length) break
    for (const e of detail.blocking_exceptions.filter((x) => x.kind === 'no_salary_structure')) {
      await ownerApi.post(
        '/salaries',
        { staff_id: e.staff_id, branch_id: A1, monthly_salary: '15000.00', effective_from: '2026-01-01' },
        201,
      )
    }
    for (const e of detail.blocking_exceptions.filter((x) => x.kind === 'no_schedule')) {
      await ownerApi.put(`/staff/${e.staff_id}/schedule`, {
        branch_id: A1,
        effective_from: '2026-01-01',
        days: [1, 2, 3, 4, 5, 6].map((weekday) => ({ weekday, start_time: '09:00:00', end_time: '18:00:00' })),
      })
    }
    for (const d of detail.unresolved_days) {
      await hrApi.post(
        `/branches/${A1}/payroll/resolve-day`,
        { staff_id: d.staff_id, work_date: d.work_date, resolution: 'present', reason: 'Live test: attendance checked' },
        204,
      )
    }
    await manager.page.getByRole('button', { name: 'Recalculate' }).click()
    await manager.page.waitForTimeout(1500)
  }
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
  expect(runs[0]).toMatchObject({ status: 'FINALIZED' })
  expect(runs[0].employee_count).toBeGreaterThanOrEqual(1) // everyone with a salary at the branch is on the run
  // a Manager holds no payroll rights at all since the role model (D-079): refused outright, in any branch, even by direct call
  expect(await (await Api.as('manager_a2')).status(`/payroll/runs/${runs[0].id}`)).toBe(403)
  expect(await (await Api.as('manager_a1')).status(`/payroll/runs/${runs[0].id}`)).toBe(403)

  // payments are recorded per employee: a partial payment leaves the payroll partly paid, never paid
  await owner.page.reload()
  await owner.page.getByRole('button', { name: 'Record payment' }).first().click() // one button per payable employee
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

  // the rest of what is payable, employee by employee (the amount defaults to that employee's outstanding balance): now the payroll is paid
  for (let step = 0; step < 8; step++) {
    if ((await ownerApi.get(`/payroll/runs/${runs[0].id}`)).status === 'PAID') break
    await owner.page.reload()
    await owner.page.getByRole('button', { name: 'Record payment' }).first().click()
    sheet = owner.page.getByRole('dialog')
    await sheet.getByRole('button', { name: 'Record payment' }).click()
    await expect(sheet).toBeHidden()
  }
  await expect.poll(async () => (await ownerApi.get(`/payroll/runs/${runs[0].id}`)).status).toBe('PAID')
  const paid = await ownerApi.get(`/payroll/runs/${runs[0].id}`)
  expect(paid.outstanding_total).toBe('0.00')
  expect(paid.paid_total).toBe(paid.payable_total)
  expect((await ownerApi.get(`/payroll/runs/${runs[0].id}/payments`)).length).toBeGreaterThanOrEqual(2)
  await owner.page.reload()
  await expect(owner.page.getByRole('button', { name: 'Record payment' })).toHaveCount(0)
  await manager.context.close()
  await owner.context.close()
})

test('a salary advance is requested by staff, reviewed by HR, approved by the Admin and paid by the Accountant', async ({
  browser,
}) => {
  const staff = await Api.as('stylist_login')
  await staff.post('/advances', { amount: '2000.00', reason: 'Live advance', target_period: MONTH }, 201)

  const hr = await signedIn(browser, 'hr_role')
  await hr.page.goto('/advances')
  const hrRow = hr.page.getByRole('listitem').filter({ hasText: 'Live advance' })
  await expect(hrRow.getByRole('button', { name: 'Approve' })).toHaveCount(0) // HR reviews, the Admin approves
  await hrRow.getByRole('button', { name: 'Review' }).click()
  const note = hr.page.getByRole('dialog')
  await note.getByLabel('Your note for the Admin').fill('attendance checked')
  await note.getByRole('button', { name: 'Review' }).click()
  await expect(note).toBeHidden()

  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/advances')
  await owner.page.getByLabel('Status').selectOption('REVIEWED')
  const ownerRow = owner.page.getByRole('listitem').filter({ hasText: 'Live advance' })
  await ownerRow.getByRole('button', { name: 'Approve' }).click()

  const accountant = await signedIn(browser, 'legacy_accountant')
  await accountant.page.goto('/advances')
  await accountant.page.getByLabel('Status').selectOption('APPROVED')
  const payRow = accountant.page.getByRole('listitem').filter({ hasText: 'Live advance' })
  await payRow.getByRole('button', { name: 'Record payment' }).click()
  const pay = accountant.page.getByRole('dialog')
  await pay.getByLabel('Payment method').selectOption('cash')
  await pay.getByRole('button', { name: 'Record payment' }).click()
  await expect(pay).toBeHidden()

  const listed = await (await Api.as('owner')).get('/advances', { branch_id: A1 })
  expect(listed.find((a: { reason: string }) => a.reason === 'Live advance')).toMatchObject({
    status: 'PAID',
    amount_requested: '2000.00',
  })
  for (const c of [hr, owner, accountant]) await c.context.close()
})

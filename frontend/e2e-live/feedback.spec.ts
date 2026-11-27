import { expect, test } from '@playwright/test'
import { Api, signedIn, state } from './support'

/**
 * Phase 9 against the REAL stack (browser + FastAPI + PostgreSQL with RLS and the 0012 triggers). Every step is done
 * through the screens; direct API calls only verify the result. Synthetic data only.
 */
test.describe.configure({ mode: 'serial' })

const SUBJECT = 'Live colour uneven'
const INTERNAL = 'INTERNAL-ONLY-NOTE-7'
const REPLY = 'We are looking into this for you.'
const RESOLUTION = 'Redone free of charge.'
const LINK = 'https://reviews.example.test/live-salon'

test('a customer files a private complaint through the portal', async ({ browser }) => {
  const customer = await signedIn(browser, 'customer_login')
  await customer.page.goto('/customer/feedback?tab=complaints')
  await customer.page.getByRole('button', { name: 'Submit a complaint' }).click()
  const sheet = customer.page.getByRole('dialog')
  await expect(sheet.getByText(/Complaints are private/)).toBeVisible()
  await sheet.getByLabel('Branch').selectOption({ label: 'Live Branch One' })
  await sheet.getByLabel('Subject').fill(SUBJECT)
  await sheet.getByLabel('What happened?').fill('The colour was patchy at the back.')
  await sheet.getByRole('button', { name: 'Submit complaint' }).click()
  await expect(customer.page.getByRole('dialog').getByRole('heading', { name: SUBJECT })).toBeVisible()
  await expect(customer.page.getByRole('dialog').getByText('Submitted', { exact: true })).toBeVisible()
  await customer.context.close()

  const mine = await (await Api.as('customer_login')).get<{ subject: string; status: string }[]>('/portal/complaints')
  expect(mine.map((c) => c.subject)).toContain(SUBJECT)
})

test('the manager triages it: internal note, reply, assignment and resolution', async ({ browser }) => {
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/complaints')
  const row = manager.page.getByRole('listitem').filter({ hasText: SUBJECT })
  await expect(row).toContainText('Live Portal Customer')
  await row.getByRole('button', { name: 'Open' }).click()
  const sheet = manager.page.getByRole('dialog')
  await expect(sheet.getByText('The colour was patchy at the back.')).toBeVisible()

  // an internal note is the default and is clearly marked
  await sheet.getByLabel('Write a message').fill(INTERNAL)
  await sheet.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(sheet.getByText(INTERNAL)).toBeVisible()
  await expect(sheet.getByText('Internal note · never shown to the customer')).toBeVisible()

  // a reply to the customer is a separate, deliberate choice
  await sheet.getByLabel('Reply to the customer').check()
  await sheet.getByLabel('Write a message').fill(REPLY)
  await sheet.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(sheet.getByText('Visible to the customer')).toBeVisible()

  // only staff of this complaint's branch can be chosen
  await sheet.getByLabel('Assign to').selectOption({ label: 'Live Test Stylist' })
  await sheet.getByRole('button', { name: 'Assign', exact: true }).click()
  await expect(sheet.getByText('Assigned', { exact: true }).first()).toBeVisible()

  await sheet.getByRole('button', { name: 'Resolved' }).click()
  const confirm = manager.page.getByRole('dialog').last()
  await confirm.getByRole('button', { name: 'Confirm' }).click()
  await expect(confirm.getByRole('alert').or(confirm.getByText(/at least 3 characters/i))).toBeVisible() // required
  await confirm.getByLabel('Resolution (shown to the customer)').fill(RESOLUTION)
  await confirm.getByRole('button', { name: 'Confirm' }).click()
  await expect(sheet.getByText(RESOLUTION)).toBeVisible()
  await expect(sheet.getByText('Resolved', { exact: true }).first()).toBeVisible()

  const api = await Api.as('manager_a1')
  const listed = await api.get<{ items: { id: string; subject: string }[] }>('/complaints')
  const id = listed.items.find((c) => c.subject === SUBJECT)!.id
  const detail = await api.get<{ history: { to_status: string }[]; messages: { visibility: string }[] }>(
    `/complaints/${id}`,
  )
  expect(detail.history.map((h) => h.to_status)).toEqual(['SUBMITTED', 'ASSIGNED', 'RESOLVED'])
  expect(detail.messages.map((m) => m.visibility)).toEqual(['internal', 'customer'])
  await manager.context.close()
})

test('the customer sees the reply and the resolution, never the internal note, and can reopen it', async ({
  browser,
}) => {
  const customer = await signedIn(browser, 'customer_login')
  await customer.page.goto('/customer/feedback?tab=complaints')
  const row = customer.page.getByRole('listitem').filter({ hasText: SUBJECT })
  await expect(row).toContainText('Resolved')
  await row.getByRole('button', { name: 'Open' }).click()
  const sheet = customer.page.getByRole('dialog')
  await expect(sheet.getByText(REPLY)).toBeVisible()
  await expect(sheet.getByText(RESOLUTION)).toBeVisible()
  await expect(customer.page.getByText(INTERNAL)).toHaveCount(0)

  // verified against the real API as well: the internal note is not in anything the customer can fetch
  const text = JSON.stringify(await (await Api.as('customer_login')).get('/portal/complaints'))
  expect(text).not.toContain(INTERNAL)
  expect(text).toContain(REPLY)

  await sheet.getByRole('button', { name: 'Reopen this complaint' }).click()
  await customer.page.getByLabel('Why are you reopening it?').fill('Still patchy after the redo')
  await customer.page.getByRole('button', { name: 'Reopen this complaint' }).last().click()
  await expect(customer.page.getByRole('dialog').getByText('Reopened', { exact: true })).toBeVisible()
  await customer.context.close()
})

test('another branch’s manager and an unrelated role cannot reach the complaint', async ({ browser }) => {
  const other = await Api.as('manager_a2')
  const listed = await other.get<{ items: unknown[]; total: number }>('/complaints')
  expect(listed.total).toBe(0)
  const mine = await (await Api.as('customer_login')).get<{ id: string; subject: string }[]>('/portal/complaints')
  const id = mine.find((c) => c.subject === SUBJECT)!.id
  expect(await other.status(`/complaints/${id}`)).toBe(404)
  expect(await (await Api.as('stylist_login')).status('/complaints')).toBe(200) // staff list: involved ones only
  const staff = await (await Api.as('stylist_login')).get<{ total: number }>('/complaints')
  expect(staff.total).toBe(0)

  const reception = await signedIn(browser, 'reception')
  await reception.page.goto('/complaints')
  await expect(reception.page.getByRole('heading', { name: 'You do not have access to this page' })).toBeVisible()
  await reception.context.close()
})

test('the owner sets the public link; every customer is offered the same link whatever they rate', async ({
  browser,
}) => {
  const owner = await signedIn(browser, 'owner')
  await owner.page.goto('/feedback/settings')
  await expect(owner.page.getByText(/same link, whatever their rating/)).toBeVisible()
  await owner.page.getByLabel('Public review link').fill(LINK)
  await owner.page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(owner.page.getByText('Saved.')).toBeVisible()
  await owner.context.close()

  const customer = await signedIn(browser, 'customer_login')
  await customer.page.goto('/customer/feedback')
  const link = customer.page.getByRole('link', { name: /public review page/i })
  await expect(link).toHaveAttribute('href', LINK)

  // a 2-star review, then a 5-star review of another visit
  for (const stars of [2, 5]) {
    await customer.page.getByRole('button', { name: 'Rate this visit' }).first().click()
    const sheet = customer.page.getByRole('dialog')
    await sheet.getByLabel(`${stars} star(s)`).check({ force: true })
    await sheet.getByLabel('Tell us more (optional)').fill(stars === 2 ? 'Long wait and rushed' : 'Wonderful')
    await sheet.getByRole('button', { name: 'Send review' }).click()
    await expect(customer.page.getByText(stars === 2 ? 'Long wait and rushed' : 'Wonderful')).toBeVisible()
    await expect(customer.page.getByRole('link', { name: /public review page/i })).toHaveAttribute('href', LINK)
  }
  await expect(customer.page.getByText('You have no completed visits waiting for a rating.')).toBeVisible()
  const api = await Api.as('customer_login')
  const links = await Promise.all(
    [undefined, state.a1].map((branch) =>
      api.get<{ url: string }>('/portal/review-link', branch ? { branch_id: branch } : undefined),
    ),
  )
  expect(links.map((l) => l.url)).toEqual([LINK, LINK])
  await customer.context.close()
})

test('management moderates a review without changing the customer’s words, and responds', async ({ browser }) => {
  const manager = await signedIn(browser, 'manager_a1')
  await manager.page.goto('/reviews')
  const row = manager.page.getByRole('listitem').filter({ hasText: 'Long wait and rushed' })
  await expect(row).toContainText('Low rating')
  await row.getByRole('button', { name: 'Open' }).click()
  const sheet = manager.page.getByRole('dialog')
  await sheet.getByRole('button', { name: 'Hide' }).click()
  const confirm = manager.page.getByRole('dialog').last()
  await confirm.getByLabel('Reason').fill('Contains a staff name')
  await confirm.getByRole('button', { name: 'Hide' }).click()
  await expect(sheet.getByText('Hidden', { exact: true }).first()).toBeVisible()
  await expect(sheet.getByText('Long wait and rushed')).toBeVisible() // the customer's words are untouched
  await sheet.getByLabel('Your response').fill('Sorry about the wait; we are retraining the team.')
  const posted = manager.page.waitForResponse((r) => r.url().endsWith('/responses') && r.request().method() === 'POST')
  await sheet.getByRole('button', { name: 'Send response' }).click()
  const answer = await posted
  console.log('RESPONSE-POST', answer.status(), (await answer.text()).slice(0, 300))
  expect(answer.status()).toBe(201)
  await expect(sheet.getByLabel('Your response')).toHaveValue('') // the form clears only after the server accepted it
  await expect(sheet.getByText('Sorry about the wait; we are retraining the team.')).toBeVisible()
  await manager.context.close()

  const asManager = await Api.as('manager_a1')
  const reviews = await asManager.get<{ items: { feedback: string; status: string; original_feedback: string }[] }>(
    '/reviews',
  )
  expect(reviews.items.find((r) => r.feedback === 'Long wait and rushed')).toMatchObject({
    status: 'HIDDEN',
    original_feedback: 'Long wait and rushed',
  })
  expect((await (await Api.as('manager_a2')).get<{ total: number }>('/reviews')).total).toBe(0)
  const mine = await (
    await Api.as('customer_login')
  ).get<{ feedback: string; responses: { body: string }[] }[]>('/portal/reviews')
  const answered = mine.filter((r) => r.feedback === 'Long wait and rushed').flatMap((r) => r.responses)
  expect(answered.map((x) => x.body).join(' ')).toContain('retraining')
})

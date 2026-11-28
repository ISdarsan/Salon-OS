import { expect, test } from '@playwright/test'

test.setTimeout(120_000)

test('staff create a review link on a billed visit and the customer page opens it', async ({ browser }) => {
  const context = await browser.newContext()
  const page = await context.newPage()
  const session = await (await page.request.get('http://127.0.0.1:54409/dev/session?account=admin')).json()
  await context.addInitScript((v) => localStorage.setItem('sb-127-auth-token', v), JSON.stringify(session))
  await page.goto('/billing/invoices')
  // the sample data holds one billed visit: the newest Branch One invoice
  await page.getByRole('button', { name: 'D1-000006', exact: true }).click({ timeout: 20_000 })
  const sheet = page.getByRole('dialog')
  await sheet.getByRole('button', { name: 'Get review link' }).click({ timeout: 20_000 })
  const anchor = sheet.getByRole('link', { name: /\/review\// })
  await anchor.waitFor({ timeout: 15_000 })
  const link = (await anchor.innerText()).trim()
  expect(link, 'a review link was created').toContain('/review/')
  const guest = await (await browser.newContext()).newPage()
  await guest.goto(link)
  await expect(guest.getByRole('button', { name: /review|send|submit/i }).first()).toBeVisible()
  console.log('REVIEW-LINK ok')
  await context.close()
})

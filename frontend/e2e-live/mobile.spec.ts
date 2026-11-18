import { expect, test } from '@playwright/test'
import { Api, pickProduct, productIdByName, signedIn, state, stockOf } from './support'

/** A form is filled and submitted on a phone-sized viewport against the real stack (the keyboard-free touch path). */
test('a manager records goods received on a phone', async ({ browser }, testInfo) => {
  const owner = await Api.as('owner')
  const manager = await Api.as('manager_a1')
  const tube = await productIdByName(owner, 'Live Test Tube')
  const before = Number(await stockOf(manager, state.a1, tube))
  const { context, page } = await signedIn(browser, 'manager_a1')
  await page.goto('/inventory/inward')
  await pickProduct(page, 'Live Test Tube (g)')
  await page.getByLabel('Quantity', { exact: true }).fill('10')
  await page.getByRole('button', { name: 'Confirm receipt' }).scrollIntoViewIfNeeded()
  await page.getByRole('button', { name: 'Confirm receipt' }).tap()
  await expect(page.getByText(/Receipt confirmed/)).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('mobile-receipt.png'), fullPage: true })
  expect(Number(await stockOf(manager, state.a1, tube))).toBe(before + 10)
  await context.close()
})

test('a receptionist bills a product sale on a phone', async ({ browser }, testInfo) => {
  const { context, page } = await signedIn(browser, 'reception')
  await page.goto('/billing/new')
  await page.getByLabel('Search by name or phone').fill('Live Test')
  await page.getByRole('button', { name: /Live Test Customer/ }).tap()
  await page.getByRole('button', { name: 'Add a product sale' }).tap()
  await page.getByLabel('Product from the catalogue (optional)').selectOption({ label: 'Live Test Shampoo' })
  await page.getByRole('button', { name: 'Pay in full by Cash' }).tap()
  await page.screenshot({ path: testInfo.outputPath('mobile-pos.png'), fullPage: true })
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, inner: window.innerWidth }))
  expect(widths.scroll).toBeLessThanOrEqual(widths.inner + 1)
  await expect(page.getByRole('button', { name: 'Issue invoice' })).toBeEnabled()
  await context.close() // not issued: this run only proves the phone layout works
})

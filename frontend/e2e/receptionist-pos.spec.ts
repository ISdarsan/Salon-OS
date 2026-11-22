import { expect, test } from '@playwright/test'
import { BR, INVOICE_ID, VARIANT_ID, BASE, signIn, stubReceptionApi } from './support'

/**
 * The receptionist's main billing workflow in a real browser: find the customer, add a service, collect payment,
 * issue the invoice and open its PDF. The API is stubbed in the browser (see support.ts), so these tests prove the
 * browser behaviour and the exact requests the page sends, not the server.
 */
test.describe('receptionist point of sale', () => {
  test.beforeEach(async ({ page }) => {
    await signIn(page)
  })

  async function startBill(page: import('@playwright/test').Page) {
    await page.goto('/billing/new')
    await page.getByLabel('Search by name or phone').fill('te')
    await page.getByRole('button', { name: /Test Customer/ }).click()
    await page.getByRole('button', { name: 'Add Test Cut Short' }).click()
    await expect(page.getByText('Total to pay')).toBeVisible()
  }

  test('bills a customer, collects cash and issues one idempotent invoice', async ({ page }) => {
    const api = await stubReceptionApi(page)
    await startBill(page)
    await page.getByRole('button', { name: 'Pay in full by Cash' }).click()
    const issue = page.getByRole('button', { name: 'Issue invoice' })
    await expect(issue).toBeEnabled()
    await issue.click()
    await expect(page.getByRole('heading', { name: /Invoice T1-000001 issued/ })).toBeVisible()

    const issued = api.sent('POST', `${BR}/invoices`)
    expect(issued).toHaveLength(1)
    expect(issued[0]?.headers['idempotency-key']).toMatch(/^[0-9a-f]{32}$/)
    expect(issued[0]?.headers['authorization']).toBe('Bearer e2e.fake.token')
    expect(issued[0]?.body?.payments).toEqual([{ method: 'cash', amount: '1500.00' }])
    // the browser sends choices only: never prices, tax or totals
    expect(Object.keys(issued[0]?.body ?? {}).sort()).toEqual(['customer_id', 'lines', 'payments'])
    expect(issued[0]?.body?.lines).toEqual([{ variant_id: VARIANT_ID, quantity: 1 }])
  })

  test('keeps issuing disabled until the payments add up, then accepts a UPI + card split', async ({ page }) => {
    const api = await stubReceptionApi(page)
    await startBill(page)
    await page.getByRole('button', { name: 'Add payment method' }).click()
    await expect(page.getByLabel('Amount (₹)', { exact: true })).toHaveCount(1) // one click adds exactly one row
    await page.getByLabel('Amount (₹)', { exact: true }).fill('1000')
    await expect(page.getByRole('button', { name: 'Issue invoice' })).toBeDisabled()
    await expect(page.getByText(/The payments must add up to the total/)).toBeVisible()

    await page.getByRole('button', { name: 'Add payment method' }).click()
    const methods = page.getByRole('combobox')
    const amounts = page.getByLabel('Amount (₹)', { exact: true })
    await methods.nth(0).selectOption('upi')
    await methods.nth(1).selectOption('card')
    await amounts.nth(0).fill('900')
    await amounts.nth(1).fill('600')
    // keyboard path: the button is reachable and activated without a mouse
    await page.getByRole('button', { name: 'Issue invoice' }).focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: /issued/ })).toBeVisible()
    expect(api.sent('POST', `${BR}/invoices`)[0]?.body?.payments).toEqual([
      { method: 'upi', amount: '900.00' },
      { method: 'card', amount: '600.00' },
    ])
  })

  test('retries the same bill with the same idempotency key after a failure', async ({ page }) => {
    const keys: (string | undefined)[] = []
    const api = await stubReceptionApi(page)
    // routes registered later win; the first issue request fails, then the stub answers
    await page.route(`**${BR}/invoices`, async (route, request) => {
      if (request.method() === 'POST') keys.push(request.headers()['idempotency-key'])
      if (request.method() === 'POST' && keys.length === 1) {
        await route.fulfill({
          status: 503,
          headers: { 'access-control-allow-origin': '*' },
          json: { error: { code: 'unavailable', message: 'Try again', request_id: 'e2e' } },
        })
        return
      }
      await route.fallback()
    })
    await startBill(page)
    await page.getByRole('button', { name: 'Pay in full by Cash' }).click()
    await page.getByRole('button', { name: 'Issue invoice' }).click()
    await expect(page.getByRole('alert')).toBeVisible()
    await page.getByRole('button', { name: 'Issue invoice' }).click()
    await expect(page.getByRole('heading', { name: /issued/ })).toBeVisible()
    expect(keys).toHaveLength(2) // the failed attempt and the retry
    expect(keys[0]).toMatch(/^[0-9a-f]{32}$/)
    expect(keys[1]).toBe(keys[0]) // the same key, so the server cannot charge twice
    expect(api.sent('POST', `${BR}/invoices`)).toHaveLength(1)
  })

  test('opens the invoice PDF from the confirmation', async ({ page }) => {
    // Headless Chromium cannot display a PDF in a new tab, so record what the page tries to open instead.
    await page.addInitScript(() => {
      const opened: string[] = []
      ;(window as unknown as { __opened: string[] }).__opened = opened
      window.open = (url?: string | URL) => {
        opened.push(String(url))
        return null
      }
    })
    const api = await stubReceptionApi(page)
    await startBill(page)
    await page.getByRole('button', { name: 'Pay in full by Cash' }).click()
    await page.getByRole('button', { name: 'Issue invoice' }).click()
    await expect(page.getByRole('heading', { name: /issued/ })).toBeVisible()
    await page.getByRole('button', { name: 'Open PDF' }).click()
    await expect.poll(() => page.evaluate(() => (window as unknown as { __opened: string[] }).__opened.length)).toBe(1)
    const url = await page.evaluate(() => (window as unknown as { __opened: string[] }).__opened[0] as string)
    expect(url).toMatch(/^blob:/)
    // the page opened exactly the PDF bytes the server sent
    expect(await page.evaluate(async (u) => (await (await fetch(u)).text()).slice(0, 5), url)).toBe('%PDF-')
    const pdfCalls = api.sent('GET', `${BASE}/invoices/${INVOICE_ID}/pdf`)
    expect(pdfCalls).toHaveLength(1)
    expect(pdfCalls[0]?.headers['authorization']).toBe('Bearer e2e.fake.token')
  })

  test('adds a product sale and the job-card text fields without losing what was typed', async ({ page }) => {
    const api = await stubReceptionApi(page)
    await startBill(page)
    await page.getByRole('button', { name: 'Add a product sale' }).click()
    await page.getByLabel('Product', { exact: true }).fill('Test Serum')
    await page.getByLabel('Price (₹)', { exact: true }).fill('800')
    // typed one key at a time: the field must survive the bill being re-priced and the typing must not be cut short
    await page.getByText('Notes and client details (optional)').click()
    await page.getByLabel('Client feedback (optional)').pressSequentially('Very happy')
    await page.getByLabel('Client source (optional)').pressSequentially('Instagram')
    await expect(page.getByLabel('Client feedback (optional)')).toHaveValue('Very happy')
    await expect(page.getByLabel('Client source (optional)')).toHaveValue('Instagram')
    await page.getByRole('button', { name: 'Pay in full by Cash' }).click()
    await page.getByRole('button', { name: 'Issue invoice' }).click()
    await expect(page.getByRole('heading', { name: /issued/ })).toBeVisible()
    const body = api.sent('POST', `${BR}/invoices`)[0]?.body
    expect(body?.sales).toEqual([{ description: 'Test Serum', quantity: 1, unit_price: '800' }])
    expect(body?.client_feedback).toBe('Very happy')
    expect(body?.client_source).toBe('Instagram')
  })

  test('says why a branch without GST cannot bill', async ({ page }) => {
    await stubReceptionApi(page, {
      [`${BR}/billing/catalogue`]: () => ({
        is_member: false,
        card_not_valid_here: false,
        tax_configured: false,
        services: [],
      }),
    })
    await page.goto('/billing/new')
    await expect(page.getByRole('alert').filter({ hasText: 'GST is not set up for this branch' })).toBeVisible()
  })

  test('a receptionist does not see the owner-only billing pages', async ({ page }) => {
    await stubReceptionApi(page)
    await page.goto('/billing/new')
    await expect(page.getByRole('heading', { name: 'New bill' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Billing settings' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'Daily collection' })).toHaveCount(0)
  })
})

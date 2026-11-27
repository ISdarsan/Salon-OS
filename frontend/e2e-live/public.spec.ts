import { expect, request, test } from '@playwright/test'
import { Api, state } from './support'

// The public pages against the REAL local stack: real API, real PostgreSQL, real one-time-code flow (the code is read from the
// harness side channel of scripts/live_stack.py, which holds what the fake provider "sent"; nothing is stubbed in the browser).
test.describe.configure({ mode: 'serial' })

const pub = () => state as unknown as { public: Record<string, string>; codes: string }
const PHONE = '+15550100321'

async function codeFor(phone: string): Promise<string> {
  const lookup = await request.newContext()
  for (let i = 0; i < 20; i++) {
    const body = (await (await lookup.get(`${pub().codes}/otp`, { params: { phone } })).json()) as {
      code: string | null
    }
    if (body.code) return body.code
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error('no one-time code arrived')
}

function dayFromNow(days: number): string {
  const d = new Date(Date.now() + days * 86_400_000)
  return d.toISOString().slice(0, 10)
}

async function viewOf(token: string) {
  const ctx = await request.newContext({ baseURL: state.api })
  const response = await ctx.get(`/api/v1/booking-links/${token}`)
  return { status: response.status(), body: response.status() === 200 ? await response.json() : null }
}

test('a stranger books a visit: branch, service, a free time, a phone code, and gets a private manage link', async ({
  page,
}) => {
  await page.goto('/b/live-test')
  await expect(page.getByRole('heading', { name: 'Book a visit' })).toBeVisible()
  await page.getByRole('button', { name: /Live Branch One/ }).click()
  await page.getByRole('checkbox', { name: /Live Cut/ }).check()
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Date').fill(dayFromNow(9))
  const slots = page.getByRole('radiogroup', { name: 'Free start times' }).getByRole('radio')
  await expect(slots.first()).toBeVisible()
  await slots.first().click()
  await page.getByRole('button', { name: 'Next' }).click()
  await page.getByLabel('Your name').fill('Live Public Person')
  await page.getByLabel('Mobile number').fill(PHONE)
  await page.getByRole('button', { name: 'Request this booking' }).click()
  await expect(page.getByRole('alert')).toContainText('Confirm your number first.') // no code yet: refused
  await page.getByRole('button', { name: 'Send code' }).click()
  await expect(page.getByText('Code sent. Enter it below.')).toBeVisible()
  await page.getByLabel('Six-digit code').fill('000000')
  await page.getByRole('button', { name: 'Check code' }).click()
  await expect(page.getByRole('alert')).toBeVisible() // a wrong code is refused by the real server
  await page.getByLabel('Six-digit code').fill(await codeFor(PHONE))
  await page.getByRole('button', { name: 'Check code' }).click()
  await expect(page.getByText('Number confirmed.')).toBeVisible()
  await page.getByRole('button', { name: 'Request this booking' }).click()
  await expect(page.getByRole('heading', { name: 'Request received' })).toBeVisible()
  const manage = page.getByRole('link', { name: 'Manage this booking' })
  const href = (await manage.getAttribute('href')) ?? ''
  expect(href).toMatch(/^\/booking\/.+/)
  await manage.click()
  await expect(page.getByText('Waiting for the salon')).toBeVisible()
  await expect(page.getByText('Live Branch One')).toBeVisible()
  await expect(page.getByText('Live Cut')).toBeVisible()
  const token = href.replace('/booking/', '')
  expect((await viewOf(token)).body.status).toBe('PENDING')
})

test('the manage link shows the booking, takes a change request, and cancels only after a confirmation', async ({
  page,
}) => {
  await page.goto(`/booking/${pub().public.booking_change}`)
  await expect(page.getByText('Waiting for the salon')).toBeVisible()
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByRole('alert')).toContainText('Write a short message.')
  await page.getByLabel('Your message').fill('Could we move this to the afternoon?')
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('Request sent. The salon will contact you.')).toBeVisible()
  // the booking itself did not change
  expect((await viewOf(pub().public.booking_change)).body.status).toBe('PENDING')

  await page.goto(`/booking/${pub().public.booking_cancel}`)
  await page.getByRole('button', { name: 'Cancel this booking' }).click()
  await page
    .getByRole('button', { name: 'Keep it' })
    .or(page.getByRole('button', { name: 'Cancel' }).first())
    .click()
  expect((await viewOf(pub().public.booking_cancel)).body.status).toBe('PENDING') // backing out cancelled nothing
  await page.getByRole('button', { name: 'Cancel this booking' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Yes, cancel' }).click()
  await expect(page.getByText('Your booking is cancelled.')).toBeVisible()
  expect((await viewOf(pub().public.booking_cancel)).body.status).toBe('CANCELLED')
  await expect(page.getByRole('button', { name: 'Cancel this booking' })).toHaveCount(0)
})

test('a link that is not valid is explained, and nothing about any booking leaks', async ({ page }) => {
  await page.goto('/booking/not-a-real-token')
  await expect(page.getByText(/not valid|could not be loaded/i).first()).toBeVisible()
  await page.goto('/review/not-a-real-token')
  await expect(page.getByText(/not valid|could not be loaded/i).first()).toBeVisible()
  await page.goto('/b/no-such-salon')
  await expect(page.getByText(/could not be loaded|No branch/i).first()).toBeVisible()
})

test('a review link takes a rating once; a low rating opens one complaint for the salon, a high one does not', async ({
  page,
}) => {
  const owner = await Api.as('owner')
  const before = await owner.get<{ total: number }>('/complaints')

  await page.goto(`/review/${pub().public.review_high}`)
  await expect(page.getByText(/Live Branch One/)).toBeVisible()
  await page.getByRole('button', { name: 'Send review' }).click()
  await expect(page.getByRole('alert')).toContainText('Choose a rating.')
  await page.getByRole('radio', { name: '5 out of 5' }).click()
  await page.getByLabel('Tell us more (optional)').fill('Lovely cut')
  await page.getByRole('button', { name: 'Send review' }).click()
  await expect(page.getByText('Thank you for telling us.')).toBeVisible()
  await page.goto(`/review/${pub().public.review_high}`) // single use
  await expect(page.getByText(/not valid|could not be loaded/i).first()).toBeVisible()
  expect((await owner.get<{ total: number }>('/complaints')).total).toBe(before.total)

  await page.goto(`/review/${pub().public.review_low}`)
  await page.getByRole('radio', { name: '2 out of 5' }).click()
  await page.getByLabel('Tell us more (optional)').fill('Waited too long')
  await page.getByRole('button', { name: 'Send review' }).click()
  await expect(page.getByText(/sorry it fell short/)).toBeVisible()
  expect((await owner.get<{ total: number }>('/complaints')).total).toBe(before.total + 1)
})

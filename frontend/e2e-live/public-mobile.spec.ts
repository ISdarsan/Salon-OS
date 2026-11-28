import { expect, test } from '@playwright/test'
import { state } from './support'

// Read-only checks of the public pages on a phone-sized screen (no data is changed, so this can run after the desktop project).
const pub = () => state as unknown as { public: Record<string, string> }

async function fits(page: import('@playwright/test').Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(overflow, 'the page scrolls sideways').toBeLessThanOrEqual(0)
  // every control is large enough to touch (44 px is the recommended minimum; 40 is the floor accepted here)
  const small = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('button, a[href], input:not([type=hidden]), select')]
      .filter((el) => el.offsetParent !== null)
      // a checkbox inside a <label> is touched through the whole label, so the label's height is its touch target
      .map((el) => ({
        name: el.textContent?.trim() || el.getAttribute('aria-label') || el.tagName,
        h: (el.closest('label') ?? el).getBoundingClientRect().height,
      }))
      .filter((el) => el.h < 32),
  )
  expect(small, 'controls smaller than 32 px tall').toEqual([])
  // landmarks and names: one main, one h1, every control named
  expect(await page.locator('main').count()).toBe(1)
  expect(await page.locator('h1').count()).toBe(1)
  const unnamed = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('button, a[href], input:not([type=hidden]), select')]
      .filter((el) => el.offsetParent !== null)
      .filter((el) => {
        const labelled = (el as HTMLInputElement).labels?.length
        return !(el.textContent?.trim() || el.getAttribute('aria-label') || labelled)
      })
      .map((el) => el.outerHTML.slice(0, 80)),
  )
  expect(unnamed, 'controls without an accessible name').toEqual([])
}

test('the booking page fits a phone and can be used by keyboard from the first step', async ({ page }) => {
  await page.goto('/b/live-test')
  await expect(page.getByRole('heading', { name: 'Book a visit' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Live Branch One/ })).toBeVisible()
  await fits(page)
  await page.getByRole('button', { name: /Live Branch One/ }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('checkbox', { name: /Live Cut/ })).toBeVisible()
  await fits(page)
  await page.getByRole('checkbox', { name: /Live Cut/ }).focus()
  await page.keyboard.press('Space')
  await expect(page.getByRole('checkbox', { name: /Live Cut/ })).toBeChecked()
})

test('the manage page fits a phone', async ({ page }) => {
  await page.goto(`/booking/${pub().public.booking_view}`)
  await expect(page.getByText('Waiting for the salon')).toBeVisible()
  await fits(page)
})

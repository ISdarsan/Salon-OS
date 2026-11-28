import { expect, request, type APIRequestContext, type Browser, type BrowserContext, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

/** Everything the live tests need to know about the local stack (written by scripts/live_stack.py). */
export interface Person {
  email: string
  profile_id: string
  auth_user_id: string
  token: string
  role: string
}
export interface State {
  api: string
  web: string
  idp: string
  org: string
  a1: string
  a2: string
  a7: string
  stylist: string
  customer: string
  people: Record<
    | 'owner'
    | 'manager_a1'
    | 'manager_a2'
    | 'reception'
    | 'accountant'
    | 'stylist_login'
    | 'newcomer_one'
    | 'newcomer_two'
    | 'delegate_candidate'
    | 'legacy_reception'
    | 'legacy_accountant'
    | 'manager_both'
    | 'desk_staff'
    | 'manager_reports'
    | 'hr_staff'
    | 'accountant_staff'
    | 'customer_login'
    | 'hr_role',
    Person
  >
  import_file: string
}

export const state: State = JSON.parse(readFileSync(process.env.LIVE_STATE ?? '', 'utf8')) as State
export type Who = keyof State['people']

const key = () => globalThis.crypto.randomUUID().replaceAll('-', '')
export const base = `/api/v1/organizations/${state.org}`

/** A browser context already signed in as one synthetic person (the identity provider is a local stand-in). */
export async function signedIn(browser: Browser, who: Who): Promise<{ context: BrowserContext; page: Page }> {
  const person = state.people[who]
  const context = await browser.newContext({ baseURL: state.web })
  const session = {
    access_token: person.token,
    refresh_token: 'live-test-refresh',
    token_type: 'bearer',
    expires_in: 43_000,
    expires_at: Math.floor(Date.now() / 1000) + 43_000,
    user: {
      id: person.auth_user_id,
      aud: 'authenticated',
      role: 'authenticated',
      email: person.email,
      app_metadata: {},
      user_metadata: { full_name: who },
      created_at: '2026-01-01T00:00:00Z',
    },
  }
  await context.addInitScript((value) => {
    window.localStorage.setItem('sb-127-auth-token', JSON.stringify(value))
  }, session)
  return { context, page: await context.newPage() }
}

/** Direct calls to the REAL backend as a person (used for setup and for independent verification). */
export class Api {
  private constructor(private readonly ctx: APIRequestContext) {}
  static async as(who: Who): Promise<Api> {
    return new Api(
      await request.newContext({
        baseURL: state.api,
        extraHTTPHeaders: { Authorization: `Bearer ${state.people[who].token}` },
      }),
    )
  }
  async get<T = any>(path: string, params?: Record<string, string>): Promise<T> {
    const response = await this.ctx.get(base + path, { params })
    expect(response.status(), `${path}: ${await response.text()}`).toBe(200)
    return (await response.json()) as T
  }
  async status(path: string, params?: Record<string, string>): Promise<number> {
    return (await this.ctx.get(base + path, { params })).status()
  }
  async post<T = any>(path: string, data?: unknown, expect_: number | number[] = [200, 201]): Promise<T> {
    const response = await this.ctx.post(base + path, { data, headers: { 'Idempotency-Key': key() } })
    const allowed = Array.isArray(expect_) ? expect_ : [expect_]
    expect(allowed, `${path}: ${response.status()} ${await response.text()}`).toContain(response.status())
    return (await response.json().catch(() => null)) as T
  }
  async put<T = any>(path: string, data: unknown): Promise<T> {
    const response = await this.ctx.put(base + path, { data })
    expect(response.status(), `${path}: ${await response.text()}`).toBe(200)
    return (await response.json()) as T
  }
  async raw(method: 'post' | 'put', path: string, data: unknown): Promise<number> {
    const response = await this.ctx[method](base + path, { data, headers: { 'Idempotency-Key': key() } })
    return response.status()
  }
}

/** Stock of one product at one branch, read from the real backend. */
export async function stockOf(api: Api, branch: string, productId: string): Promise<string> {
  const rows = await api.get<{ items: { product_id: string; quantity: string }[] }>('/inventory/products', {
    branch_id: branch,
    limit: '200',
  })
  return rows.items.find((r) => r.product_id === productId)?.quantity ?? '0.000'
}

export async function movementsOf(api: Api, branch: string, productId: string) {
  const page = await api.get<{
    items: {
      movement_type: string
      quantity: string
      reference_type: string | null
      reversed: boolean
      reason: string | null
    }[]
  }>('/stock/movements', { branch_id: branch, product_id: productId, limit: '200' })
  return page.items
}

export async function chooseBranch(page: Page, name: string): Promise<void> {
  const trigger = page.getByRole('button', { name: /^Branch:/ })
  await trigger.waitFor({ state: 'visible', timeout: 5000 }).catch(() => undefined) // the header renders after the profile loads
  if ((await trigger.count()) === 0) return // a single-branch person has nothing to choose
  await trigger.click()
  await page.getByRole('menuitemradio', { name }).click()
  await page.keyboard.press('Escape') // a radio menu stays open after a choice; close it so it does not block the page
  await page.getByRole('menu').waitFor({ state: 'hidden' }).catch(() => undefined)
}

export async function productIdByName(api: Api, name: string): Promise<string> {
  const rows = await api.get<{ items: { product_id: string; product_name: string }[] }>('/inventory/products', {
    q: name,
    limit: '50',
  })
  const found = rows.items.find((r) => r.product_name === name)
  expect(found, `product ${name}`).toBeTruthy()
  return found?.product_id ?? ''
}

export async function pickProduct(page: Page, name: RegExp | string, index = 1): Promise<void> {
  const select = page.getByLabel(`Product ${index}`)
  await select.waitFor()
  await expect(page.getByRole('option', { name })).toBeAttached()
  await select.selectOption({
    label: typeof name === 'string' ? name : ((await page.getByRole('option', { name }).first().textContent()) ?? ''),
  })
}

/**
 * Opens the navigation for a group the way a person would: the rail flyout on a desktop or tablet, the menu drawer on a
 * phone. Links inside a closed flyout exist in the page but are hidden until their group is opened.
 */
export async function openNavGroup(page: Page, group: string): Promise<void> {
  const rail = page.getByRole('navigation', { name: /main/i })
  const menu = page.getByRole('button', { name: 'Open navigation menu' })
  // Wait for the page to show one of the two navigations before deciding which one this screen has.
  await rail.or(menu).first().waitFor({ state: 'visible' })
  const trigger = rail.getByRole('button', { name: group })
  if (await trigger.isVisible()) {
    await trigger.click()
    return
  }
  // A group with one entry is a direct link on the rail (nothing to open); a phone has no rail and uses the menu drawer.
  if (await menu.isVisible()) await menu.click()
}

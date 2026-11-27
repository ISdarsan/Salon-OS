import { expect, test } from '@playwright/test'
import { Api, openNavGroup, signedIn, state } from './support'

/**
 * Role & access management against the REAL stack (browser + FastAPI + PostgreSQL with row-level security and the S-1/0008
 * guards). Every access change is made through the screens; direct API calls only verify results independently or prove
 * that a forbidden action is refused by the server when the UI is bypassed. Synthetic people only.
 */
test.describe.configure({ mode: 'serial' })

const A1 = state.a1
const A2 = state.a2
const NEWCOMER_ONE = state.people.newcomer_one
const NEWCOMER_TWO = state.people.newcomer_two

test('the owner sees everyone, with the four-role vocabulary and retired roles marked', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await expect(page.getByRole('heading', { name: 'Users & access' })).toBeVisible()
  await expect(page.getByText('Live Manager One').first()).toBeVisible()
  await expect(
    page
      .locator('main li')
      .getByText(/Receptionist/)
      .first(),
  ).toBeVisible()
  await expect(page.getByText(/Branch admin/)).toHaveCount(0) // the role is shown as Manager
  await openNavGroup(page, 'Administration')
  await expect(page.getByRole('link', { name: 'Legacy accounts' }).first()).toBeVisible()
  await context.close()
})

test('the owner gives a signed-in person Manager access at one branch (UI), and the person then gets it', async ({
  browser,
}) => {
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await page.getByRole('button', { name: 'Add person' }).click()
  const sheet = page.getByRole('dialog')
  await sheet.getByLabel('E-mail address of the person').fill(NEWCOMER_ONE.email)
  await sheet.getByRole('button', { name: 'Find account' }).click()
  await expect(sheet.getByText('Account found')).toBeVisible()
  const options = await sheet.getByLabel('Role').locator('option').allTextContents()
  expect(options).toEqual(['Choose a role', 'Admin', 'Manager', 'Staff', 'Accountant', 'HR']) // exactly the five business roles: retired, delegation and add-on roles are never offered
  await sheet.getByLabel('Role').selectOption('branch_manager')
  await expect(sheet.getByRole('button', { name: 'Give access' })).toBeDisabled() // a branch is required
  await sheet.getByLabel('Live Branch Seven').check() // the other branches already have their one Manager
  await sheet.getByRole('button', { name: 'Give access' }).click()
  await expect(page.getByRole('heading', { name: 'Live Newcomer One' })).toBeVisible() // the person's panel opens

  // verified independently in the real backend and database
  const owner = await Api.as('owner')
  const detail = await owner.get(`/access/users/${NEWCOMER_ONE.profile_id}`)
  expect(detail.memberships).toMatchObject([{ role_key: 'branch_manager', branch_id: state.a7, status: 'active' }])
  const history = await owner.get(`/access/users/${NEWCOMER_ONE.profile_id}/history`)
  expect(history[0]).toMatchObject({
    action: 'access.granted',
    actor_profile_id: state.people.owner.profile_id,
    role_after: 'branch_manager',
  })
  const roles = await (await Api.as('newcomer_one')).status('/branches')
  expect(roles).toBe(200) // the new Manager can now work in their branch
  await context.close()
})

test('only the owner can grant Staff administration, after a confirmation, and the Manager then gets the Staff screen', async ({
  browser,
}) => {
  const manager = await Api.as('delegate_candidate')
  expect(await manager.status('/access/users')).toBe(403) // no authority before the grant
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await page.getByRole('button', { name: /Open Live Delegate Candidate/ }).click()
  await expect(page.getByText(/never lets them create Owners or Managers/)).toBeVisible()
  await page.getByRole('button', { name: 'Grant for this branch' }).click()
  const confirm = page.getByRole('alertdialog')
  await expect(confirm).toContainText(/add and change Staff logins and records in Live Branch \w+/)
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  expect(await manager.status('/access/users')).toBe(403) // cancelling changed nothing
  await page.getByRole('button', { name: 'Grant for this branch' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Grant for this branch' }).click()
  await expect(page.getByText('Delegated', { exact: true })).toBeVisible()
  expect(await manager.status('/access/users')).toBe(200)
  await context.close()
})

test('a delegated Manager adds Staff access in their own branch only, and sees no Owners or Managers', async ({
  browser,
}) => {
  const { context, page } = await signedIn(browser, 'delegate_candidate')
  await page.goto('/access')
  await expect(page.getByRole('heading', { name: 'Staff access' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Legacy accounts' })).toHaveCount(0)
  await expect(page.getByText('Live Owner')).toHaveCount(0)
  await expect(page.getByText('Live Manager One')).toHaveCount(0) // Managers are managed by Owners
  await page.getByRole('button', { name: 'Add person' }).click()
  const sheet = page.getByRole('dialog')
  await sheet.getByLabel('E-mail address of the person').fill(NEWCOMER_TWO.email)
  await sheet.getByRole('button', { name: 'Find account' }).click()
  await expect(sheet.getByText('Account found')).toBeVisible()
  expect(await sheet.getByLabel('Role').locator('option').allTextContents()).toEqual(['Choose a role', 'Staff'])
  await sheet.getByLabel('Role').selectOption('staff')
  const branches = sheet.getByRole('group', { name: 'Branches' }).getByRole('checkbox')
  await expect(branches).toHaveCount(1) // only the one branch they administer
  await expect(sheet.getByLabel('Live Branch Two')).toHaveCount(0)
  await branches.check()
  await sheet.getByRole('button', { name: 'Give access' }).click()
  await expect(page.getByRole('heading', { name: 'Live Newcomer Two' })).toBeVisible()
  const owner = await Api.as('owner')
  const given = (await owner.get(`/access/users/${NEWCOMER_TWO.profile_id}`)).memberships as { role_key: string; branch_id: string }[]
  expect(given).toHaveLength(1) // one membership, at the delegate's own branch (Live Branch Three), not at the other branches
  expect(given[0]!.role_key).toBe('staff')
  expect([A1, A2]).not.toContain(given[0]!.branch_id)
  // no delegation controls and no access history for a delegate
  await expect(page.getByText(/Access history is visible to owners only/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Grant for this branch' })).toHaveCount(0)
  await context.close()
})

test('the server refuses what the screens never offer a delegate (forced API calls against the real database)', async () => {
  const delegate = await Api.as('delegate_candidate')
  const body = (role: string, branch: string) => ({
    user_id: NEWCOMER_ONE.profile_id,
    role_key: role,
    branch_ids: [branch],
  })
  expect(await delegate.raw('post', '/access/memberships', body('branch_manager', A1))).toBe(403)
  expect(await delegate.raw('post', '/access/memberships', body('owner', A1))).toBeGreaterThanOrEqual(403)
  expect(await delegate.raw('post', '/access/memberships', body('staff', A2))).toBe(403) // another branch
  expect(
    await delegate.raw('post', '/access/memberships', {
      ...body('staff', A1),
      user_id: state.people.delegate_candidate.profile_id,
    }),
  ).toBe(403) // yourself
  expect(
    await delegate.raw('post', `/access/users/${state.people.manager_a1.profile_id}/suspend`, {}),
  ).toBeGreaterThanOrEqual(403)
  expect(
    await delegate.raw('post', '/access/delegations', { user_id: state.people.manager_a1.profile_id, branch_id: A1 }),
  ).toBe(403)
  expect(await delegate.status(`/access/users/${NEWCOMER_TWO.profile_id}/history`)).toBe(403) // access history is owner only
  const owner = await Api.as('owner')
  const manager = await owner.get(`/access/users/${state.people.manager_a1.profile_id}`)
  expect(manager.summary_status).toBe('active') // nothing happened to the Manager
})

test('a Manager without delegation has no Users & access link or screen', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'manager_a2')
  await page.goto('/access')
  await expect(page.getByRole('heading', { name: /Users & access|Staff access/ })).toHaveCount(0)
  await page.goto('/branches')
  await expect(page.getByRole('link', { name: 'Users & access' })).toHaveCount(0)
  expect(await (await Api.as('manager_a2')).status('/access/users')).toBe(403)
  await context.close()
})

test('suspending asks first, blocks the person on their next request, and can be reversed; the history records it', async ({
  browser,
}) => {
  const staff = await Api.as('newcomer_two')
  expect(await staff.status('/branches')).toBe(200)
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await page.getByRole('button', { name: /Open Live Newcomer Two/ }).click()
  await expect(page.getByText(/browser session that is already signed in is not ended/i)).toBeVisible()
  await page.getByRole('button', { name: 'Suspend all access' }).click()
  const confirm = page.getByRole('alertdialog')
  await expect(confirm).toContainText('Suspend all of Live Newcomer Two')
  await page.keyboard.press('Escape') // closes only the confirmation, not the panel
  await expect(confirm).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Live Newcomer Two' })).toBeVisible()
  expect(await staff.status('/branches')).toBe(200) // nothing changed yet
  await page.getByRole('button', { name: 'Suspend all access' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Suspend all access' }).click()
  await expect(page.getByRole('dialog').getByText('Suspended').first()).toBeVisible()
  await expect.poll(() => staff.status('/branches')).toBeGreaterThanOrEqual(403) // blocked on the next request
  await page.getByRole('button', { name: 'Reactivate all access' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Reactivate all access' }).click()
  await expect.poll(() => staff.status('/branches')).toBe(200)
  const history = await (await Api.as('owner')).get(`/access/users/${NEWCOMER_TWO.profile_id}/history`)
  expect(history.map((h: { action: string }) => h.action)).toEqual([
    'access.reactivated',
    'access.suspended',
    'access.granted',
  ])
  await context.close()
})

test('Owners are protected: nobody changes their own access and the last owner cannot be removed', async () => {
  const owner = await Api.as('owner')
  expect(await owner.raw('post', `/access/users/${state.people.owner.profile_id}/suspend`, {})).toBe(403)
  expect(
    await owner.raw('post', '/access/memberships', {
      user_id: state.people.owner.profile_id,
      role_key: 'branch_manager',
      branch_ids: [A1],
    }),
  ).toBe(403)
})

test('customers are branch-limited; an exact lookup shows only the minimum and linking needs the exact details', async () => {
  const a2 = await Api.as('manager_a2')
  const a1 = await Api.as('manager_a1')
  const created = await a2.post('/customers', { full_name: 'Live Branch Two Customer', phone: '+919000012345' }, 201)
  const ids = async (api: Api) => (await api.get('/customers', { limit: '100' })).items.map((c: { id: string }) => c.id)
  expect(await ids(a2)).toContain(created.id)
  expect(await ids(a1)).not.toContain(created.id) // the directory is branch-limited
  const lookup = await a1.post('/customers/lookup', { phone: '+919000012345' })
  expect(lookup.matches).toHaveLength(1)
  expect(Object.keys(lookup.matches[0]).sort()).toEqual(['customer_id', 'display_name', 'in_my_branches', 'phone_tail'])
  expect(lookup.matches[0]).toMatchObject({ display_name: 'Live C.', phone_tail: '345', in_my_branches: false })
  expect(await a1.raw('post', `/customers/${created.id}/associate`, { branch_id: A1, phone: '+919000099999' })).toBe(
    404,
  ) // not by id alone
  await a1.post(`/customers/${created.id}/associate`, { branch_id: A1, phone: '+919000012345' })
  expect(await ids(a1)).toContain(created.id)
  expect(await (await Api.as('accountant')).raw('post', '/customers/lookup', { phone: '+919000012345' })).toBe(403)
})

test('staff contact details follow the branch, and report views are logged', async () => {
  const owner = await Api.as('owner')
  const made = await owner.post(
    '/staff',
    { full_name: 'Live Contact Person', phone: '+919111100000', email: 'live.contact@example.test', branch_ids: [A1] },
    201,
  )
  const contact = async (who: 'owner' | 'manager_a1' | 'manager_a2' | 'accountant') => {
    const api = await Api.as(who)
    if ((await api.status(`/staff/${made.id}`)) !== 200) return 'hidden'
    return (await api.get(`/staff/${made.id}`)).phone ?? 'no contact'
  }
  expect(await contact('owner')).toBe('+919111100000')
  expect(await contact('manager_a1')).toBe('+919111100000') // their own branch
  expect(['hidden', 'no contact']).toContain(await contact('manager_a2')) // another branch
  expect(['hidden', 'no contact']).toContain(await contact('accountant'))
  const mgr = await Api.as('manager_a1')
  await mgr.get(`/branches/${A1}/billing/summary`)
  const audit = await owner.get('/audit-logs', { limit: '100' })
  expect(audit.items.some((r: { action: string }) => r.action === 'report.viewed')).toBe(true)
  expect(audit.items.some((r: { action: string }) => r.action.startsWith('access.'))).toBe(true)
  const managerStatus = await mgr.status('/audit-logs', { limit: '100' })
  if (managerStatus === 200) {
    const managerAudit = await mgr.get('/audit-logs', { limit: '100' })
    expect(managerAudit.items.filter((r: { action: string }) => r.action.startsWith('access.'))).toHaveLength(0) // owner only
  }
})

test('legacy accounts: a dry run changes nothing; one confirmed person is mapped, the old access is kept as revoked', async ({
  browser,
}) => {
  const owner = await Api.as('owner')
  const receptionId = state.people.legacy_reception.profile_id
  const accountantId = state.people.legacy_accountant.profile_id
  const before = await owner.get('/access/legacy')
  expect(before.dry_run).toBe(true)
  const ids = before.rows.map((r: { user_id: string }) => r.user_id)
  expect(ids).toEqual(expect.arrayContaining([receptionId, accountantId]))

  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access/legacy')
  await expect(page.getByText(/dry run/i)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Apply confirmed changes' })).toBeDisabled() // nothing confirmed yet
  const row = page.getByRole('listitem').filter({ hasText: state.people.legacy_reception.email })
  await expect(row).toBeVisible()
  const choose = row.getByLabel('Live Branch One') // only offered when the old access had no single branch
  if ((await choose.count()) > 0) await choose.check()
  // the diff is shown first: Staff plus add-ons, never Manager; the owner must accept what the person would gain
  await expect(row.getByText('staff + addon_billing_desk + addon_booking_desk')).toBeVisible()
  await expect(row.getByText(/Permissions lost \(0\)/)).toBeVisible()
  await row.getByLabel('I confirm this change for this person').check()
  await expect(page.getByRole('button', { name: 'Apply confirmed changes' })).toBeDisabled() // not accepted yet
  await row.getByLabel('I accept the permissions this person would gain').check()
  // the legacy Accountant is shown but never offered for conversion
  const accountantRow = page.getByRole('listitem').filter({ hasText: state.people.legacy_accountant.email })
  await expect(accountantRow.getByText(/Never converted/)).toBeVisible()
  await expect(accountantRow.getByLabel('I confirm this change for this person')).toHaveCount(0)
  await page.getByRole('button', { name: 'Apply confirmed changes' }).click()
  await expect(page.getByText(/Legacy access revoked/)).toBeVisible()

  // nothing was deleted: the old access is still there, now revoked; the accountant was never touched
  const reception = await owner.get(`/access/users/${receptionId}`)
  const roles = reception.memberships.map((m: { role_key: string; status: string }) => `${m.role_key}:${m.status}`)
  expect(roles).toContain('receptionist:revoked')
  expect(roles).toEqual(
    expect.arrayContaining(['staff:active', 'addon_billing_desk:active', 'addon_booking_desk:active']),
  )
  expect(roles.some((r: string) => r.startsWith('branch_manager'))).toBe(false)
  const accountant = await owner.get(`/access/users/${accountantId}`)
  expect(accountant.memberships.map((m: { role_key: string; status: string }) => `${m.role_key}:${m.status}`)).toEqual([
    'accountant:active',
  ])
  await context.close()
})

test('a Manager of two branches switches between them and "All my branches"; a one-branch Manager has nothing to switch', async ({
  browser,
}) => {
  const both = await Api.as('manager_both')
  const branches = await both.get('/branches')
  expect(branches.items.map((b: { name: string }) => b.name).sort()).toEqual(['Live Branch Five', 'Live Branch Six'])
  const six = branches.items.find((b: { name: string }) => b.name === 'Live Branch Six').id as string
  const one = await Api.as('manager_a1')
  expect((await one.get('/branches')).items.map((b: { name: string }) => b.name)).toEqual(['Live Branch One'])
  // the combined view never reaches a branch the person does not hold: forced calls for another manager's branch are refused
  expect(await one.status(`/branches/${six}/billing/summary`)).toBeGreaterThanOrEqual(403)
  expect(await both.status(`/branches/${six}/billing/summary`)).toBe(200)

  const { context, page } = await signedIn(browser, 'manager_both')
  await page.goto('/branches')
  const switcher = page.getByRole('button', { name: /^Branch:/ })
  await expect(switcher).toBeVisible()
  await switcher.click()
  const menu = page.getByRole('menu')
  await expect(menu.getByRole('menuitemradio')).toHaveText(['All my branches', 'Live Branch Five', 'Live Branch Six'])
  await menu.getByRole('menuitemradio', { name: 'Live Branch Six' }).click()
  await expect(page.getByRole('button', { name: 'Branch: Live Branch Six' })).toBeVisible()
  // a radio menu stays open after a choice, so the next choice is made in the same menu
  await page.getByRole('menuitemradio', { name: 'All my branches' }).click()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: 'Branch: All my branches' })).toBeVisible()
  // without delegation a multi-branch Manager still has no user management
  expect(await both.status('/access/users')).toBe(403)
  await page.goto('/access')
  await expect(page.getByRole('heading', { name: /Users & access|Staff access/ })).toHaveCount(0)
  await context.close()

  const single = await signedIn(browser, 'manager_a1')
  await single.page.goto('/branches')
  await expect(single.page.getByLabel('Current branch')).toContainText('Live Branch One')
  await expect(single.page.getByRole('button', { name: /^Branch:/ })).toHaveCount(0)
  await single.context.close()
})

test('the confirmation is a labelled alert dialog that works from the keyboard alone', async ({ browser }) => {
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await page.getByRole('button', { name: /Open Live Newcomer One/ }).focus()
  await page.keyboard.press('Enter') // open the person's panel by keyboard
  await expect(page.getByRole('heading', { name: 'Live Newcomer One' })).toBeVisible()
  const suspend = page.getByRole('button', { name: 'Suspend all access' })
  await suspend.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('alertdialog', { name: 'Suspend access?' }) // named by its title
  await expect(dialog).toBeVisible()
  await expect(dialog).toHaveAttribute('aria-modal', 'true')
  await expect(dialog).toHaveAccessibleDescription(/Suspend all of Live Newcomer One/) // described by its body
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused() // safest choice has focus
  await page.keyboard.press('Escape') // closes only the confirmation
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Live Newcomer One' })).toBeVisible()
  const owner = await Api.as('owner')
  expect((await owner.get(`/access/users/${NEWCOMER_ONE.profile_id}`)).summary_status).toBe('active')
  // again: Tab from Cancel to the confirming button, Enter confirms
  await suspend.focus()
  await page.keyboard.press('Enter')
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(dialog.getByRole('button', { name: 'Suspend all access' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect
    .poll(async () => (await owner.get(`/access/users/${NEWCOMER_ONE.profile_id}`)).summary_status)
    .toBe('suspended')
  // reverse it, again by keyboard, so the stack is left as found
  const reactivate = page.getByRole('button', { name: 'Reactivate all access' })
  await reactivate.focus()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect
    .poll(async () => (await owner.get(`/access/users/${NEWCOMER_ONE.profile_id}`)).summary_status)
    .toBe('active')
  await context.close()
})

test('too many exact lookups in a short time are refused (enumeration protection)', async () => {
  const manager = await Api.as('manager_a1')
  let refused = 0
  for (let i = 0; i < 25; i += 1) {
    refused +=
      (await manager.raw('post', '/customers/lookup', { phone: `+9190000${String(i).padStart(5, '0')}` })) === 429
        ? 1
        : 0
  }
  expect(refused).toBeGreaterThan(0)
})

test('suspending, reactivating and revoking only the Manager access moves the delegation with it', async ({
  browser,
}) => {
  const delegate = await Api.as('delegate_candidate')
  const owner = await Api.as('owner')
  const person = state.people.delegate_candidate
  expect(await delegate.status('/access/users')).toBe(200) // delegated since the earlier test
  const { context, page } = await signedIn(browser, 'owner')
  await page.goto('/access')
  await page.getByRole('button', { name: /Open Live Delegate Candidate/ }).click()
  const access = page.getByRole('region', { name: 'Access' })
  const manager = access.getByRole('listitem').filter({ hasText: /^Manager/ })
  const delegation = access.getByRole('listitem').filter({ hasText: /^Staff administration/ })
  await expect(delegation).toContainText('Active')

  // suspend ONLY the Manager membership (not the whole person)
  await manager.getByRole('button', { name: 'Suspend', exact: true }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Suspend', exact: true }).click()
  await expect(manager).toContainText('Suspended')
  await expect(delegation).toContainText('Suspended') // moved with its parent, in the same transaction
  await expect(delegation.getByRole('button', { name: 'Reactivate' })).toHaveCount(0) // not switchable on its own
  await expect.poll(() => delegate.status('/access/users')).toBe(403) // the very next direct call is refused
  expect(
    await delegate.raw('post', '/access/memberships', {
      user_id: state.people.newcomer_two.profile_id,
      role_key: 'staff',
      branch_ids: [A1],
    }),
  ).toBe(403)

  // reactivate the Manager membership: the delegation the parent suspended returns
  await manager.getByRole('button', { name: 'Reactivate', exact: true }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Reactivate', exact: true }).click()
  await expect(delegation).toContainText('Active')
  await expect.poll(() => delegate.status('/access/users')).toBe(200)

  // revoke the Manager membership: the delegation ends for good
  await manager.getByRole('button', { name: 'Revoke', exact: true }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Revoke', exact: true }).click()
  await expect(manager).toContainText('Revoked')
  await expect(delegation).toContainText('Revoked')
  await expect.poll(() => delegate.status('/access/users')).toBe(403)
  const detail = await owner.get(`/access/users/${person.profile_id}`)
  expect(detail.memberships.map((m: { status: string }) => m.status)).toEqual(['revoked', 'revoked'])
  const history = await owner.get(`/access/users/${person.profile_id}/history`)
  const actions = history.map((h: { action: string }) => h.action)
  expect(actions.filter((a: string) => a === 'access.suspended')).toHaveLength(2) // Manager + delegation
  expect(actions.filter((a: string) => a === 'access.revoked')).toHaveLength(2)
  expect(actions.filter((a: string) => a === 'access.reactivated')).toHaveLength(2)
  await context.close()
})

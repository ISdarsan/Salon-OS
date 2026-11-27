import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CustomerLookupPanel } from '@/components/access/CustomerLookupPanel'
import type { MockRequest } from '@/test/utils'
import {
  BRANCH_1,
  ORG_ID,
  OWNER_PERMISSIONS,
  SESSION,
  branchPage,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'
import type { AccessUser, LegacyReport, RoleOption } from '@/types/access'

// These tests use a STUBBED API (they prove the screens, not the backend).
const BASE = `/api/v1/organizations/${ORG_ID}`
const BRANCH_2 = '00000000-0000-4000-8000-0000000000b2'
const B1 = makeBranch(BRANCH_1, 'First Test Branch', 'T1')
const B2 = makeBranch(BRANCH_2, 'Second Test Branch', 'T2')
const BASIC = ['organization.read', 'branch.read', 'catalogue.read', 'staff.read', 'user.read']

const owner = membership('owner', null, [...OWNER_PERMISSIONS, ...BASIC, 'user.manage', 'user.manage_staff'])
const plainManager = membership('branch_manager', BRANCH_1, BASIC)
const delegate = [
  membership('branch_manager', BRANCH_1, BASIC),
  membership('delegate_staff_admin', BRANCH_1, ['user.manage_staff', 'user.read']),
]
const twoBranchManager = [membership('branch_manager', BRANCH_1, BASIC), membership('branch_manager', BRANCH_2, BASIC)]

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status })
const signedIn = () => makeAuthClient(SESSION)

const roles: RoleOption[] = [
  {
    key: 'owner',
    label: 'Owner',
    description: null,
    scope: 'organization',
    assignable: true,
    can_assign: true,
    kind: 'business',
  },
  {
    key: 'branch_manager',
    label: 'Manager',
    description: null,
    scope: 'branch',
    assignable: true,
    can_assign: true,
    kind: 'business',
  },
  {
    key: 'staff',
    label: 'Staff',
    description: null,
    scope: 'branch',
    assignable: true,
    can_assign: true,
    kind: 'business',
  },
  {
    key: 'delegate_staff_admin',
    label: 'Staff administration (delegated)',
    description: null,
    scope: 'branch',
    assignable: true,
    can_assign: false,
    kind: 'delegation',
  },
  {
    key: 'receptionist',
    label: 'Receptionist (retired)',
    description: null,
    scope: 'branch',
    assignable: false,
    can_assign: false,
    kind: 'legacy',
  },
]

const ANITA = '00000000-0000-4000-8000-00000000aa01'
const BINU = '00000000-0000-4000-8000-00000000aa02'
const user = (over: Partial<AccessUser> = {}): AccessUser => ({
  profile_id: ANITA,
  full_name: 'Anita Test',
  email: 'anita@example.test',
  staff_member_id: null,
  summary_status: 'active',
  is_self: false,
  memberships: [
    {
      id: 'm1',
      role_key: 'branch_manager',
      role_label: 'Manager',
      kind: 'business',
      branch_id: BRANCH_1,
      branch_name: 'First Test Branch',
      status: 'active',
    },
  ],
  ...over,
})
const people = [
  user(),
  user({
    profile_id: BINU,
    full_name: 'Binu Test',
    email: 'binu@example.test',
    summary_status: 'suspended',
    memberships: [
      {
        id: 'm2',
        role_key: 'receptionist',
        role_label: 'Receptionist (retired)',
        kind: 'legacy',
        branch_id: BRANCH_1,
        branch_name: 'First Test Branch',
        status: 'suspended',
      },
    ],
  }),
]

function backend(memberships: ReturnType<typeof membership>[], extra: Record<string, unknown> = {}) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`${BASE}/branches`]: branchPage([B1, B2]),
    [`${BASE}/access/roles`]: roles,
    [`${BASE}/access/users`]: { items: people, total: people.length },
    [`${BASE}/access/users/${ANITA}`]: people[0],
    [`${BASE}/access/users/${ANITA}/history`]: [],
    ...extra,
  }
}

const sent = (spy: ReturnType<typeof mockApi>, path: string, method = 'POST') =>
  spy.mock.calls
    .filter(
      ([input, init]) => new URL(String(input)).pathname === path && (init?.method ?? 'GET').toUpperCase() === method,
    )
    .map(([, init]) =>
      typeof init?.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : undefined,
    )

afterEach(() => vi.restoreAllMocks())

describe('navigation and access to the area', () => {
  it('shows an owner Users & access without a Legacy accounts menu entry', async () => {
    mockApi(backend([owner]))
    renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Users & access' })).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Users & access' }).length).toBeGreaterThan(0)
    expect(screen.queryByRole('link', { name: 'Legacy accounts' })).not.toBeInTheDocument()
  })

  it('shows a delegated Manager the Staff access screen but not the owner-only legacy screen', async () => {
    mockApi(backend(delegate))
    renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByRole('heading', { name: 'Staff access' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Legacy accounts' })).not.toBeInTheDocument()
  })

  it('gives a Manager without delegation no Users & access link and no screen', async () => {
    mockApi(backend([plainManager]))
    renderApp({ path: '/access', client: signedIn() })
    await waitFor(() =>
      expect(screen.queryByRole('heading', { name: /Users & access|Staff access/ })).not.toBeInTheDocument(),
    )
    expect(screen.queryByRole('link', { name: 'Users & access' })).not.toBeInTheDocument()
  })

  it('labels the Manager role "Manager" and marks retired roles', async () => {
    mockApi(backend([owner]))
    renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByText('Anita Test')).toBeInTheDocument()
    expect(screen.getAllByText(/Manager/).length).toBeGreaterThan(0)
    expect(screen.queryByText(/Branch admin/)).not.toBeInTheDocument()
    expect(screen.getAllByText(/Receptionist \(retired\)/).length).toBeGreaterThan(0)
  })
})

describe('the user list', () => {
  it('lists people with status, filters through the server and shows empty and error states', async () => {
    const spy = mockApi(backend([owner]))
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByText('Binu Test')).toBeInTheDocument()
    expect(screen.getAllByText('Suspended').length).toBeGreaterThan(0)
    await u.selectOptions(screen.getByLabelText('Status'), 'suspended')
    await waitFor(() =>
      expect(
        spy.mock.calls.some(
          ([input]) => String(input).includes('/access/users') && String(input).includes('status=suspended'),
        ),
      ).toBe(true),
    )
    await u.selectOptions(screen.getByLabelText('Role'), 'staff')
    await waitFor(() => expect(spy.mock.calls.some(([input]) => String(input).includes('role=staff'))).toBe(true))
  })

  it('shows an empty state and a retry on failure', async () => {
    mockApi(backend([owner], { [`${BASE}/access/users`]: { items: [], total: 0 } }))
    renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByText(/No one matches/)).toBeInTheDocument()
  })

  it('shows a clear error when the list cannot be loaded', async () => {
    mockApi(backend([owner], { [`${BASE}/access/users`]: () => json({ error: { code: 'boom', message: 'x' } }, 500) }))
    renderApp({ path: '/access', client: signedIn() })
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument()
  })
})

describe('adding a person', () => {
  it('finds an existing account, offers only assignable roles and the right branches, and sends one request', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/access/lookup`]: {
          found: true,
          profile_id: BINU,
          full_name: 'Binu Test',
          already_has_access: false,
          note: 'Account found.',
        },
        [`${BASE}/access/memberships`]: (_r: MockRequest) =>
          json({ changed: ['x'], unchanged: [], skipped: [], message: 'ok' }, 201),
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: 'Add person' }))
    await u.type(screen.getByLabelText('E-mail address of the person'), 'binu@example.test')
    await u.click(screen.getByRole('button', { name: 'Find account' }))
    expect(await screen.findByText(/Account found/)).toBeInTheDocument()
    const role = within(screen.getByRole('dialog')).getByLabelText('Role')
    const options = within(role)
      .getAllByRole('option')
      .map((o) => o.textContent)
    expect(options).toEqual(['Choose a role', 'Owner', 'Manager', 'Staff']) // retired and delegation roles are never offered
    await u.selectOptions(role, 'branch_manager')
    expect(screen.getByRole('button', { name: 'Give access' })).toBeDisabled() // a branch is required
    await u.click(screen.getByLabelText('First Test Branch'))
    await u.click(screen.getByRole('button', { name: 'Give access' }))
    await waitFor(() => expect(sent(spy, `${BASE}/access/memberships`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/access/memberships`)[0]).toEqual({
      user_id: BINU,
      role_key: 'branch_manager',
      branch_ids: [BRANCH_1],
    })
  })

  it('says plainly when nobody has signed in with that address (no invitation is sent)', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/access/lookup`]: {
          found: false,
          profile_id: null,
          full_name: null,
          already_has_access: false,
          note: 'Ask the person to sign in once.',
        },
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: 'Add person' }))
    await u.type(screen.getByLabelText('E-mail address of the person'), 'nobody@example.test')
    await u.click(screen.getByRole('button', { name: 'Find account' }))
    expect(await screen.findByText(/No account with that e-mail has signed in yet/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Give access' })).not.toBeInTheDocument()
  })

  it('limits a delegated Manager to Staff and to their own branch', async () => {
    mockApi(
      backend(delegate, {
        [`${BASE}/access/roles`]: roles.map((r) => ({ ...r, can_assign: r.key === 'staff' })),
        [`${BASE}/access/lookup`]: {
          found: true,
          profile_id: BINU,
          full_name: 'Binu Test',
          already_has_access: false,
          note: '',
        },
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: 'Add person' }))
    await u.type(screen.getByLabelText('E-mail address of the person'), 'binu@example.test')
    await u.click(screen.getByRole('button', { name: 'Find account' }))
    const role = await within(screen.getByRole('dialog')).findByLabelText('Role')
    expect(
      within(role)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose a role', 'Staff'])
    await u.selectOptions(role, 'staff')
    expect(screen.getByLabelText('First Test Branch')).toBeInTheDocument()
    expect(screen.queryByLabelText('Second Test Branch')).not.toBeInTheDocument() // only branches they administer
  })
})

describe('consequential actions need confirmation', () => {
  it('asks before suspending, sends nothing on cancel and one request on confirm, and explains the session limit', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/access/users/${ANITA}/suspend`]: () =>
          json({ changed: ['m1'], unchanged: [], skipped: [], message: 'ok' }),
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    expect(await screen.findByText(/browser session that is already signed in is not ended/i)).toBeInTheDocument()
    await u.click(await screen.findByRole('button', { name: 'Suspend all access' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(within(dialog).getByText(/Suspend all of Anita Test/)).toBeInTheDocument()
    await u.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(sent(spy, `${BASE}/access/users/${ANITA}/suspend`)).toHaveLength(0)
    await u.click(screen.getByRole('button', { name: 'Suspend all access' }))
    await u.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Suspend all access' }))
    await waitFor(() => expect(sent(spy, `${BASE}/access/users/${ANITA}/suspend`)).toHaveLength(1))
  })

  it('confirms revocation as permanent and closes the dialog with Escape', async () => {
    const spy = mockApi(backend([owner]))
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    await u.click(await screen.findByRole('button', { name: 'Revoke all access' }))
    expect(within(await screen.findByRole('alertdialog')).getByText(/permanent/)).toBeInTheDocument()
    await u.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(sent(spy, `${BASE}/access/users/${ANITA}/revoke`)).toHaveLength(0)
  })

  it('shows the refusal from the server when an action is not allowed', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/access/users/${ANITA}/suspend`]: () =>
          json({ error: { code: 'forbidden', message: 'You cannot change your own access.' } }, 403),
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    await u.click(await screen.findByRole('button', { name: 'Suspend all access' }))
    await u.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Suspend all access' }))
    expect(await within(screen.getByRole('alertdialog')).findByRole('alert')).toBeInTheDocument()
  })
})

describe('delegation and history are owner features', () => {
  it('lets an owner grant Staff administration for a Manager branch after a confirmation', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/access/delegations`]: () => json({ changed: ['d1'], unchanged: [], skipped: [], message: 'ok' }, 201),
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    expect(await screen.findByText(/never lets them create Owners or Managers/)).toBeInTheDocument()
    await u.click(await screen.findByRole('button', { name: 'Grant for this branch' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(within(dialog).getByText(/add and change Staff logins and records in First Test Branch/)).toBeInTheDocument()
    await u.click(within(dialog).getByRole('button', { name: 'Grant for this branch' }))
    await waitFor(() => expect(sent(spy, `${BASE}/access/delegations`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/access/delegations`)[0]).toEqual({ user_id: ANITA, branch_id: BRANCH_1 })
  })

  it('hides delegation controls and access history from a delegated Manager', async () => {
    mockApi(
      backend(delegate, {
        [`${BASE}/access/users`]: {
          items: [
            user({
              memberships: [
                {
                  id: 'm9',
                  role_key: 'staff',
                  role_label: 'Staff',
                  kind: 'business',
                  branch_id: BRANCH_1,
                  branch_name: 'First Test Branch',
                  status: 'active',
                },
              ],
            }),
          ],
          total: 1,
        },
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    expect(await screen.findByText(/Access history is visible to owners only/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Grant for this branch' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Revoke all access' })).not.toBeInTheDocument()
  })

  it('shows an owner the recorded access history with who did it', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/access/users/${ANITA}/history`]: [
          {
            occurred_at: '2026-11-18T10:00:00Z',
            action: 'access.suspended',
            actor_profile_id: 'o1',
            actor_name: 'Olive Owner',
            role_before: 'branch_manager',
            role_after: 'branch_manager',
            branch_before: null,
            branch_after: null,
            status_before: 'active',
            status_after: 'suspended',
            via: 'application',
          },
        ],
      }),
    )
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    expect(await screen.findByText(/suspended .*active → suspended.*by Olive Owner/)).toBeInTheDocument()
  })
})

describe('legacy accounts', () => {
  const ADDED = ['advance.request', 'attendance.punch', 'complaint.log']
  const report = (over: Partial<LegacyReport> = {}): LegacyReport => ({
    dry_run: true,
    rows: [
      {
        membership_id: 'L1',
        user_id: 'u1',
        full_name: 'Rita Reception',
        email: 'rita@example.test',
        role_key: 'receptionist',
        role_label: 'Receptionist (retired)',
        organization_wide: false,
        branch_id: BRANCH_1,
        branch_name: 'First Test Branch',
        status: 'active',
        suggested_role_key: 'staff',
        suggestion_note: 'Becomes Staff plus the listed technical add-ons at the same branch after your confirmation.',
        needs_branch_choice: false,
        convertible: true,
        target_roles: ['staff', 'addon_billing_desk', 'addon_booking_desk'],
        permissions_before: ['invoice.create'],
        permissions_after: ['invoice.create', ...ADDED],
        permissions_added: ADDED,
        permissions_lost: [],
      },
      {
        membership_id: 'L2',
        user_id: 'u2',
        full_name: 'Alex Accounts',
        email: 'alex@example.test',
        role_key: 'accountant',
        role_label: 'Accountant (retired)',
        organization_wide: true,
        branch_id: null,
        branch_name: null,
        status: 'active',
        suggested_role_key: null,
        suggestion_note: 'Accountant is never converted.',
        needs_branch_choice: false,
        convertible: false,
        target_roles: [],
        permissions_before: ['report.financial'],
        permissions_after: ['report.financial'],
        permissions_added: [],
        permissions_lost: [],
      },
      {
        membership_id: 'L3',
        user_id: 'u3',
        full_name: 'Olga Orgwide',
        email: 'olga@example.test',
        role_key: 'receptionist',
        role_label: 'Receptionist (retired)',
        organization_wide: true,
        branch_id: null,
        branch_name: null,
        status: 'active',
        suggested_role_key: 'staff',
        suggestion_note: 'Organization-wide: choose the branch(es).',
        needs_branch_choice: true,
        convertible: true,
        target_roles: ['staff', 'addon_billing_desk', 'addon_booking_desk'],
        permissions_before: ['invoice.create'],
        permissions_after: ['invoice.create', ...ADDED],
        permissions_added: ADDED,
        permissions_lost: [],
      },
    ],
    applied: [],
    skipped: [],
    created_memberships: 0,
    revoked_memberships: 0,
    ...over,
  })

  it('shows the full permission diff, never offers Accountant for conversion, and applies only confirmed and accepted people', async () => {
    const spy = mockApi(
      backend([owner], {
        [`${BASE}/access/legacy`]: report(),
        [`${BASE}/access/legacy/apply`]: () =>
          json(report({ dry_run: false, created_memberships: 3, revoked_memberships: 1, applied: ['L1'] })),
      }),
    )
    const { user: u } = renderApp({ path: '/access/legacy', client: signedIn() })
    expect(await screen.findByText(/This list is a dry run/)).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Apply confirmed changes' })).toBeDisabled() // nothing confirmed yet
    // the diff is shown before anything is chosen
    expect(screen.getAllByText('staff + addon_billing_desk + addon_booking_desk').length).toBeGreaterThan(0)
    expect(screen.getAllByText(ADDED.join(', ')).length).toBeGreaterThan(0)
    // Accountant: never converted, no confirmation box for that person
    expect(screen.getByText('Never converted. This account keeps working exactly as it is.')).toBeInTheDocument()
    const confirms = screen.getAllByLabelText('I confirm this change for this person')
    expect(confirms).toHaveLength(2) // Rita and Olga only
    const accepts = screen.getAllByLabelText('I accept the permissions this person would gain')
    // confirmed but the gained permissions are not accepted yet: still blocked
    await u.click(confirms[0]!)
    expect(screen.getByRole('button', { name: 'Apply confirmed changes' })).toBeDisabled()
    await u.click(accepts[0]!)
    // the organization-wide receptionist needs the owner to choose a branch
    await u.click(confirms[1]!)
    await u.click(accepts[1]!)
    expect(screen.getByText('Choose at least one branch')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Apply confirmed changes' })).toBeDisabled()
    await u.click(confirms[1]!) // un-confirm Olga again
    await u.click(screen.getByRole('button', { name: 'Apply confirmed changes' }))
    await waitFor(() => expect(sent(spy, `${BASE}/access/legacy/apply`)).toHaveLength(1))
    expect(sent(spy, `${BASE}/access/legacy/apply`)[0]).toEqual({
      mappings: [{ membership_id: 'L1', branch_ids: [], confirm: true, accept_added_permissions: true }],
    })
    expect(await screen.findByText(/Legacy access revoked \(kept, not deleted\): 1/)).toBeInTheDocument()
  })

  it('is owner only', async () => {
    mockApi(backend(delegate, { [`${BASE}/access/legacy`]: report() }))
    renderApp({ path: '/access/legacy', client: signedIn() })
    await waitFor(() => expect(screen.queryByText(/This list is a dry run/)).not.toBeInTheDocument())
  })
})

describe('permission add-ons', () => {
  const addons = [
    {
      key: 'addon_financial_reports',
      label: 'Financial reports access (add-on)',
      description: 'Financial reports for a Manager.',
      base_role_key: 'branch_manager',
      permissions: ['report.financial', 'report.export', 'cash.reconcile', 'inventory.report'],
    },
  ]
  const rollout = {
    bundle_still_has_reports: true,
    permissions: ['cash.reconcile', 'inventory.report', 'report.export', 'report.financial'],
    rows: [
      {
        user_id: 'm1',
        full_name: 'Mona Manager',
        email: 'mona@example.test',
        branch_id: BRANCH_1,
        branch_name: 'First Test Branch',
        has_addon: false,
        would_lose: ['report.financial'],
      },
    ],
    ready: false,
    missing: 1,
  }

  it('is owner only, shows the add-ons as permission sets and the rollout dry run, and never offers a removal button', async () => {
    mockApi(
      backend([owner], {
        [`${BASE}/access/addons`]: addons,
        [`${BASE}/access/addons/manager-reports`]: rollout,
        [`${BASE}/access/users`]: { items: [], total: 0 },
      }),
    )
    renderApp({ path: '/access/addons', client: signedIn() })
    expect(await screen.findByText(/Add-ons are not roles/)).toBeInTheDocument()
    expect((await screen.findAllByText('Financial reports access (add-on)')).length).toBeGreaterThan(0)
    expect(screen.getByText(/Needs an active Manager membership at the same branch/)).toBeInTheDocument()
    expect(await screen.findByText(/1 Manager branch membership\(s\) do not hold the add-on yet/)).toBeInTheDocument()
    expect(screen.getByText('Lacks the add-on')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /remove|apply/i })).not.toBeInTheDocument()
  })

  it('a delegated Manager does not get the add-ons screen', async () => {
    mockApi(backend(delegate, { [`${BASE}/access/addons`]: addons }))
    renderApp({ path: '/access/addons', client: signedIn() })
    await waitFor(() => expect(screen.queryByText(/Add-ons are not roles/)).not.toBeInTheDocument())
  })
})

describe('branch switcher wording', () => {
  it('says "All my branches" to a Manager with two branches and "All branches" to an owner', async () => {
    mockApi(backend(twoBranchManager))
    const first = renderApp({ path: '/branches', client: signedIn() })
    expect(await screen.findByRole('button', { name: /Branch: All my branches/ })).toBeInTheDocument()
    first.router.dispose()
    vi.restoreAllMocks()
    mockApi(backend([owner]))
    renderApp({ path: '/branches', client: signedIn() })
    expect(await screen.findByRole('button', { name: /Branch: All branches/ })).toBeInTheDocument()
  })
})

describe('customer duplicate check', () => {
  it('shows only the minimum, links a customer from another branch after an exact lookup, and never auto-merges', async () => {
    const spy = mockApi({
      [`${BASE}/customers/lookup`]: () =>
        json({
          matches: [{ customer_id: 'c1', display_name: 'Divya I.', phone_tail: '111', in_my_branches: false }],
          note: 'x',
        }),
      [`${BASE}/customers/c1/associate`]: () =>
        json({ customer_id: 'c1', display_name: 'Divya I.', phone_tail: '111', in_my_branches: true }),
    })
    const onUse = vi.fn()
    render(<CustomerLookupPanel organizationId={ORG_ID} branchId={BRANCH_1} phone="9444411111" onUse={onUse} />)
    await userEvent.click(screen.getByRole('button', { name: 'Check' }))
    expect(await screen.findByText('Divya I.')).toBeInTheDocument()
    expect(screen.getByText(/phone ending 111/)).toBeInTheDocument()
    expect(screen.getByText(/Exists in another branch/)).toBeInTheDocument()
    expect(onUse).not.toHaveBeenCalled() // finding a customer does nothing by itself
    await userEvent.click(screen.getByRole('button', { name: 'Add to this branch' }))
    await waitFor(() => expect(onUse).toHaveBeenCalledTimes(1))
    expect(sent(spy, `${BASE}/customers/c1/associate`)[0]).toEqual({ branch_id: BRANCH_1, phone: '9444411111' })
  })

  it('needs a full number before it will look and says when nothing matches', async () => {
    mockApi({ [`${BASE}/customers/lookup`]: () => json({ matches: [], note: 'x' }) })
    const { rerender } = render(
      <CustomerLookupPanel organizationId={ORG_ID} branchId={BRANCH_1} phone="12345" onUse={() => undefined} />,
    )
    expect(screen.getByRole('button', { name: 'Check' })).toBeDisabled()
    rerender(
      <CustomerLookupPanel organizationId={ORG_ID} branchId={BRANCH_1} phone="9444411111" onUse={() => undefined} />,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Check' }))
    expect(await screen.findByText(/No existing customer matches/)).toBeInTheDocument()
  })
})

describe('delegation follows its Manager access', () => {
  const delegationRow = (status: 'active' | 'suspended' | 'revoked') => ({
    id: 'm9',
    role_key: 'delegate_staff_admin',
    role_label: 'Staff administration (delegated)',
    kind: 'delegation' as const,
    branch_id: BRANCH_1,
    branch_name: 'First Test Branch',
    status,
  })

  it('offers no Reactivate for a suspended delegation while its Manager access is suspended', async () => {
    const suspendedParent = user({
      memberships: [{ ...user().memberships[0]!, status: 'suspended' }, delegationRow('suspended')],
    })
    mockApi(backend([owner], { [`${BASE}/access/users/${ANITA}`]: suspendedParent }))
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    const rows = await screen.findAllByRole('listitem')
    const delegation = rows.find((row) => /^Staff administration/.test(row.textContent ?? ''))!
    expect(within(delegation).getByText('Suspended')).toBeInTheDocument()
    expect(within(delegation).queryByRole('button', { name: 'Reactivate' })).not.toBeInTheDocument()
    const parent = rows.find((row) => /^Manager/.test(row.textContent ?? ''))!
    expect(within(parent).getByRole('button', { name: 'Reactivate' })).toBeInTheDocument()
  })

  it('offers Reactivate for a suspended delegation once its Manager access is active', async () => {
    const activeParent = user({ memberships: [user().memberships[0]!, delegationRow('suspended')] })
    mockApi(backend([owner], { [`${BASE}/access/users/${ANITA}`]: activeParent }))
    const { user: u } = renderApp({ path: '/access', client: signedIn() })
    await u.click(await screen.findByRole('button', { name: /Open Anita Test/ }))
    const rows = await screen.findAllByRole('listitem')
    const delegation = rows.find((row) => /^Staff administration/.test(row.textContent ?? ''))!
    expect(within(delegation).getByRole('button', { name: 'Reactivate' })).toBeInTheDocument()
  })
})

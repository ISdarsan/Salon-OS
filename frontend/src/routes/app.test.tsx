import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { ErrorBoundary } from '@/components/feedback/ErrorBoundary'
import { AuthProvider } from '@/features/auth/AuthProvider'
import { AuthError } from '@/features/auth/authClient'
import { Can } from '@/features/permissions/Can'
import { apiGet } from '@/services/apiClient'
import { AuthenticatedRoot } from './AuthenticatedRoot'
import {
  BRANCH_1,
  BRANCH_2,
  ORG_ID,
  SESSION,
  TWO_BRANCHES,
  backendFor,
  branchPage,
  callsTo,
  errorResponse,
  makeAuthClient,
  makeBranch,
  makeMe,
  membership,
  mockApi,
  renderApp,
} from '@/test/utils'

const owner = [membership('owner')]
const manager = [membership('branch_manager', BRANCH_1)]
const staff = [membership('staff', BRANCH_1)]

describe('application rendering and authentication state', () => {
  it('shows a configuration message when authentication is not configured', async () => {
    renderApp({ path: '/login', client: null })
    expect(await screen.findByText('Sign-in is not configured for this environment.')).toBeInTheDocument()
  })

  it('redirects signed-out visitors to the sign-in page and remembers where they were going', async () => {
    mockApi(backendFor(owner))
    const { router } = renderApp({ path: '/branches', client: makeAuthClient(null) })
    expect(await screen.findByRole('heading', { name: 'Sign in to SalonOS' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(router.state.location.state).toEqual({ from: '/branches' })
  })

  it('validates the sign-in form before calling the identity provider', async () => {
    const client = makeAuthClient(null)
    const { user } = renderApp({ path: '/login', client })
    await user.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(screen.getByText('Enter your email address.')).toBeInTheDocument()
    expect(screen.getByText('Enter your password.')).toBeInTheDocument()
    expect(client.signIn).not.toHaveBeenCalled()
  })

  it('shows a translated message for wrong credentials, not the raw provider error', async () => {
    const client = makeAuthClient(null)
    client.signIn.mockRejectedValueOnce(new AuthError('invalid_credentials', 'Invalid login credentials (raw)'))
    const { user } = renderApp({ path: '/login', client })
    await user.type(await screen.findByLabelText('Email'), 'person@example.test')
    await user.type(screen.getByLabelText('Password'), 'wrong-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The email or password is incorrect.')
    expect(screen.queryByText(/raw/)).not.toBeInTheDocument()
  })

  it('signs in and returns to the page the visitor originally requested', async () => {
    mockApi(backendFor(owner))
    const client = makeAuthClient(null)
    const { user, router } = renderApp({ path: '/branches', client })
    await user.type(await screen.findByLabelText('Email'), 'person@example.test')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Branches' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/branches')
    expect(client.signIn).toHaveBeenCalledWith('person@example.test', 'correct horse battery')
  })

  it('registers a new account and tells the user to confirm their email', async () => {
    const client = makeAuthClient(null)
    const { user } = renderApp({ path: '/register', client })
    await user.type(await screen.findByLabelText('Full name'), 'New Person')
    await user.type(screen.getByLabelText('Email'), 'new@example.test')
    await user.type(screen.getByLabelText('Password'), 'long enough password')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Check your email')
    expect(client.signUp).toHaveBeenCalledWith('new@example.test', 'long enough password', 'New Person')
  })

  it('rejects weak passwords on the registration form without calling the provider', async () => {
    const client = makeAuthClient(null)
    const { user } = renderApp({ path: '/register', client })
    await user.type(await screen.findByLabelText('Full name'), 'New Person')
    await user.type(screen.getByLabelText('Email'), 'new@example.test')
    await user.type(screen.getByLabelText('Password'), 'short')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Use at least 8 characters.')).toBeInTheDocument()
    expect(client.signUp).not.toHaveBeenCalled()
  })

  it('signs out from the user menu and returns to the sign-in page', async () => {
    mockApi(backendFor(owner))
    const client = makeAuthClient(SESSION)
    const { user } = renderApp({ client })
    await screen.findByRole('heading', { name: 'Owner workspace' })
    await user.click(screen.getByRole('button', { name: 'Account menu' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Sign in to SalonOS' })).toBeInTheDocument()
    expect(client.signOut).toHaveBeenCalled()
  })

  it('signs the user out when the API keeps rejecting the session', async () => {
    mockApi({ '/api/v1/me': () => errorResponse(401, 'token_expired') })
    const client = makeAuthClient(SESSION)
    renderApp({ client })
    expect(await screen.findByRole('heading', { name: 'Sign in to SalonOS' })).toBeInTheDocument()
    expect(client.signOut).toHaveBeenCalled()
  })
})

describe('navigation and protected routes', () => {
  it('sends an owner to the owner workspace with navigation, breadcrumbs and the organization', async () => {
    mockApi(backendFor(owner))
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Owner workspace' })).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(nav).toHaveTextContent('Owner')
    expect(nav).toHaveTextContent('Branches')
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Test Organization')
    expect(screen.getByText('Nothing to show yet')).toBeInTheDocument() // honest empty state, no fake figures
  })

  it('navigates between areas the role may open', async () => {
    mockApi(backendFor(owner))
    const { user, router } = renderApp({ client: makeAuthClient(SESSION) })
    await screen.findByRole('heading', { name: 'Owner workspace' })
    await user.click(
      within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('link', { name: 'Branches' }),
    )
    expect(await screen.findByRole('heading', { name: 'Branches' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/branches')
    expect(await screen.findByText('First Test Branch')).toBeInTheDocument()
  })

  it('shows each role only its own workspace link', async () => {
    mockApi(backendFor(staff, [makeBranch(BRANCH_1, 'First Test Branch', 'T1')]))
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Staff workspace' })).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).queryByRole('link', { name: 'Owner' })).not.toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Staff' })).toBeInTheDocument()
  })

  it('blocks a role from another role’s workspace and shows the unauthorized page', async () => {
    mockApi(backendFor(staff, [makeBranch(BRANCH_1, 'First Test Branch', 'T1')]))
    const { router } = renderApp({ path: '/owner', client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'You do not have access to this page' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/unauthorized')
    expect(screen.queryByRole('heading', { name: 'Owner workspace' })).not.toBeInTheDocument()
  })

  it('protects every role workspace route', async () => {
    for (const path of ['/owner', '/branch', '/customer']) {
      mockApi(backendFor(staff, [makeBranch(BRANCH_1, 'First Test Branch', 'T1')]))
      const { router } = renderApp({ path, client: makeAuthClient(SESSION) })
      await waitFor(() => expect(router.state.location.pathname).toBe('/unauthorized'))
      cleanup()
    }
  })

  it('redirects the retired front desk, reception and accountant workspace addresses instead of showing a role workspace', async () => {
    for (const path of ['/accountant', '/reception', '/front-desk']) {
      mockApi(backendFor(staff, [makeBranch(BRANCH_1, 'First Test Branch', 'T1')]))
      const { router } = renderApp({ path, client: makeAuthClient(SESSION) })
      await waitFor(() => expect(router.state.location.pathname).toBe('/branches'))
      cleanup()
    }
  })

  it('sends accounts with no memberships to the "no access" screen', async () => {
    mockApi({ '/api/v1/me': makeMe([]) })
    const { router } = renderApp({ client: makeAuthClient(SESSION) })
    expect(
      await screen.findByRole('heading', { name: 'Your account is not linked to a salon yet' }),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/no-access')
  })

  it('shows a recoverable error when the profile cannot be loaded', async () => {
    let healthy = false
    mockApi({
      '/api/v1/me': () =>
        healthy ? new Response(JSON.stringify(makeMe(owner)), { status: 200 }) : errorResponse(500, 'internal_error'),
      [`/api/v1/organizations/${ORG_ID}/branches`]: branchPage(TWO_BRANCHES),
    })
    const { user } = renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('alert')).toHaveTextContent('The server had a problem')
    expect(screen.queryByText(/internal detail/)).not.toBeInTheDocument() // raw server text never shown
    healthy = true
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: 'Owner workspace' })).toBeInTheDocument()
  })

  it('shows the not-found page for unknown addresses', async () => {
    mockApi(backendFor(owner))
    renderApp({ path: '/no/such/page', client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })

  it('switches language from the user menu', async () => {
    mockApi(backendFor(owner))
    const { user } = renderApp({ client: makeAuthClient(SESSION) })
    await screen.findByRole('heading', { name: 'Owner workspace' })
    await user.click(screen.getByRole('button', { name: 'Account menu' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'മലയാളം' }))
    expect(await screen.findByRole('link', { name: 'ഉടമ' })).toBeInTheDocument()
    expect(document.documentElement.lang).toBe('ml')
  })
})

describe('branch switching', () => {
  it('lists the branches returned by the backend and starts with all branches selected', async () => {
    mockApi(backendFor(owner))
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('button', { name: 'Branch: All branches' })).toBeInTheDocument()
  })

  it('lets a multi-branch user switch branches and sends the choice with API requests', async () => {
    const spy = mockApi({ ...backendFor(owner), '/api/v1/context': {} })
    const { user } = renderApp({ client: makeAuthClient(SESSION) })
    await user.click(await screen.findByRole('button', { name: 'Branch: All branches' }))
    expect(await screen.findAllByRole('menuitemradio')).toHaveLength(3) // All + 2 branches from the API
    await user.click(screen.getByRole('menuitemradio', { name: 'Second Test Branch' }))
    expect(await screen.findByRole('button', { name: 'Branch: Second Test Branch' })).toBeInTheDocument()

    await apiGet('/api/v1/context')
    const headers = callsTo(spy, '/api/v1/context').at(-1)!
    expect(headers.get('X-Branch-Id')).toBe(BRANCH_2)
    expect(headers.get('X-Organization-Id')).toBe(ORG_ID)
    expect(window.localStorage.getItem(`salonos.branch.${SESSION.user.id}.${ORG_ID}`)).toBe(BRANCH_2)
  })

  it('can return to all branches', async () => {
    mockApi(backendFor(owner))
    window.localStorage.setItem(`salonos.branch.${SESSION.user.id}.${ORG_ID}`, BRANCH_1)
    const { user } = renderApp({ client: makeAuthClient(SESSION) })
    await user.click(await screen.findByRole('button', { name: 'Branch: First Test Branch' }))
    await user.click(await screen.findByRole('menuitemradio', { name: 'All branches' }))
    expect(await screen.findByRole('button', { name: 'Branch: All branches' })).toBeInTheDocument()
    expect(window.localStorage.getItem(`salonos.branch.${SESSION.user.id}.${ORG_ID}`)).toBeNull()
  })

  it('restores a remembered branch', async () => {
    mockApi(backendFor(owner))
    window.localStorage.setItem(`salonos.branch.${SESSION.user.id}.${ORG_ID}`, BRANCH_2)
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('button', { name: 'Branch: Second Test Branch' })).toBeInTheDocument()
  })

  it('discards a stored branch that is not in the backend list', async () => {
    mockApi(backendFor(owner))
    window.localStorage.setItem(`salonos.branch.${SESSION.user.id}.${ORG_ID}`, 'some-other-tenants-branch')
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByRole('button', { name: 'Branch: All branches' })).toBeInTheDocument()
  })

  it('does not offer switching to a user with a single accessible branch, but still scopes requests', async () => {
    const spy = mockApi({
      ...backendFor(manager, [makeBranch(BRANCH_1, 'First Test Branch', 'T1')]),
      '/api/v1/context': {},
    })
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByLabelText('Current branch')).toHaveTextContent('First Test Branch')
    expect(screen.queryByRole('button', { name: /^Branch:/ })).not.toBeInTheDocument()
    await apiGet('/api/v1/context')
    expect(callsTo(spy, '/api/v1/context').at(-1)!.get('X-Branch-Id')).toBe(BRANCH_1)
  })

  it('reports when branches cannot be loaded', async () => {
    mockApi({
      '/api/v1/me': makeMe(owner),
      [`/api/v1/organizations/${ORG_ID}/branches`]: () => errorResponse(500, 'internal_error'),
    })
    renderApp({ client: makeAuthClient(SESSION) })
    expect(await screen.findByText('Could not load branches')).toBeInTheDocument()
  })

  it('shows an honest empty state when an organization has no branches yet', async () => {
    mockApi(backendFor(owner, []))
    const { user } = renderApp({ path: '/branches', client: makeAuthClient(SESSION) })
    expect(await screen.findByText('No branches yet')).toBeInTheDocument()
    expect(user).toBeDefined()
  })
})

describe('permission-based rendering', () => {
  function renderCan(memberships: ReturnType<typeof membership>[]) {
    mockApi(backendFor(memberships))
    const router = createMemoryRouter(
      [
        {
          element: <AuthenticatedRoot />,
          children: [
            {
              path: '/',
              element: (
                <>
                  <Can permission="branch.manage" fallback={<p>cannot manage branches</p>}>
                    <p>can manage branches</p>
                  </Can>
                  <Can permission="branch.read" anywhere>
                    <p>can read some branch</p>
                  </Can>
                  <Can roles={['owner']}>
                    <p>is owner</p>
                  </Can>
                </>
              ),
            },
          ],
        },
      ],
      { initialEntries: ['/'] },
    )
    render(
      <AuthProvider client={makeAuthClient(SESSION)}>
        <RouterProvider router={router} />
      </AuthProvider>,
    )
  }

  it('renders owner-only content for an owner', async () => {
    renderCan(owner)
    expect(await screen.findByText('can manage branches')).toBeInTheDocument()
    expect(screen.getByText('is owner')).toBeInTheDocument()
  })

  it('hides it from a branch-scoped manager but still shows branch-level content', async () => {
    renderCan(manager)
    expect(await screen.findByText('can read some branch')).toBeInTheDocument()
    expect(screen.getByText('cannot manage branches')).toBeInTheDocument()
    expect(screen.queryByText('is owner')).not.toBeInTheDocument()
  })
})

describe('error boundary', () => {
  it('replaces a crashed screen with a recoverable error instead of a blank page', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    let shouldCrash = true
    function Bomb() {
      if (shouldCrash) throw new Error('kaboom')
      return <p>recovered</p>
    }
    const user = userEvent.setup()
    render(
      <ErrorBoundary>
        <Bomb />
      </ErrorBoundary>,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong')
    expect(screen.queryByText(/kaboom/)).not.toBeInTheDocument()
    shouldCrash = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('recovered')).toBeInTheDocument()
  })
})

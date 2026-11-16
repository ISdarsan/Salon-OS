import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { vi, type Mock } from 'vitest'
import { AuthProvider } from '@/features/auth/AuthProvider'
import type { AuthClient, AuthSession } from '@/features/auth/authClient'
import { routeObjects } from '@/routes/routeObjects'
import type { Branch, Me, Membership } from '@/types/api'

// --- fixtures (synthetic; no real people or businesses) -------------------------------------------

export const ORG_ID = '00000000-0000-4000-8000-0000000000a0'
export const BRANCH_1 = '00000000-0000-4000-8000-0000000000b1'
export const BRANCH_2 = '00000000-0000-4000-8000-0000000000b2'

export const OWNER_PERMISSIONS = [
  'organization.read',
  'organization.manage',
  'branch.read',
  'branch.manage',
  'user.read',
  'user.manage',
  'audit.read',
]
const READ_PERMISSIONS = ['organization.read', 'branch.read']

export function membership(role: string, branchId: string | null = null, permissions?: string[]): Membership {
  return {
    organization_id: ORG_ID,
    branch_id: branchId,
    role_key: role,
    permissions: permissions ?? (role === 'owner' ? OWNER_PERMISSIONS : READ_PERMISSIONS),
  }
}

export function makeMe(memberships: Membership[], name = 'Test Person'): Me {
  return {
    profile: { id: 'profile-1', full_name: name, email: 'person@example.test' },
    organizations: memberships.length
      ? [{ id: ORG_ID, name: 'Test Organization', slug: 'test-org', status: 'active' }]
      : [],
    memberships,
  }
}

export function makeBranch(id: string, name: string, code: string): Branch {
  return {
    id,
    organization_id: ORG_ID,
    name,
    branch_code: code,
    address: null,
    city: 'Testville',
    state: null,
    country: null,
    status: 'active',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  }
}

export const TWO_BRANCHES = [
  makeBranch(BRANCH_1, 'First Test Branch', 'T1'),
  makeBranch(BRANCH_2, 'Second Test Branch', 'T2'),
]

export function branchPage(items: Branch[]) {
  return { items, total: items.length, limit: 200, offset: 0 }
}

export const SESSION: AuthSession = {
  accessToken: 'test-access-token',
  user: { id: 'auth-user-1', email: 'person@example.test', fullName: 'Test Person' },
}

// --- fake identity provider ----------------------------------------------------------------------

export interface FakeAuthClient extends AuthClient {
  emit: (session: AuthSession | null) => void
  signIn: Mock<AuthClient['signIn']>
  signOut: Mock<AuthClient['signOut']>
  refreshSession: Mock<AuthClient['refreshSession']>
}

export function makeAuthClient(initial: AuthSession | null): FakeAuthClient {
  let current = initial
  const listeners = new Set<(session: AuthSession | null) => void>()
  const emit = (session: AuthSession | null) => {
    current = session
    listeners.forEach((listener) => listener(session))
  }
  return {
    emit,
    getSession: () => Promise.resolve(current),
    refreshSession: vi.fn(() => Promise.resolve(current)),
    onChange: (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    signIn: vi.fn((_email: string, _password: string) => {
      emit(SESSION)
      return Promise.resolve()
    }),
    signUp: vi.fn(() => Promise.resolve({ needsEmailConfirmation: true })),
    signOut: vi.fn(() => {
      emit(null)
      return Promise.resolve()
    }),
  }
}

// --- fake backend --------------------------------------------------------------------------------

export interface MockRequest {
  url: URL
  headers: Headers
  method: string
  body: unknown
}
export type Handler = unknown | ((request: MockRequest) => Response)

/** Replace fetch with an in-memory API keyed by URL path. Unknown paths answer 404 in the real error shape. */
export function mockApi(handlers: Record<string, Handler>) {
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = new URL(String(input))
    const headers = new Headers(init?.headers)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body: unknown = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    const handler = handlers[url.pathname]
    if (handler === undefined) {
      return Promise.resolve(
        new Response(JSON.stringify({ error: { code: 'not_found', message: 'nope', request_id: 'r' } }), {
          status: 404,
        }),
      )
    }
    if (typeof handler === 'function') {
      return Promise.resolve((handler as (r: MockRequest) => Response)({ url, headers, method, body }))
    }
    return Promise.resolve(new Response(JSON.stringify(handler), { status: 200 }))
  })
  return spy
}

export function errorResponse(status: number, code: string): Response {
  return new Response(JSON.stringify({ error: { code, message: 'internal detail', request_id: 'req-1' } }), { status })
}

/** Headers of every fetch call made to a path, in order. */
export function callsTo(spy: ReturnType<typeof mockApi>, pathname: string): Headers[] {
  return spy.mock.calls
    .filter(([input]) => new URL(String(input)).pathname === pathname)
    .map(([, init]) => new Headers(init?.headers))
}

// --- rendering -----------------------------------------------------------------------------------

export function renderApp(options: { path?: string; client: AuthClient | null }) {
  const router = createMemoryRouter(routeObjects, { initialEntries: [options.path ?? '/'] })
  const user = userEvent.setup()
  render(
    <AuthProvider client={options.client}>
      <RouterProvider router={router} />
    </AuthProvider>,
  )
  return { router, user }
}

export function backendFor(memberships: Membership[], branches: Branch[] = TWO_BRANCHES) {
  return {
    '/api/v1/me': makeMe(memberships),
    [`/api/v1/organizations/${ORG_ID}/branches`]: branchPage(branches),
  }
}

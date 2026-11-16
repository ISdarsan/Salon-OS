import { describe, expect, it, vi } from 'vitest'
import { ApiError, apiGet, apiPost, configureApi } from './apiClient'
import { errorResponse } from '@/test/utils'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

describe('apiClient', () => {
  it('returns parsed JSON on success', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({ a: 1 }))
    await expect(apiGet<{ a: number }>('/x')).resolves.toEqual({ a: 1 })
  })

  it('turns error responses into ApiError with the server code and request id', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(errorResponse(403, 'forbidden'))
    const error = await apiGet('/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 403, code: 'forbidden', requestId: 'req-1' })
  })

  it('handles non-JSON error bodies and network failures', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('<html>oops</html>', { status: 502 }))
    await expect(apiGet('/x')).rejects.toMatchObject({ status: 502, code: 'http_error' })
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await expect(apiGet('/x')).rejects.toMatchObject({ status: 0, code: 'network_error' })
  })

  it('sends the bearer token and the organization/branch scope', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({}))
    configureApi({
      getAccessToken: () => 'tok-123',
      getScope: () => ({ organizationId: 'org-1', branchId: 'branch-1' }),
    })
    await apiPost('/x', { hello: 'world' })
    const [, init] = spy.mock.calls[0]!
    const headers = new Headers(init?.headers)
    expect(headers.get('Authorization')).toBe('Bearer tok-123')
    expect(headers.get('X-Organization-Id')).toBe('org-1')
    expect(headers.get('X-Branch-Id')).toBe('branch-1')
    expect(init?.body).toBe(JSON.stringify({ hello: 'world' }))
  })

  it('omits credentials for unauthenticated requests', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({}))
    configureApi({ getAccessToken: () => 'tok-123' })
    await apiGet('/public', { authenticated: false })
    expect(new Headers(spy.mock.calls[0]![1]?.headers).get('Authorization')).toBeNull()
  })

  it('refreshes an expired token once and retries the request', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(errorResponse(401, 'token_expired'))
      .mockResolvedValueOnce(json({ ok: true }))
    const onUnauthorized = vi.fn()
    configureApi({
      getAccessToken: () => 'old',
      refreshAccessToken: () => Promise.resolve('new'),
      onUnauthorized,
    })
    await expect(apiGet('/x')).resolves.toEqual({ ok: true })
    expect(new Headers(spy.mock.calls[1]![1]?.headers).get('Authorization')).toBe('Bearer new')
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('signs the user out when the session cannot be refreshed', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(errorResponse(401, 'token_expired'))
    const onUnauthorized = vi.fn()
    configureApi({ getAccessToken: () => 'old', refreshAccessToken: () => Promise.resolve(null), onUnauthorized })
    await expect(apiGet('/x')).rejects.toMatchObject({ status: 401 })
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('does not treat an ordinary 403 as a session problem', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(errorResponse(403, 'forbidden'))
    const onUnauthorized = vi.fn()
    configureApi({ onUnauthorized })
    await expect(apiGet('/x')).rejects.toMatchObject({ status: 403 })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })
})

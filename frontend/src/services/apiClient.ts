import { env } from '@/config/env'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  /** Structured reasons for scheduling refusals (for example why a stylist is unavailable). */
  readonly reasons: string[]
  readonly overridable: boolean
  /** Structured billing issues (for example a missing GST configuration), when the server sends them. */
  readonly issues: { code: string; message?: string; line_index?: number | null }[]

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null = null,
    extra: { reasons?: string[]; overridable?: boolean; issues?: ApiError['issues'] } = {},
  ) {
    super(message)
    this.issues = extra.issues ?? []
    this.reasons = extra.reasons ?? []
    this.overridable = extra.overridable ?? false
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

export interface ApiScope {
  organizationId: string | null
  branchId: string | null
}

export interface ApiConfig {
  getAccessToken: () => string | null
  /** Try to obtain a fresh access token; resolves null when the session cannot be refreshed. */
  refreshAccessToken: () => Promise<string | null>
  /** Called when the API rejects the session and it could not be refreshed. */
  onUnauthorized: () => void
  getScope: () => ApiScope
}

const defaultConfig: ApiConfig = {
  getAccessToken: () => null,
  refreshAccessToken: () => Promise.resolve(null),
  onUnauthorized: () => undefined,
  getScope: () => ({ organizationId: null, branchId: null }),
}

let config: ApiConfig = defaultConfig

/** Wire the client to the current session and scope. Called by the providers. */
export function configureApi(next: Partial<ApiConfig>): void {
  config = { ...config, ...next }
}

export function resetApiConfig(): void {
  config = defaultConfig
}

export interface RequestOptions {
  body?: unknown
  params?: Record<string, string | number | string[] | undefined>
  signal?: AbortSignal
  /** Set false for endpoints that must work without a session. Default true. */
  authenticated?: boolean
  /** Extra request headers (for example Idempotency-Key). */
  headers?: Record<string, string>
  /** Return the response body as a Blob (PDF downloads). */
  asBlob?: boolean
  /** Send these bytes as-is (file uploads) instead of JSON. */
  rawBody?: Blob | ArrayBuffer
}

const SESSION_ERROR_CODES = new Set(['token_expired', 'invalid_token', 'not_authenticated'])

function buildUrl(path: string, params?: RequestOptions['params']): string {
  const url = new URL(`${env.apiBaseUrl}${path}`)
  for (const [key, value] of Object.entries(params ?? {})) {
    if (Array.isArray(value)) value.forEach((item) => url.searchParams.append(key, item))
    else if (value !== undefined) url.searchParams.set(key, String(value))
  }
  return url.toString()
}

async function toApiError(response: Response): Promise<ApiError> {
  let code = 'http_error'
  let message = `Request failed with status ${response.status}`
  let requestId: string | null = response.headers.get('X-Request-ID')
  let extra: { reasons?: string[]; overridable?: boolean; issues?: ApiError['issues'] } = {}
  try {
    const payload = (await response.json()) as {
      error?: {
        code?: string
        message?: string
        request_id?: string
        reasons?: string[]
        overridable?: boolean
        issues?: ApiError['issues']
      }
    }
    code = payload.error?.code ?? code
    message = payload.error?.message ?? message
    requestId = payload.error?.request_id ?? requestId
    extra = {
      reasons: payload.error?.reasons ?? [],
      overridable: payload.error?.overridable ?? false,
      issues: payload.error?.issues ?? [],
    }
  } catch {
    // Non-JSON error body: keep the generic values.
  }
  return new ApiError(response.status, code, message, requestId, extra)
}

async function send(method: string, path: string, options: RequestOptions, token: string | null) {
  const scope = config.getScope()
  const headers: Record<string, string> = {
    Accept: options.asBlob ? 'application/pdf' : 'application/json',
    ...options.headers,
  }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.rawBody !== undefined) headers['Content-Type'] = 'application/octet-stream'
  if (token) headers.Authorization = `Bearer ${token}`
  if (scope.organizationId) headers['X-Organization-Id'] = scope.organizationId
  if (scope.branchId) headers['X-Branch-Id'] = scope.branchId
  try {
    return await fetch(buildUrl(path, options.params), {
      method,
      headers,
      body: options.rawBody ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
      signal: options.signal ?? null,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', 'The server could not be reached.')
  }
}

export async function apiRequest<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  const authenticated = options.authenticated ?? true
  let response = await send(method, path, options, authenticated ? config.getAccessToken() : null)

  if (response.status === 401 && authenticated) {
    const error = await toApiError(response.clone())
    if (SESSION_ERROR_CODES.has(error.code)) {
      // Expired access token: refresh once and retry before giving up.
      const refreshed = await config.refreshAccessToken()
      if (refreshed) {
        response = await send(method, path, options, refreshed)
      }
      if (response.status === 401) {
        config.onUnauthorized()
        throw await toApiError(response)
      }
    }
  }

  if (!response.ok) throw await toApiError(response)
  if (response.status === 204) return undefined as T
  if (options.asBlob) return (await response.blob()) as T
  return (await response.json()) as T
}

export function apiGet<T>(path: string, options?: RequestOptions): Promise<T> {
  return apiRequest<T>('GET', path, options)
}

export function apiPost<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
  return apiRequest<T>('POST', path, { ...options, body })
}

export function apiPatch<T>(path: string, body: unknown, options?: RequestOptions): Promise<T> {
  return apiRequest<T>('PATCH', path, { ...options, body })
}

export function apiPut<T>(path: string, body: unknown, options?: RequestOptions): Promise<T> {
  return apiRequest<T>('PUT', path, { ...options, body })
}

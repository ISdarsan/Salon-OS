/**
 * Typed, centralised access to build-time environment variables.
 * Only VITE_-prefixed, NON-SECRET values may be used in the browser. A Supabase secret/service-role
 * key or a database password must never be placed in a frontend environment file.
 */
export const env = {
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000').replace(/\/+$/, ''),
  supabaseUrl: import.meta.env.VITE_SUPABASE_URL ?? '',
  supabasePublishableKey: import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY ?? '',
} as const

export const isAuthConfigured = env.supabaseUrl !== '' && env.supabasePublishableKey !== ''

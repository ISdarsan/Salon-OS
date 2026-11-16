import { createClient, type Session } from '@supabase/supabase-js'
import { env, isAuthConfigured } from '@/config/env'
import { AuthError, type AuthClient, type AuthErrorCode, type AuthSession } from './authClient'

function toSession(session: Session | null): AuthSession | null {
  if (!session) return null
  const metadata = session.user.user_metadata as { full_name?: unknown; name?: unknown } | undefined
  const fullName = metadata?.full_name ?? metadata?.name
  return {
    accessToken: session.access_token,
    user: {
      id: session.user.id,
      email: session.user.email ?? null,
      fullName: typeof fullName === 'string' ? fullName : null,
    },
  }
}

function toAuthError(error: { code?: string; status?: number; message: string }): AuthError {
  const byCode: Partial<Record<string, AuthErrorCode>> = {
    invalid_credentials: 'invalid_credentials',
    email_not_confirmed: 'email_not_confirmed',
    user_already_exists: 'user_exists',
    email_exists: 'user_exists',
    weak_password: 'weak_password',
    over_request_rate_limit: 'rate_limited',
    over_email_send_rate_limit: 'rate_limited',
  }
  const mapped = error.code ? byCode[error.code] : undefined
  const code: AuthErrorCode = mapped ?? (error.status === 429 ? 'rate_limited' : 'unknown')
  return new AuthError(code, error.message)
}

/**
 * Supabase-backed implementation. Uses the PUBLISHABLE key only; the secret key never reaches the
 * browser. Sessions are managed by supabase-js (stored in browser storage, auto-refreshed, PKCE).
 */
export function createSupabaseAuthClient(): AuthClient | null {
  if (!isAuthConfigured) return null

  const supabase = createClient(env.supabaseUrl, env.supabasePublishableKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'pkce' },
  })

  return {
    async getSession() {
      const { data } = await supabase.auth.getSession()
      return toSession(data.session)
    },
    async refreshSession() {
      const { data, error } = await supabase.auth.refreshSession()
      return error ? null : toSession(data.session)
    },
    onChange(listener) {
      const { data } = supabase.auth.onAuthStateChange((_event, session) => listener(toSession(session)))
      return () => data.subscription.unsubscribe()
    },
    async signIn(email, password) {
      const { error } = await supabase.auth.signInWithPassword({ email, password })
      if (error) throw toAuthError(error)
    },
    async signUp(email, password, fullName) {
      const { data, error } = await supabase.auth.signUp({
        email,
        password,
        options: { data: { full_name: fullName } },
      })
      if (error) throw toAuthError(error)
      return { needsEmailConfirmation: data.session === null }
    },
    async signOut() {
      await supabase.auth.signOut()
    },
  }
}

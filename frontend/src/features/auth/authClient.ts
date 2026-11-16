/**
 * Narrow interface over the identity provider (Supabase Auth). Components depend on this, not on
 * the Supabase SDK, so authentication can be faked in tests and swapped without touching the UI.
 * The SalonOS frontend never handles passwords beyond passing them to Supabase Auth.
 */

export interface AuthUser {
  id: string
  email: string | null
  fullName: string | null
}

export interface AuthSession {
  accessToken: string
  user: AuthUser
}

export type AuthErrorCode =
  'invalid_credentials' | 'email_not_confirmed' | 'user_exists' | 'weak_password' | 'rate_limited' | 'unknown'

export class AuthError extends Error {
  readonly code: AuthErrorCode

  constructor(code: AuthErrorCode, message: string = code) {
    super(message)
    this.name = 'AuthError'
    this.code = code
  }
}

export interface AuthClient {
  getSession(): Promise<AuthSession | null>
  refreshSession(): Promise<AuthSession | null>
  /** Subscribe to sign-in/out/refresh events. Returns an unsubscribe function. */
  onChange(listener: (session: AuthSession | null) => void): () => void
  signIn(email: string, password: string): Promise<void>
  signUp(email: string, password: string, fullName: string): Promise<{ needsEmailConfirmation: boolean }>
  signOut(): Promise<void>
}

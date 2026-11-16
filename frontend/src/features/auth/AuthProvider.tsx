import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { configureApi } from '@/services/apiClient'
import type { AuthClient, AuthSession } from './authClient'
import { AuthContext, type AuthContextValue, type AuthStatus } from './AuthContext'

interface AuthProviderProps {
  /** null means authentication is not configured for this environment. */
  client: AuthClient | null
  children: ReactNode
}

export function AuthProvider({ client, children }: AuthProviderProps) {
  const [status, setStatus] = useState<AuthStatus>(client ? 'loading' : 'unconfigured')
  const [session, setSession] = useState<AuthSession | null>(null)
  const sessionRef = useRef<AuthSession | null>(null)

  const applySession = useCallback((next: AuthSession | null) => {
    sessionRef.current = next
    setSession(next)
    setStatus(next ? 'authenticated' : 'unauthenticated')
  }, [])

  useEffect(() => {
    if (!client) return
    let active = true
    void client.getSession().then((initial) => {
      if (active) applySession(initial)
    })
    const unsubscribe = client.onChange((next) => {
      if (active) applySession(next)
    })
    return () => {
      active = false
      unsubscribe()
    }
  }, [client, applySession])

  // Let the API client use the current session. The backend independently verifies every token.
  useEffect(() => {
    configureApi({
      getAccessToken: () => sessionRef.current?.accessToken ?? null,
      refreshAccessToken: async () => {
        const refreshed = client ? await client.refreshSession() : null
        if (refreshed) applySession(refreshed)
        return refreshed?.accessToken ?? null
      },
      onUnauthorized: () => {
        void client?.signOut()
        applySession(null)
      },
    })
  }, [client, applySession])

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      session,
      signIn: async (email, password) => {
        if (!client) throw new Error('Authentication is not configured')
        await client.signIn(email, password)
      },
      signUp: async (email, password, fullName) => {
        if (!client) throw new Error('Authentication is not configured')
        return client.signUp(email, password, fullName)
      },
      signOut: async () => {
        await client?.signOut()
        applySession(null)
      },
    }),
    [status, session, client, applySession],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

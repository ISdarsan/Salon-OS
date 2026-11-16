import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useAuth } from '@/features/auth/useAuth'
import { fetchMe } from '@/services/sessionService'
import { SessionContext, type SessionContextValue, type SessionState } from './SessionContext'

/**
 * Loads "who am I and what may I do" from the backend once the user is signed in.
 * Mounted only behind the authentication guard, so signing out unmounts it and no data from one
 * user can be shown to the next.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const { status, session } = useAuth()
  const userId = session?.user.id ?? null
  const [state, setState] = useState<SessionState>({ status: 'loading' })
  const [reloadCount, setReloadCount] = useState(0)

  useEffect(() => {
    if (status !== 'authenticated') return
    const controller = new AbortController()
    fetchMe(controller.signal)
      .then((me) => setState({ status: 'ready', me }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ status: 'error', error })
      })
    return () => controller.abort()
  }, [status, userId, reloadCount])

  const reload = useCallback(() => {
    setState({ status: 'loading' })
    setReloadCount((count) => count + 1)
  }, [])
  const value = useMemo<SessionContextValue>(() => ({ state, reload }), [state, reload])

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

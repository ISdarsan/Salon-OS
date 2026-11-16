import { createContext } from 'react'
import type { Me } from '@/types/api'

export type SessionState = { status: 'loading' } | { status: 'ready'; me: Me } | { status: 'error'; error: unknown }

export interface SessionContextValue {
  state: SessionState
  reload: () => void
}

export const SessionContext = createContext<SessionContextValue | null>(null)

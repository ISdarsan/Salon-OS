import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSession } from '@/features/session/useSession'

/** "Good afternoon, Asha" from the signed-in profile; the first name only, and nothing when there is none. */
export function useGreeting(): string {
  const { t } = useTranslation()
  const { state } = useSession()
  const [hour] = useState(() => new Date().getHours())
  const key = hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening'
  const greeting = t(`portal.greeting.${key}`)
  const profile = state.status === 'ready' ? state.me.profile : null
  const first = (profile?.full_name ?? '').trim().split(/\s+/)[0] ?? ''
  return first ? t('portal.greetingNamed', { greeting, name: first }) : greeting
}

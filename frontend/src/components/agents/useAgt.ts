import { useTranslation } from 'react-i18next'
import type { agentsStrings } from '@/i18n/locales/en.agents'

type Join<K extends string, P> = P extends string ? (P extends '' ? K : `${K}.${P}`) : never
type Leaves<T> = T extends string ? '' : { [K in keyof T & string]: Join<K, Leaves<T[K]>> }[keyof T & string]

/** Every key of the `agents` namespace, so a typo in a screen is a compile error. */
export type AgtKey = `agents.${Leaves<(typeof agentsStrings)['agents']>}`

export function useAgt() {
  const { t, i18n } = useTranslation()
  const tr = (key: AgtKey, values?: Record<string, string | number>): string =>
    (t as unknown as (k: string, v?: object) => string)(key, values)
  return { t: tr, language: i18n.language }
}

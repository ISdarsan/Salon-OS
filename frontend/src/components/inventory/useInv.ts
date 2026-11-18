import { useTranslation } from 'react-i18next'
import type { phase7 } from '@/i18n/locales/en.phase7'

type Join<K extends string, P> = P extends string ? (P extends '' ? K : `${K}.${P}`) : never
type Leaves<T> = T extends string ? '' : { [K in keyof T & string]: Join<K, Leaves<T[K]>> }[keyof T & string]

/** Every key of the `inventory` namespace, so a typo in a screen is a compile error. */
export type InvKey = `inventory.${Leaves<(typeof phase7)['inventory']>}`

export function useInv() {
  const { t, i18n } = useTranslation()
  const tr = (key: InvKey, values?: Record<string, string | number>): string =>
    (t as unknown as (k: string, v?: object) => string)(key, values)
  return { t: tr, lang: i18n.language }
}

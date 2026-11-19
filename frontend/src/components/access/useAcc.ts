import { useTranslation } from 'react-i18next'
import type { accessStrings } from '@/i18n/locales/en.access'

type Join<K extends string, P> = P extends string ? (P extends '' ? K : `${K}.${P}`) : never
type Leaves<T> = T extends string ? '' : { [K in keyof T & string]: Join<K, Leaves<T[K]>> }[keyof T & string]

/** Every key of the `access` namespace, so a typo in a screen is a compile error. */
export type AccKey = `access.${Leaves<(typeof accessStrings)['access']>}`

export function useAcc() {
  const { t } = useTranslation()
  const tr = (key: AccKey, values?: Record<string, string | number>): string =>
    (t as unknown as (k: string, v?: object) => string)(key, values)
  return { t: tr }
}

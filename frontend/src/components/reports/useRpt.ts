import { useTranslation } from 'react-i18next'
import type { reportsStrings } from '@/i18n/locales/en.reports'

type Join<K extends string, P> = P extends string ? (P extends '' ? K : `${K}.${P}`) : never
type Leaves<T> = T extends string ? '' : { [K in keyof T & string]: Join<K, Leaves<T[K]>> }[keyof T & string]

/** Every key of the `reports` namespace, so a typo in a screen is a compile error. */
export type RptKey = `reports.${Leaves<(typeof reportsStrings)['reports']>}`

export function useRpt() {
  const { t, i18n } = useTranslation()
  const tr = (key: RptKey, values?: Record<string, string | number>): string =>
    (t as unknown as (k: string, v?: object) => string)(key, values)
  return { t: tr, language: i18n.language }
}

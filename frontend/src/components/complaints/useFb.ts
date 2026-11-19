import { useTranslation } from 'react-i18next'
import type { feedbackStrings } from '@/i18n/locales/en.feedback'

type Join<K extends string, P> = P extends string ? (P extends '' ? K : `${K}.${P}`) : never
type Leaves<T> = T extends string ? '' : { [K in keyof T & string]: Join<K, Leaves<T[K]>> }[keyof T & string]

/** Every key of the `feedback` namespace, so a typo in a screen is a compile error. */
export type FbKey = `feedback.${Leaves<(typeof feedbackStrings)['feedback']>}`

export function useFb() {
  const { t, i18n } = useTranslation()
  const tr = (key: FbKey, values?: Record<string, string | number>): string =>
    (t as unknown as (k: string, v?: object) => string)(key, values)
  return { t: tr, language: i18n.language }
}

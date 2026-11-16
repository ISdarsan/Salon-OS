import type { Translations } from './locales/en'

// Type-safe translation keys: `t('nav.branches')` is checked against the English file.
declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'translation'
    resources: { translation: Translations }
  }
}

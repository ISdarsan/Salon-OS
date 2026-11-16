import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'

const LOCALES: Record<string, string> = { en: 'en-IN', ml: 'ml-IN' }

/** BCP-47 locale used for dates and numbers. Indian conventions are used for both languages. */
export function localeFor(language: string): string {
  return LOCALES[language] ?? 'en-IN'
}

export function formatDate(value: Date | string | number, language: string, options?: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat(localeFor(language), options ?? { dateStyle: 'medium' }).format(new Date(value))
}

export function formatDateTime(value: Date | string | number, language: string) {
  return new Intl.DateTimeFormat(localeFor(language), { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  )
}

export function formatNumber(value: number, language: string, options?: Intl.NumberFormatOptions) {
  return new Intl.NumberFormat(localeFor(language), options).format(value)
}

export function formatCurrency(value: number, language: string, currency = 'INR') {
  // Whole-rupee amounts read better without ".00" (menu prices are whole numbers).
  const fraction = Number.isInteger(value) ? 0 : 2
  return new Intl.NumberFormat(localeFor(language), {
    style: 'currency',
    currency,
    minimumFractionDigits: fraction,
    maximumFractionDigits: fraction,
  }).format(value)
}

/** Formatters bound to the active UI language. */
export function useFormatters() {
  const { i18n } = useTranslation()
  const language = i18n.language
  return useMemo(
    () => ({
      language,
      date: (value: Date | string | number, options?: Intl.DateTimeFormatOptions) =>
        formatDate(value, language, options),
      dateTime: (value: Date | string | number) => formatDateTime(value, language),
      number: (value: number, options?: Intl.NumberFormatOptions) => formatNumber(value, language, options),
      currency: (value: number, currency?: string) => formatCurrency(value, language, currency),
    }),
    [language],
  )
}

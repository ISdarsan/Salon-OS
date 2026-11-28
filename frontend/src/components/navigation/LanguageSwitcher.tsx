import { useTranslation } from 'react-i18next'
import { isSupportedLanguage, LANGUAGE_LABELS, setLanguage, SUPPORTED_LANGUAGES } from '@/i18n'

/** Compact language picker for screens without the app shell (sign in / register). */
export function LanguageSwitcher() {
  const { t, i18n } = useTranslation()
  return (
    <label className="flex items-center gap-2 text-sm text-muted-foreground">
      <span className="sr-only sm:not-sr-only">{t('common.language')}</span>
      <select
        className="rounded-lg border bg-card px-2 py-1 max-sm:w-[5.4rem] max-sm:px-1.5 max-sm:text-xs text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        value={isSupportedLanguage(i18n.language) ? i18n.language : 'en'}
        onChange={(event) => {
          if (isSupportedLanguage(event.target.value)) void setLanguage(event.target.value)
        }}
      >
        {SUPPORTED_LANGUAGES.map((code) => (
          <option key={code} value={code} lang={code}>
            {LANGUAGE_LABELS[code]}
          </option>
        ))}
      </select>
    </label>
  )
}

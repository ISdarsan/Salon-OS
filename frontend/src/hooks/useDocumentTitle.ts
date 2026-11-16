import type { ParseKeys } from 'i18next'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_NAME } from '@/config/app'

/** Sets the browser tab/screen-reader page title from a translation key. */
export function useDocumentTitle(titleKey: ParseKeys): void {
  const { t, i18n } = useTranslation()
  const language = i18n.language
  useEffect(() => {
    document.title = `${t(titleKey)} · ${APP_NAME}`
  }, [t, titleKey, language])
}

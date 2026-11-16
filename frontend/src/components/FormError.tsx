import { useTranslation } from 'react-i18next'
import { errorDetail, errorMessageKey } from '@/lib/errors'

/** A failed request, shown as a translated message plus (for business-rule refusals only) the server's own wording. */
export function FormError({ error }: { error: unknown }) {
  const { t } = useTranslation()
  if (!error) return null
  const detail = errorDetail(error)
  return (
    <div role="alert" className="space-y-1 text-sm text-destructive">
      <p>{t(errorMessageKey(error))}</p>
      {detail ? <p>{t('errors.details', { message: detail })}</p> : null}
    </div>
  )
}

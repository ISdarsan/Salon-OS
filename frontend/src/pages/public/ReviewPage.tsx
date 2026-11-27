import { Star } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateKey } from '@/lib/datetime'
import { publicApi } from '@/services/publicService'
import type { PublicReviewDone } from '@/types/public'
import { PublicLayout } from './PublicLayout'

/** Leave a rating and a few words from a single-use link. The same public review link is offered for every rating. */
export function ReviewPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('pub.review.title')
  const { token = '' } = useParams()
  const visit = useResource((signal) => publicApi.review(token, signal), [token], !!token)
  const [rating, setRating] = useState(0)
  const [feedback, setFeedback] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<PublicReviewDone | null>(null)

  const submit = async () => {
    setProblem(null)
    setFailure(null)
    if (rating < 1) return setProblem(t('pub.review.needRating'))
    setBusy(true)
    try {
      setDone(await publicApi.submitReview(token, { rating, feedback: feedback.trim() || null }))
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <PublicLayout>
      <h1 className="text-2xl font-semibold">{t('pub.review.title')}</h1>
      <DataBoundary
        resource={visit}
        isEmpty={() => false}
        emptyTitle={t('pub.notFound')}
        loadFailed={t('pub.notFound')}
      >
        {(v) =>
          done ? (
            <section className="space-y-3 rounded-2xl border p-5" aria-live="polite">
              <p className="font-medium">{rating <= 3 ? t('pub.review.thanksLow') : t('pub.review.thanks')}</p>
              {done.review_url ? (
                <a
                  href={done.review_url}
                  rel="noopener noreferrer"
                  target="_blank"
                  className="text-sm underline underline-offset-4"
                >
                  {t('pub.review.publicReview')}
                </a>
              ) : null}
            </section>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-muted-foreground">
                {t('pub.review.visit', {
                  date: formatDateKey(v.visit_date, i18n.language),
                  branch: v.branch_name,
                })}
                {v.stylist_name ? ` · ${t('pub.review.with', { name: v.stylist_name })}` : ''}
                {v.services.length ? ` · ${v.services.join(', ')}` : ''}
              </p>
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium">{t('pub.review.rating')}</legend>
                <div role="radiogroup" aria-label={t('pub.review.rating')} className="flex gap-1">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button
                      key={n}
                      type="button"
                      role="radio"
                      aria-checked={rating === n}
                      aria-label={t('pub.review.star', { n })}
                      onClick={() => setRating(n)}
                      className="grid size-12 place-items-center rounded-lg focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
                    >
                      <Star
                        className={`size-8 ${n <= rating ? 'fill-primary text-primary' : 'text-muted-foreground'}`}
                        aria-hidden="true"
                      />
                    </button>
                  ))}
                </div>
              </fieldset>
              <FormField
                label={t('pub.review.feedback')}
                maxLength={4000}
                value={feedback}
                onChange={(event) => setFeedback(event.target.value)}
              />
              {problem ? (
                <p role="alert" className="text-sm text-destructive">
                  {problem}
                </p>
              ) : null}
              <FormError error={failure} />
              <Button className="w-full" disabled={busy} onClick={() => void submit()}>
                {busy ? t('pub.review.submitting') : t('pub.review.submit')}
              </Button>
            </div>
          )
        }
      </DataBoundary>
    </PublicLayout>
  )
}

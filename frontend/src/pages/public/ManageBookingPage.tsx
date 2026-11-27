import { CheckCircle2 } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDayIn, formatTimeIn, zonedLocalToInstant } from '@/lib/datetime'
import { publicApi } from '@/services/publicService'
import { PublicLayout } from './PublicLayout'

/** Look at a booking from its private link, cancel it, or ask the salon for another time. Nothing else is reachable. */
export function ManageBookingPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('pub.manage.title')
  const { token = '' } = useParams()
  const booking = useResource((signal) => publicApi.view(token, signal), [token], !!token)
  const [confirming, setConfirming] = useState(false)
  const [cancelled, setCancelled] = useState(false)
  const [message, setMessage] = useState('')
  const [preferred, setPreferred] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const [sent, setSent] = useState(false)
  const [busy, setBusy] = useState(false)

  const cancel = async () => {
    setBusy(true)
    setFailure(null)
    try {
      await publicApi.cancel(token)
      setCancelled(true)
      booking.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
      setConfirming(false)
    }
  }
  const sendChange = async (zone: string) => {
    setProblem(null)
    setFailure(null)
    if (!message.trim()) return setProblem(t('pub.manage.needMessage'))
    setBusy(true)
    try {
      await publicApi.changeRequest(token, {
        message: message.trim(),
        ...(preferred ? { preferred_starts_at: zonedLocalToInstant(preferred, zone).toISOString() } : {}),
      })
      setSent(true)
      setMessage('')
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <PublicLayout>
      <h1 className="text-2xl font-semibold">{t('pub.manage.title')}</h1>
      <DataBoundary
        resource={booking}
        isEmpty={() => false}
        emptyTitle={t('pub.notFound')}
        loadFailed={t('pub.notFound')}
      >
        {(b) => {
          const zone = b.timezone ?? 'UTC'
          const open = b.status === 'PENDING' || b.status === 'CONFIRMED'
          const statusLabel = (t as (key: string) => string)(`pub.manage.statuses.${b.status}`)
          return (
            <div className="space-y-5">
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-2xl border p-4 text-sm">
                <dt className="font-medium">{t('pub.manage.status')}</dt>
                <dd aria-live="polite">{statusLabel}</dd>
                <dt className="font-medium">{t('pub.manage.branch')}</dt>
                <dd>{b.branch_name}</dd>
                <dt className="font-medium">{t('pub.manage.when')}</dt>
                <dd>
                  {formatDayIn(b.starts_at, zone, i18n.language)}, {formatTimeIn(b.starts_at, zone, i18n.language)}
                </dd>
                {b.stylist_name ? (
                  <>
                    <dt className="font-medium">{t('pub.manage.with')}</dt>
                    <dd>{b.stylist_name}</dd>
                  </>
                ) : null}
                <dt className="font-medium">{t('pub.manage.services')}</dt>
                <dd>{b.services.join(', ')}</dd>
                {b.status === 'PENDING' && b.expires_at ? (
                  <>
                    <dt className="font-medium">{t('pub.manage.heldUntil')}</dt>
                    <dd>
                      {formatDayIn(b.expires_at, zone, i18n.language)},{' '}
                      {formatTimeIn(b.expires_at, zone, i18n.language)}
                    </dd>
                  </>
                ) : null}
              </dl>
              {cancelled ? (
                <p role="status" className="flex items-center gap-2 text-sm text-primary">
                  <CheckCircle2 className="size-4" aria-hidden="true" />
                  {t('pub.manage.cancelled')}
                </p>
              ) : null}
              <FormError error={failure} />
              {open && b.can_cancel ? (
                <Button variant="outline" className="w-full" onClick={() => setConfirming(true)}>
                  {t('pub.manage.cancel')}
                </Button>
              ) : open ? (
                <p className="text-sm text-muted-foreground">{t('pub.manage.cannotCancel')}</p>
              ) : null}
              {open ? (
                <section className="space-y-3 rounded-2xl border p-4" aria-labelledby="pub-change">
                  <h2 id="pub-change" className="text-base font-medium">
                    {t('pub.manage.changeTitle')}
                  </h2>
                  <p className="text-sm text-muted-foreground">{t('pub.manage.changeHelp')}</p>
                  <FormField
                    label={t('pub.manage.message')}
                    maxLength={500}
                    value={message}
                    onChange={(event) => setMessage(event.target.value)}
                  />
                  <FormField
                    label={t('pub.manage.preferred')}
                    type="datetime-local"
                    value={preferred}
                    onChange={(event) => setPreferred(event.target.value)}
                  />
                  {problem ? (
                    <p role="alert" className="text-sm text-destructive">
                      {problem}
                    </p>
                  ) : null}
                  {sent ? (
                    <p role="status" className="text-sm text-primary">
                      {t('pub.manage.changeSent')}
                    </p>
                  ) : null}
                  <Button className="w-full" disabled={busy} onClick={() => void sendChange(zone)}>
                    {busy ? t('pub.manage.sending') : t('pub.manage.sendChange')}
                  </Button>
                </section>
              ) : null}
            </div>
          )
        }}
      </DataBoundary>
      {confirming ? (
        <ConfirmDialog
          title={t('pub.manage.cancelConfirmTitle')}
          description={t('pub.manage.cancelConfirmBody')}
          confirmLabel={t('pub.manage.cancelConfirm')}
          destructive
          onConfirm={() => cancel()}
          onClose={() => setConfirming(false)}
        />
      ) : null}
    </PublicLayout>
  )
}

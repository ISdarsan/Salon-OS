import { PageHeader } from '@/components/ui/page-header'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { portalApi } from '@/services/portalService'
import type { PrivacyRequestItem } from '@/types/portal'
import {} from './portalUi'
import { usePortalMe } from './usePortalMe'

/**
 * Consent, data access and deletion requests. All consent wording comes from the salon owner via the server: this screen
 * contains no legal text. A deletion request is a request for a person to review; nothing is deleted automatically.
 */
export function PrivacyPage() {
  const { t } = useTranslation()
  useDocumentTitle('cportal.privacyTitle')
  const format = useFormatters()
  const { organizationId } = usePortalMe()
  const [kind, setKind] = useState<'access' | 'deletion'>('access')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [withdrawing, setWithdrawing] = useState<PrivacyRequestItem | null>(null)

  const consents = useResource(
    (signal) => portalApi.consents(organizationId, signal),
    [organizationId],
    !!organizationId,
  )
  const requests = useResource(
    (signal) => portalApi.privacyRequests(organizationId, signal),
    [organizationId],
    !!organizationId,
  )

  const decide = async (versionId: string, decision: 'granted' | 'withdrawn') => {
    setFailure(null)
    try {
      await portalApi.recordConsent(organizationId, versionId, decision)
      consents.reload()
    } catch (error) {
      setFailure(error)
    }
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setFailure(null)
    try {
      await portalApi.createPrivacyRequest(organizationId, kind, note.trim() || null)
      setNote('')
      requests.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  const download = async () => {
    setFailure(null)
    try {
      const data = await portalApi.myData(organizationId)
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = 'my-data.json'
      link.click()
      URL.revokeObjectURL(link.href)
    } catch (error) {
      setFailure(error)
    }
  }

  return (
    <section className="mx-auto max-w-2xl space-y-8">
      <PageHeader title={t('cportal.privacyTitle')} description={t('cportal.privacyText')} />
      <FormError error={failure} />

      <section aria-labelledby="consent-heading" className="space-y-3">
        <h2
          id="consent-heading"
          className="flex items-center gap-2 text-lg font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
        >
          {t('cportal.consentTitle')}
        </h2>
        {consents.data?.length === 0 ? (
          <p className="rounded-2xl border bg-card p-5 shadow-card text-sm text-muted-foreground">
            {t('cportal.noConsents')}
          </p>
        ) : null}
        <ul className="space-y-3">
          {consents.data?.map((c) => (
            <li key={c.version_id} className="reveal lift space-y-2 rounded-2xl border bg-card p-5 text-sm shadow-card">
              <h3 className="font-semibold">{c.title}</h3>
              <p className="whitespace-pre-line text-muted-foreground">{c.body}</p>
              <p className="text-xs text-muted-foreground">
                {c.my_decision
                  ? t(`cportal.consentState.${c.my_decision}`, {
                      date: c.decided_at ? format.dateTime(c.decided_at) : '',
                    })
                  : t('cportal.consentState.none')}
              </p>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  disabled={c.my_decision === 'granted'}
                  onClick={() => void decide(c.version_id, 'granted')}
                >
                  {t('cportal.consentGrant')}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={c.my_decision !== 'granted'}
                  onClick={() => void decide(c.version_id, 'withdrawn')}
                >
                  {t('cportal.consentWithdraw')}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="data-heading" className="space-y-3 rounded-2xl border bg-card p-5 shadow-card">
        <h2
          id="data-heading"
          className="flex items-center gap-2 text-lg font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
        >
          {t('cportal.dataTitle')}
        </h2>
        <p className="text-sm text-muted-foreground">{t('cportal.dataText')}</p>
        <Button variant="outline" onClick={() => void download()}>
          {t('cportal.download')}
        </Button>
      </section>

      <section aria-labelledby="requests-heading" className="space-y-3">
        <h2
          id="requests-heading"
          className="flex items-center gap-2 text-lg font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
        >
          {t('cportal.requestsTitle')}
        </h2>
        <form className="space-y-3 rounded-2xl border bg-card p-5 shadow-card" onSubmit={(event) => void submit(event)}>
          <SelectField
            label={t('cportal.requestKind')}
            value={kind}
            onChange={(e) => setKind(e.target.value as 'access' | 'deletion')}
          >
            <option value="access">{t('cportal.kind.access')}</option>
            <option value="deletion">{t('cportal.kind.deletion')}</option>
          </SelectField>
          {kind === 'deletion' ? <p className="text-sm text-muted-foreground">{t('cportal.deletionNotice')}</p> : null}
          <FormField label={t('cportal.requestNote')} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" disabled={busy}>
            {busy ? t('actions.saving') : t('cportal.requestSubmit')}
          </Button>
        </form>
        {requests.data?.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('cportal.noRequests')}</p>
        ) : null}
        <ul className="space-y-2">
          {requests.data?.map((r) => (
            <li key={r.id} className="reveal space-y-1 rounded-2xl border bg-card p-4 text-sm shadow-card">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{t(`cportal.kind.${r.kind}`)}</span>
                <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium">
                  {t(`cportal.requestStatus.${r.status}`)}
                </span>
              </div>
              <p className="text-xs text-muted-foreground">{format.dateTime(r.created_at)}</p>
              {r.decision_note ? <p className="italic">“{r.decision_note}”</p> : null}
              {r.status === 'submitted' ? (
                <Button size="sm" variant="outline" onClick={() => setWithdrawing(r)}>
                  {t('cportal.requestWithdraw')}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      </section>

      {withdrawing ? (
        <ConfirmDialog
          title={t('cportal.requestWithdrawTitle')}
          confirmLabel={t('cportal.requestWithdraw')}
          destructive
          onConfirm={() => portalApi.cancelPrivacyRequest(organizationId, withdrawing.id).then(requests.reload)}
          onClose={() => setWithdrawing(null)}
        />
      ) : null}
    </section>
  )
}

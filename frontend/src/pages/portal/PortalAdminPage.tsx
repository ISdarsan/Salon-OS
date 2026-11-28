import { PageHeader } from '@/components/ui/page-header'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { portalAdminApi } from '@/services/portalService'
import type { LinkRequestItem, PrivacyRequestItem } from '@/types/portal'

/**
 * Staff view of the customer portal. Each section appears only for people who hold its permission (the server checks
 * again). Nothing here supplies legal text or retention rules: the owner writes consent texts, and approving a deletion
 * request records a decision but deletes nothing.
 */
export function PortalAdminPage() {
  const { t } = useTranslation()
  useDocumentTitle('nav.customerPortal')
  const { current } = useOrganization()
  const permissions = usePermissions()
  const organizationId = current?.id ?? ''
  return (
    <section className="space-y-8">
      <PageHeader title={t('portalAdmin.title')} description={t('portalAdmin.description')} />
      {permissions.can(Perm.ORGANIZATION_MANAGE) ? <SettingsSection organizationId={organizationId} /> : null}
      {permissions.canAnywhere(Perm.CUSTOMER_LINK) ? <LinksSection organizationId={organizationId} /> : null}
      {permissions.can(Perm.PRIVACY_MANAGE) ? <ConsentSection organizationId={organizationId} /> : null}
      {permissions.can(Perm.PRIVACY_READ) ? (
        <PrivacySection organizationId={organizationId} canDecide={permissions.can(Perm.PRIVACY_MANAGE)} />
      ) : null}
    </section>
  )
}

function SettingsSection({ organizationId }: { organizationId: string }) {
  const { t } = useTranslation()
  const settings = useResource((signal) => portalAdminApi.settings(organizationId, signal), [organizationId])
  const [open, setOpen] = useState<boolean | null>(null)
  const [slot, setSlot] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const [saved, setSaved] = useState(false)
  const registration = open ?? settings.data?.self_registration_enabled ?? false
  const slotText = slot ?? (settings.data?.slot_minutes ? String(settings.data.slot_minutes) : '')

  const save = async (event: FormEvent) => {
    event.preventDefault()
    setFailure(null)
    setSaved(false)
    try {
      await portalAdminApi.saveSettings(organizationId, {
        self_registration_enabled: registration,
        slot_minutes: slotText.trim() ? Number(slotText) : null,
      })
      setSaved(true)
      settings.reload()
    } catch (error) {
      setFailure(error)
    }
  }
  return (
    <section aria-labelledby="settings-heading" className="reveal space-y-3 rounded-2xl border bg-card p-5 shadow-card">
      <h2
        id="settings-heading"
        className="flex items-center gap-2 text-base font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
      >
        {t('portalAdmin.settings')}
      </h2>
      <form className="max-w-md space-y-3" onSubmit={(event) => void save(event)}>
        <CheckField
          label={t('portalAdmin.registration')}
          checked={registration}
          onChange={(e) => setOpen(e.target.checked)}
        />
        <p className="text-xs text-muted-foreground">{t('portalAdmin.registrationHelp')}</p>
        <FormField
          label={t('portalAdmin.slotMinutes')}
          inputMode="numeric"
          value={slotText}
          onChange={(e) => setSlot(e.target.value)}
        />
        <p className="text-xs text-muted-foreground">{t('portalAdmin.slotHelp')}</p>
        <FormError error={failure} />
        {saved ? (
          <p role="status" className="text-sm font-medium">
            {t('portalAdmin.saved')}
          </p>
        ) : null}
        <Button type="submit" variant="outline">
          {t('actions.save')}
        </Button>
      </form>
    </section>
  )
}

function LinksSection({ organizationId }: { organizationId: string }) {
  const { t } = useTranslation()
  const requests = useResource((signal) => portalAdminApi.linkRequests(organizationId, signal), [organizationId])
  const [rejecting, setRejecting] = useState<LinkRequestItem | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const approve = async (request: LinkRequestItem, customerId: string) => {
    setFailure(null)
    try {
      await portalAdminApi.decideLink(organizationId, request.id, { approve: true, customer_id: customerId })
      requests.reload()
    } catch (error) {
      setFailure(error)
    }
  }
  return (
    <section aria-labelledby="links-heading" className="reveal space-y-3 rounded-2xl border bg-card p-5 shadow-card">
      <h2
        id="links-heading"
        className="flex items-center gap-2 text-base font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
      >
        {t('portalAdmin.links')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('portalAdmin.linksHelp')}</p>
      {requests.data?.length === 0 ? <p className="text-sm text-muted-foreground">{t('portalAdmin.noLinks')}</p> : null}
      <ul className="space-y-3">
        {requests.data?.map((r) => (
          <li key={r.id} className="space-y-2 rounded-xl bg-muted/40 p-3 text-sm ring-1 ring-border">
            <p className="font-medium">
              {r.requester_name ?? t('portalAdmin.unnamed')} · {r.requester_email}
            </p>
            <p className="text-muted-foreground">{t('portalAdmin.candidates', { count: r.candidate_count })}</p>
            <ul className="space-y-1">
              {r.candidates.map((c) => (
                <li
                  key={c.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-muted px-3 py-2"
                >
                  <span>
                    {c.full_name}
                    {c.phone ? ` · ${c.phone}` : ''}
                    {c.email ? ` · ${c.email}` : ''}
                  </span>
                  <Button size="sm" onClick={() => void approve(r, c.id)}>
                    {t('portalAdmin.linkThis')}
                  </Button>
                </li>
              ))}
            </ul>
            <Button size="sm" variant="outline" onClick={() => setRejecting(r)}>
              {t('portalAdmin.notThem')}
            </Button>
          </li>
        ))}
      </ul>
      <FormError error={failure} />
      {rejecting ? (
        <ConfirmDialog
          title={t('portalAdmin.rejectLinkTitle')}
          description={t('portalAdmin.rejectLinkHelp')}
          confirmLabel={t('portalAdmin.notThem')}
          askReason
          onConfirm={(note) =>
            portalAdminApi
              .decideLink(organizationId, rejecting.id, { approve: false, ...(note ? { note } : {}) })
              .then(requests.reload)
          }
          onClose={() => setRejecting(null)}
        />
      ) : null}
    </section>
  )
}

function ConsentSection({ organizationId }: { organizationId: string }) {
  const { t } = useTranslation()
  const versions = useResource((signal) => portalAdminApi.versions(organizationId, signal), [organizationId])
  const [purpose, setPurpose] = useState('')
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [failure, setFailure] = useState<unknown>(null)
  const run = async (action: () => Promise<unknown>) => {
    setFailure(null)
    try {
      await action()
      versions.reload()
    } catch (error) {
      setFailure(error)
    }
  }
  const create = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      await portalAdminApi.createVersion(organizationId, {
        purpose: purpose.trim(),
        title: title.trim(),
        body: body.trim(),
      })
      setPurpose('')
      setTitle('')
      setBody('')
    })
  }
  return (
    <section
      aria-labelledby="consent-admin-heading"
      className="reveal space-y-3 rounded-2xl border bg-card p-5 shadow-card"
    >
      <h2
        id="consent-admin-heading"
        className="flex items-center gap-2 text-base font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
      >
        {t('portalAdmin.consent')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('portalAdmin.consentHelp')}</p>
      {versions.data?.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('portalAdmin.noConsent')}</p>
      ) : null}
      <ul className="space-y-2">
        {versions.data?.map((v) => (
          <li key={v.id} className="space-y-1 rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">
                {v.title} · {v.purpose} v{v.version}
              </span>
              <span className="rounded-full border px-2 py-0.5 text-xs">
                {t(`portalAdmin.versionStatus.${v.status}`)}
              </span>
            </div>
            <p className="whitespace-pre-line text-muted-foreground">{v.body}</p>
            <div className="flex gap-2">
              {v.status === 'draft' ? (
                <Button size="sm" onClick={() => void run(() => portalAdminApi.publishVersion(organizationId, v.id))}>
                  {t('portalAdmin.publish')}
                </Button>
              ) : null}
              {v.status === 'published' ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void run(() => portalAdminApi.retireVersion(organizationId, v.id))}
                >
                  {t('portalAdmin.retire')}
                </Button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
      <form className="max-w-xl space-y-3" onSubmit={create}>
        <FormField
          label={t('portalAdmin.purpose')}
          value={purpose}
          placeholder="marketing"
          onChange={(e) => setPurpose(e.target.value)}
        />
        <FormField label={t('portalAdmin.versionTitle')} value={title} onChange={(e) => setTitle(e.target.value)} />
        <div className="space-y-1.5">
          <label htmlFor="consent-body" className="text-sm font-medium">
            {t('portalAdmin.versionBody')}
          </label>
          <textarea
            id="consent-body"
            rows={5}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm"
          />
        </div>
        <Button type="submit" variant="outline" disabled={!purpose.trim() || !title.trim() || !body.trim()}>
          {t('portalAdmin.createDraft')}
        </Button>
      </form>
      <FormError error={failure} />
    </section>
  )
}

const NEXT: Record<string, string[]> = {
  submitted: ['in_review', 'rejected'],
  in_review: ['approved', 'rejected'],
  approved: ['fulfilled'],
}

function PrivacySection({ organizationId, canDecide }: { organizationId: string; canDecide: boolean }) {
  const { t } = useTranslation()
  const format = useFormatters()
  const requests = useResource((signal) => portalAdminApi.privacyRequests(organizationId, signal), [organizationId])
  const [deciding, setDeciding] = useState<{ request: PrivacyRequestItem; status: string } | null>(null)
  return (
    <section
      aria-labelledby="privacy-admin-heading"
      className="reveal space-y-3 rounded-2xl border bg-card p-5 shadow-card"
    >
      <h2
        id="privacy-admin-heading"
        className="flex items-center gap-2 text-base font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']"
      >
        {t('portalAdmin.privacy')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('portalAdmin.privacyHelp')}</p>
      {requests.data?.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('portalAdmin.noPrivacy')}</p>
      ) : null}
      <ul className="space-y-2">
        {requests.data?.map((r) => (
          <li key={r.id} className="space-y-1 rounded-xl bg-muted/40 p-3 ring-1 ring-border text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">
                {r.customer_name} · {t(`cportal.kind.${r.kind}`)}
              </span>
              <span className="rounded-full border px-2 py-0.5 text-xs">{t(`cportal.requestStatus.${r.status}`)}</span>
            </div>
            <p className="text-xs text-muted-foreground">{format.dateTime(r.created_at)}</p>
            {r.customer_note ? <p>“{r.customer_note}”</p> : null}
            {canDecide && NEXT[r.status] ? (
              <div className="flex flex-wrap gap-2">
                {NEXT[r.status]?.map((status) => (
                  <Button key={status} size="sm" variant="outline" onClick={() => setDeciding({ request: r, status })}>
                    {t(`portalAdmin.decide.${status}` as never)}
                  </Button>
                ))}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {deciding ? (
        <ConfirmDialog
          title={t(`portalAdmin.decide.${deciding.status}` as never)}
          description={deciding.request.kind === 'deletion' ? t('portalAdmin.deletionWarning') : undefined}
          confirmLabel={t(`portalAdmin.decide.${deciding.status}` as never)}
          askReason
          reasonRequired={deciding.status === 'rejected'}
          reasonLabel={t('portalAdmin.decisionNote')}
          onConfirm={(note) =>
            portalAdminApi
              .decidePrivacy(organizationId, deciding.request.id, deciding.status, note || null)
              .then(requests.reload)
          }
          onClose={() => setDeciding(null)}
        />
      ) : null}
    </section>
  )
}

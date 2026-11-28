import { useState, type FormEvent } from 'react'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { useFb } from '@/components/complaints/useFb'
import { useKept } from '@/components/complaints/useKept'
import { FormField } from '@/components/forms/FormField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { Perm } from '@/lib/permissions'
import { feedbackApi } from '@/services/feedbackService'
import type { ComplaintCategory, FeedbackSettings } from '@/types/feedback'

/** Owner: the external public-review link (offered to every customer alike), the reopen window and the categories. */
export function FeedbackSettingsPage() {
  const { t } = useFb()
  useDocumentTitle('feedback.nav.settings')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const permissions = usePermissions()
  const settings = useResource((signal) => feedbackApi.settings(org, signal), [org], !!org)
  const shown = useKept(settings.data) // the forms stay mounted while they reload, so "Saved." is not lost
  const categories = useResource((signal) => feedbackApi.categories(org, signal), [org], !!org)
  const shownCategories = useKept(categories.data)
  return (
    <section className="space-y-6">
      <PageHeader title={t('feedback.settings.title')} description={t('feedback.settings.description')} />
      {shown && !settings.error ? (
        <LinkForms org={org} settings={shown} onSaved={settings.reload} />
      ) : (
        <DataBoundary
          resource={settings}
          isEmpty={() => false}
          emptyTitle={t('feedback.settings.title')}
          loadFailed={t('feedback.common.loadFailed')}
        >
          {(s) => <LinkForms org={org} settings={s} onSaved={settings.reload} />}
        </DataBoundary>
      )}
      {permissions.canAnywhere(Perm.COMPLAINT_CATEGORY_MANAGE) ? (
        <CategoryManager org={org} categories={shownCategories ?? []} onChanged={categories.reload} />
      ) : null}
    </section>
  )
}

function LinkForms({ org, settings, onSaved }: { org: string; settings: FeedbackSettings; onSaved: () => void }) {
  const { t } = useFb()
  const [url, setUrl] = useState(settings.public_review_url ?? '')
  const [days, setDays] = useState(String(settings.complaint_reopen_days))
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      await feedbackApi.saveSettings(org, {
        public_review_url: url.trim() || null,
        complaint_reopen_days: Number(days),
      })
      onSaved()
    })
  }
  return (
    <div className="space-y-6">
      <form className="max-w-xl space-y-3 rounded-2xl border bg-card p-5 shadow-card" onSubmit={submit}>
        <FormField
          label={t('feedback.settings.publicLink')}
          type="url"
          inputMode="url"
          placeholder="https://"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <p className="text-xs text-muted-foreground">{t('feedback.settings.publicLinkHelp')}</p>
        <FormField
          label={t('feedback.settings.reopenDays')}
          inputMode="numeric"
          value={days}
          onChange={(e) => setDays(e.target.value)}
          required
        />
        <FormError error={act.failure} />
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={act.busy}>
            {act.busy ? t('feedback.common.working') : t('feedback.settings.saveLinks')}
          </Button>
          {act.done ? <span role="status">{t('feedback.common.saved')}</span> : null}
        </div>
      </form>
      <div className="max-w-xl space-y-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']">
          {t('feedback.settings.branchLinks')}
        </h2>
        <p className="text-sm text-muted-foreground">{t('feedback.settings.branchLinksHelp')}</p>
        {settings.branches.map((b) => (
          <BranchLinkForm
            key={`${b.branch_id}:${b.public_review_url ?? ''}`}
            org={org}
            branchId={b.branch_id}
            name={b.branch_name}
            value={b.public_review_url ?? ''}
            onSaved={onSaved}
          />
        ))}
      </div>
    </div>
  )
}

function BranchLinkForm({
  org,
  branchId,
  name,
  value,
  onSaved,
}: {
  org: string
  branchId: string
  name: string
  value: string
  onSaved: () => void
}) {
  const { t } = useFb()
  const [url, setUrl] = useState(value)
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      await feedbackApi.saveBranchLink(org, branchId, url.trim() || null)
      onSaved()
    })
  }
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={submit}>
      <div className="min-w-0 flex-1 basis-64">
        <FormField
          label={name}
          type="url"
          inputMode="url"
          placeholder="https://"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
      </div>
      <Button type="submit" variant="outline" disabled={act.busy}>
        {act.busy ? t('feedback.common.working') : t('feedback.settings.saveBranchLink')}
      </Button>
      <FormError error={act.failure} />
    </form>
  )
}

function CategoryManager({
  org,
  categories,
  onChanged,
}: {
  org: string
  categories: ComplaintCategory[]
  onChanged: () => void
}) {
  const { t } = useFb()
  const [name, setName] = useState('')
  const add = useAction()
  const toggle = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void add.run(async () => {
      await feedbackApi.createCategory(org, { name: name.trim() })
      setName('')
      onChanged()
    })
  }
  return (
    <div className="max-w-xl space-y-3">
      <h2 className="flex items-center gap-2 text-lg font-semibold before:h-4 before:w-1 before:rounded-full before:bg-[var(--copper)] before:content-['']">
        {t('feedback.settings.categories')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('feedback.settings.categoriesHelp')}</p>
      <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-card">
        {categories.map((c) => (
          <li key={c.id} className="flex items-center justify-between gap-3 p-3 text-sm">
            <span>
              {c.name}
              {!c.is_active ? ` · ${t('feedback.settings.inactive')}` : ''}
            </span>
            <Button
              size="sm"
              variant="outline"
              disabled={toggle.busy}
              onClick={() =>
                void toggle.run(async () => {
                  await feedbackApi.updateCategory(org, c.id, { is_active: !c.is_active })
                  onChanged()
                })
              }
            >
              {c.is_active ? t('feedback.settings.deactivate') : t('feedback.settings.activate')}
            </Button>
          </li>
        ))}
      </ul>
      <FormError error={toggle.failure} />
      <form className="flex flex-wrap items-end gap-2" onSubmit={submit}>
        <div className="min-w-0 flex-1 basis-56">
          <FormField
            label={t('feedback.settings.newCategory')}
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            maxLength={120}
          />
        </div>
        <Button type="submit" disabled={add.busy || !name.trim()}>
          {t('feedback.settings.addCategory')}
        </Button>
      </form>
      <FormError error={add.failure} />
    </div>
  )
}

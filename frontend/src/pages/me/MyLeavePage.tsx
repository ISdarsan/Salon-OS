import { PageHeader } from '@/components/ui/page-header'
import { CalendarOff } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { LeaveStatusBadge } from '@/components/LeaveStatusBadge'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateKey } from '@/lib/datetime'
import { leaveApi } from '@/services/phase4Service'
import type { LeaveRequest } from '@/types/api'

export function MyLeavePage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.myLeave')
  const { current } = useOrganization()
  const organizationId = current?.id ?? ''
  const [typeId, setTypeId] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [reason, setReason] = useState('')
  const [attachment, setAttachment] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [cancelling, setCancelling] = useState<LeaveRequest | null>(null)

  const types = useResource((signal) => leaveApi.types(organizationId, signal), [organizationId], !!organizationId)
  const mine = useResource(
    (signal) => leaveApi.list(organizationId, { mine: 'true', limit: 50 }, signal),
    [organizationId],
    !!organizationId,
  )
  const chosenType = types.data?.find((type) => type.id === typeId)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!typeId || !start || !end) return setProblem(t('myLeave.errors.required'))
    if (end < start) return setProblem(t('myLeave.errors.order'))
    if (chosenType?.requires_attachment && !attachment.trim()) return setProblem(t('myLeave.errors.attachment'))
    setProblem(null)
    setBusy(true)
    setFailure(null)
    try {
      await leaveApi.submit(organizationId, {
        leave_type_id: typeId,
        start_date: start,
        end_date: end,
        reason: reason.trim() || null,
        attachment_reference: attachment.trim() || null,
      })
      setStart('')
      setEnd('')
      setReason('')
      setAttachment('')
      mine.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="mx-auto max-w-xl space-y-6">
      <PageHeader title={t('myLeave.title')} description={t('myLeave.description')} />

      <form
        className="space-y-4 rounded-2xl border p-5"
        onSubmit={(event) => void submit(event)}
        noValidate
        aria-label={t('myLeave.apply')}
      >
        <h2 className="text-base font-medium">{t('myLeave.apply')}</h2>
        {types.data?.length === 0 ? <p className="text-sm text-muted-foreground">{t('myLeave.noTypes')}</p> : null}
        <SelectField label={t('myLeave.type')} value={typeId} onChange={(e) => setTypeId(e.target.value)}>
          <option value="">{t('actions.choose')}</option>
          {types.data?.map((type) => (
            <option key={type.id} value={type.id}>
              {type.name}
            </option>
          ))}
        </SelectField>
        <div className="grid grid-cols-2 gap-3">
          <FormField label={t('myLeave.from')} type="date" value={start} onChange={(e) => setStart(e.target.value)} />
          <FormField label={t('myLeave.to')} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
        <FormField label={t('myLeave.reason')} value={reason} onChange={(e) => setReason(e.target.value)} />
        <FormField label={t('myLeave.attachment')} value={attachment} onChange={(e) => setAttachment(e.target.value)} />
        <p className="text-xs text-muted-foreground">{t('myLeave.attachmentHelp')}</p>
        {problem ? (
          <p role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        ) : null}
        <FormError error={failure} />
        <Button type="submit" disabled={busy}>
          {busy ? t('actions.saving') : t('myLeave.submit')}
        </Button>
      </form>

      <section aria-labelledby="leave-history" className="space-y-2">
        <h2 id="leave-history" className="text-base font-medium">
          {t('myLeave.history')}
        </h2>
        <DataBoundary
          resource={mine}
          isEmpty={(page) => page.items.length === 0}
          emptyIcon={CalendarOff}
          notFoundAsEmpty
          emptyTitle={t('myLeave.emptyTitle')}
          emptyDescription={t('myDay.noStaffRecord')}
          loadFailed={t('leave.loadFailed')}
        >
          {(page) => (
            <ul className="space-y-2">
              {page.items.map((r) => (
                <li key={r.id} className="space-y-1 rounded-2xl border bg-card p-5 shadow-card text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{r.leave_type_name}</span>
                    <LeaveStatusBadge status={r.status} />
                  </div>
                  <p>
                    {formatDateKey(r.start_date, i18n.language)}
                    {r.end_date !== r.start_date ? ` – ${formatDateKey(r.end_date, i18n.language)}` : ''}
                  </p>
                  {r.manager_comment ? <p className="italic">“{r.manager_comment}”</p> : null}
                  {r.status === 'PENDING' || r.status === 'APPROVED' ? (
                    <Button size="sm" variant="outline" onClick={() => setCancelling(r)}>
                      {t('myLeave.cancel')}
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </DataBoundary>
      </section>

      {cancelling ? (
        <ConfirmDialog
          title={t('myLeave.cancelTitle')}
          description={t('myLeave.cancelHelp')}
          confirmLabel={t('myLeave.cancel')}
          destructive
          onConfirm={() => leaveApi.cancel(organizationId, cancelling.id).then(mine.reload)}
          onClose={() => setCancelling(null)}
        />
      ) : null}
    </section>
  )
}

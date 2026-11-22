import { ExternalLink, MessageSquareWarning, Star } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { ComplaintStatusBadge, Stars, StarPicker, TextArea } from '@/components/complaints/shared'
import { useFb } from '@/components/complaints/useFb'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Button, buttonVariants } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { SectionHeading } from '@/components/ui/surface'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useAction } from '@/components/inventory/useAction'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { cn } from '@/lib/utils'
import { feedbackApi } from '@/services/feedbackService'
import { portalApi } from '@/services/portalService'
import type { EligibleAppointment, PortalComplaint, PortalReview } from '@/types/feedback'
import { usePortalMe } from './usePortalMe'

type Tab = 'reviews' | 'complaints'

/**
 * The customer's feedback: reviews of completed visits and private complaints. Reviews and complaints are separate:
 * a complaint never becomes a review, and the public-review link is offered to everyone, whatever they rated.
 */
export function FeedbackPage() {
  const { t } = useFb()
  useDocumentTitle('feedback.customer.title')
  const { organizationId } = usePortalMe()
  const [params, setParams] = useSearchParams()
  const tab: Tab = params.get('tab') === 'complaints' ? 'complaints' : 'reviews'
  const choose = (next: Tab) => setParams(next === 'reviews' ? {} : { tab: next }, { replace: true })

  return (
    <section className="space-y-5">
      <PageHeader title={t('feedback.customer.title')} description={t('feedback.customer.description')} />
      <div
        role="tablist"
        aria-label={t('feedback.customer.tabs')}
        className="flex w-full gap-1 rounded-2xl bg-sunken p-1 sm:w-fit"
      >
        {(['reviews', 'complaints'] as const).map((id) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => choose(id)}
            className={cn(
              'press min-h-11 flex-1 rounded-xl px-5 text-sm font-medium transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:flex-none',
              tab === id
                ? 'bg-primary text-primary-foreground shadow-card'
                : 'text-muted-foreground hover:bg-card/70 hover:text-foreground',
            )}
          >
            {id === 'reviews' ? t('feedback.customer.tabReviews') : t('feedback.customer.tabComplaints')}
          </button>
        ))}
      </div>
      {organizationId ? (
        tab === 'reviews' ? (
          <ReviewsPanel org={organizationId} />
        ) : (
          <ComplaintsPanel org={organizationId} />
        )
      ) : null}
    </section>
  )
}

// ===================================================================================================== reviews
function ReviewsPanel({ org }: { org: string }) {
  const { t } = useFb()
  const format = useFormatters()
  const link = useResource((signal) => feedbackApi.reviewLink(org, undefined, signal), [org])
  const eligible = useResource((signal) => feedbackApi.eligible(org, signal), [org])
  const mine = useResource((signal) => feedbackApi.myReviews(org, signal), [org])
  const [rating, setRating] = useState<EligibleAppointment | null>(null)
  const [editing, setEditing] = useState<PortalReview | null>(null)
  const [withdrawing, setWithdrawing] = useState<PortalReview | null>(null)
  const reload = () => {
    eligible.reload()
    mine.reload()
  }

  return (
    <div className="space-y-6">
      {link.data?.url ? (
        <div className="space-y-2 rounded-2xl border bg-card p-4">
          <h2 className="font-semibold">{t('feedback.customer.publicTitle')}</h2>
          <p className="text-sm text-muted-foreground">{t('feedback.customer.publicBody')}</p>
          <a
            href={link.data.url}
            target="_blank"
            rel="noopener noreferrer"
            className={buttonVariants({ variant: 'outline', size: 'lg' })}
          >
            <ExternalLink aria-hidden="true" /> {t('feedback.customer.publicLink')}
          </a>
        </div>
      ) : null}

      <div className="space-y-3">
        <SectionHeading>{t('feedback.customer.toReview')}</SectionHeading>
        <DataBoundary
          resource={eligible}
          isEmpty={(rows) => rows.length === 0}
          emptyIcon={Star}
          emptyTitle={t('feedback.customer.toReviewEmpty')}
          loadFailed={t('feedback.common.loadFailed')}
        >
          {(rows) => (
            <ul className="space-y-2">
              {rows.map((a) => (
                <li
                  key={a.appointment_id}
                  className="reveal lift flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-card p-4 shadow-card"
                >
                  <div className="text-sm">
                    <p className="font-medium">{format.dateTime(a.starts_at)}</p>
                    <p className="text-muted-foreground">
                      {a.branch_name}
                      {a.services.length ? ` · ${a.services.join(', ')}` : ''}
                      {a.staff_name ? ` · ${a.staff_name}` : ''}
                    </p>
                  </div>
                  <Button onClick={() => setRating(a)}>{t('feedback.customer.rate')}</Button>
                </li>
              ))}
            </ul>
          )}
        </DataBoundary>
      </div>

      <div className="space-y-3">
        <SectionHeading>{t('feedback.customer.myReviews')}</SectionHeading>
        <DataBoundary
          resource={mine}
          isEmpty={(rows) => rows.length === 0}
          emptyIcon={Star}
          emptyTitle={t('feedback.customer.myReviewsEmpty')}
          loadFailed={t('feedback.common.loadFailed')}
        >
          {(rows) => (
            <ul className="space-y-3">
              {rows.map((r) => (
                <li key={r.id} className="reveal space-y-2 rounded-2xl border bg-card p-4 text-sm shadow-card">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Stars value={r.rating} />
                    <span className="text-muted-foreground">{format.dateTime(r.created_at)}</span>
                  </div>
                  <p className="text-muted-foreground">
                    {r.branch_name}
                    {r.service_name ? ` · ${r.service_name}` : ''}
                    {r.staff_name ? ` · ${r.staff_name}` : ''}
                  </p>
                  {r.feedback ? <p>{r.feedback}</p> : null}
                  {r.withdrawn ? <p className="font-medium">{t('feedback.customer.withdrawn')}</p> : null}
                  {r.edited_at ? (
                    <p className="text-muted-foreground">
                      {t('feedback.customer.edited', { rating: r.original_rating })}
                    </p>
                  ) : null}
                  {r.responses.map((x) => (
                    <div key={x.created_at} className="rounded-lg bg-muted p-3">
                      <p className="text-xs font-medium">{t('feedback.customer.salonReplied')}</p>
                      <p>{x.body}</p>
                    </div>
                  ))}
                  {r.can_edit || !r.withdrawn ? (
                    <div className="flex flex-wrap items-center gap-2">
                      {r.can_edit ? (
                        <Button size="sm" variant="outline" onClick={() => setEditing(r)}>
                          {t('feedback.customer.edit')}
                        </Button>
                      ) : null}
                      {!r.withdrawn ? (
                        <Button size="sm" variant="ghost" onClick={() => setWithdrawing(r)}>
                          {t('feedback.customer.withdraw')}
                        </Button>
                      ) : null}
                      {r.can_edit && r.edit_until ? (
                        <span className="text-xs text-muted-foreground">
                          {t('feedback.customer.editUntil', { when: format.dateTime(r.edit_until) })}
                        </span>
                      ) : null}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </DataBoundary>
      </div>

      {rating ? (
        <ReviewSheet
          title={t('feedback.customer.reviewTitle')}
          description={`${format.dateTime(rating.starts_at)} · ${rating.branch_name}`}
          initial={{ rating: 0, feedback: '' }}
          submitLabel={t('feedback.customer.submitReview')}
          onSubmit={(value) =>
            feedbackApi.submitReview(org, {
              appointment_id: rating.appointment_id,
              rating: value.rating,
              ...(value.feedback ? { feedback: value.feedback } : {}),
            })
          }
          onClose={() => setRating(null)}
          onDone={reload}
        />
      ) : null}
      {editing ? (
        <ReviewSheet
          title={t('feedback.customer.edit')}
          description={t('feedback.customer.editHelp')}
          initial={{ rating: editing.rating, feedback: editing.feedback ?? '' }}
          submitLabel={t('feedback.customer.saveEdit')}
          onSubmit={(value) =>
            feedbackApi.editReview(org, editing.id, {
              rating: value.rating,
              ...(value.feedback ? { feedback: value.feedback } : {}),
            })
          }
          onClose={() => setEditing(null)}
          onDone={reload}
        />
      ) : null}
      {withdrawing ? (
        <ConfirmDialog
          title={t('feedback.customer.withdrawTitle')}
          description={t('feedback.customer.withdrawBody')}
          confirmLabel={t('feedback.customer.withdraw')}
          destructive
          onConfirm={async () => {
            await feedbackApi.withdrawReview(org, withdrawing.id)
            reload()
          }}
          onClose={() => setWithdrawing(null)}
        />
      ) : null}
    </div>
  )
}

function ReviewSheet({
  title,
  description,
  initial,
  submitLabel,
  onSubmit,
  onClose,
  onDone,
}: {
  title: string
  description: string
  initial: { rating: number; feedback: string }
  submitLabel: string
  onSubmit: (value: { rating: number; feedback: string }) => Promise<unknown>
  onClose: () => void
  onDone: () => void
}) {
  const { t } = useFb()
  const [rating, setRating] = useState(initial.rating)
  const [feedback, setFeedback] = useState(initial.feedback)
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (rating < 1) return
    void act.run(async () => {
      await onSubmit({ rating, feedback: feedback.trim() })
      onDone()
      onClose()
    })
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side="bottom"
        className="mx-auto max-h-[90svh] w-full max-w-lg overflow-y-auto rounded-t-xl sm:max-w-lg"
      >
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription>{description}</SheetDescription>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-4" onSubmit={submit}>
          <StarPicker label={t('feedback.customer.yourRating')} value={rating} onChange={setRating} />
          <TextArea
            label={t('feedback.customer.feedbackOptional')}
            value={feedback}
            onChange={setFeedback}
            maxLength={4000}
          />
          <FormError error={act.failure} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('feedback.common.cancel')}
            </Button>
            <Button type="submit" disabled={act.busy || rating < 1}>
              {act.busy ? t('feedback.common.working') : submitLabel}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

// ================================================================================================= complaints
function ComplaintsPanel({ org }: { org: string }) {
  const { t } = useFb()
  const format = useFormatters()
  const list = useResource((signal) => feedbackApi.myComplaints(org, signal), [org])
  const [creating, setCreating] = useState(false)
  const [opened, setOpened] = useState<PortalComplaint | null>(null)
  // the freshest copy of the open complaint; while the list reloads the last one stays on screen
  const open = list.data?.find((c) => c.id === opened?.id) ?? opened

  return (
    <div className="space-y-4">
      <div>
        <Button onClick={() => setCreating(true)}>{t('feedback.myComplaints.new')}</Button>
      </div>
      <DataBoundary
        resource={list}
        isEmpty={(rows) => rows.length === 0}
        emptyIcon={MessageSquareWarning}
        emptyTitle={t('feedback.myComplaints.empty')}
        loadFailed={t('feedback.common.loadFailed')}
      >
        {(rows) => (
          <ul className="space-y-2">
            {rows.map((c) => (
              <li
                key={c.id}
                className="reveal lift flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-card p-4 shadow-card"
              >
                <div className="min-w-0 flex-1 basis-48 text-sm">
                  <p className="font-medium">{c.subject}</p>
                  <p className="text-muted-foreground">
                    {c.category_name} · {c.branch_name} ·{' '}
                    {t('feedback.myComplaints.submittedOn', { when: format.dateTime(c.submitted_at) })}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <ComplaintStatusBadge status={c.status} />
                  <Button size="sm" variant="outline" onClick={() => setOpened(c)}>
                    {t('feedback.myComplaints.open')}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </DataBoundary>
      {creating ? (
        <NewComplaintSheet
          org={org}
          onClose={() => setCreating(false)}
          onDone={(created) => {
            list.reload()
            setOpened(created)
          }}
        />
      ) : null}
      {open ? (
        <ComplaintSheet org={org} complaint={open} onClose={() => setOpened(null)} onChanged={list.reload} />
      ) : null}
    </div>
  )
}

function NewComplaintSheet({
  org,
  onClose,
  onDone,
}: {
  org: string
  onClose: () => void
  onDone: (created: PortalComplaint) => void
}) {
  const { t } = useFb()
  const format = useFormatters()
  const categories = useResource((signal) => feedbackApi.portalCategories(org, signal), [org])
  const branches = useResource((signal) => portalApi.branches(org, signal), [org])
  const visits = useResource((signal) => portalApi.appointments(org, 'history', signal), [org])
  const [categoryId, setCategoryId] = useState('')
  const [branchId, setBranchId] = useState('')
  const [visitId, setVisitId] = useState('')
  const [subject, setSubject] = useState('')
  const [description, setDescription] = useState('')
  const act = useAction()
  const category = categoryId || categories.data?.[0]?.id || ''
  const branch = branchId || branches.data?.[0]?.id || ''
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      const created = await feedbackApi.submitComplaint(org, {
        category_id: category,
        subject: subject.trim(),
        description: description.trim(),
        ...(visitId ? { appointment_id: visitId } : { branch_id: branch }),
      })
      onDone(created)
      onClose()
    })
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t('feedback.myComplaints.newTitle')}</SheetTitle>
          <SheetDescription>{t('feedback.myComplaints.newHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-3 px-4 pb-4" onSubmit={submit}>
          <SelectField
            label={t('feedback.myComplaints.category')}
            value={category}
            onChange={(e) => setCategoryId(e.target.value)}
            required
          >
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectField>
          <SelectField
            label={t('feedback.myComplaints.relatedVisit')}
            value={visitId}
            onChange={(e) => setVisitId(e.target.value)}
          >
            <option value="">{t('feedback.myComplaints.noVisit')}</option>
            {visits.data?.items.map((v) => (
              <option key={v.id} value={v.id}>
                {format.dateTime(v.starts_at)} · {v.branch_name}
              </option>
            ))}
          </SelectField>
          {!visitId ? (
            <SelectField
              label={t('feedback.myComplaints.branch')}
              value={branch}
              onChange={(e) => setBranchId(e.target.value)}
              required
            >
              {branches.data?.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </SelectField>
          ) : null}
          <FormField
            label={t('feedback.myComplaints.subject')}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            minLength={3}
            maxLength={200}
            required
          />
          <TextArea
            label={t('feedback.myComplaints.description')}
            value={description}
            onChange={setDescription}
            required
            maxLength={4000}
          />
          <FormError error={act.failure} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('feedback.common.cancel')}
            </Button>
            <Button type="submit" disabled={act.busy || !category || (!visitId && !branch)}>
              {act.busy ? t('feedback.common.working') : t('feedback.myComplaints.submit')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

function ComplaintSheet({
  org,
  complaint,
  onClose,
  onChanged,
}: {
  org: string
  complaint: PortalComplaint
  onClose: () => void
  onChanged: () => void
}) {
  const { t } = useFb()
  const format = useFormatters()
  const [reply, setReply] = useState('')
  const [reopening, setReopening] = useState(false)
  const act = useAction()
  const send = (event: FormEvent) => {
    event.preventDefault()
    if (!reply.trim()) return
    void act.run(async () => {
      await feedbackApi.replyToComplaint(org, complaint.id, reply.trim())
      setReply('')
      onChanged()
    })
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{complaint.subject}</SheetTitle>
          <SheetDescription>
            {complaint.category_name} · {complaint.branch_name} ·{' '}
            {t('feedback.myComplaints.submittedOn', { when: format.dateTime(complaint.submitted_at) })}
          </SheetDescription>
        </SheetHeader>
        <div className="space-y-4 px-4 pb-4 text-sm">
          <ComplaintStatusBadge status={complaint.status} />
          <p className="whitespace-pre-wrap">{complaint.description}</p>
          {complaint.resolution_notes ? (
            <div className="rounded-lg border bg-muted p-3">
              <p className="text-xs font-medium">{t('feedback.myComplaints.resolution')}</p>
              <p className="whitespace-pre-wrap">{complaint.resolution_notes}</p>
            </div>
          ) : null}
          <div className="space-y-2">
            <h3 className="font-semibold">{t('feedback.myComplaints.conversation')}</h3>
            {complaint.messages.length === 0 ? (
              <p className="text-muted-foreground">{t('feedback.myComplaints.noMessages')}</p>
            ) : (
              <ul className="space-y-2">
                {complaint.messages.map((m) => (
                  <li key={m.id} className={cn('rounded-lg p-3', m.mine ? 'bg-primary/10' : 'bg-muted')}>
                    <p className="text-xs font-medium">
                      {m.mine ? t('feedback.myComplaints.you') : t('feedback.myComplaints.team')} ·{' '}
                      {format.dateTime(m.created_at)}
                    </p>
                    <p className="whitespace-pre-wrap">{m.body}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {complaint.can_reply ? (
            <form className="space-y-2" onSubmit={send}>
              <TextArea
                label={t('feedback.myComplaints.replyLabel')}
                value={reply}
                onChange={setReply}
                rows={3}
                maxLength={4000}
              />
              <FormError error={act.failure} />
              <Button type="submit" disabled={act.busy || !reply.trim()}>
                {act.busy ? t('feedback.common.working') : t('feedback.myComplaints.reply')}
              </Button>
            </form>
          ) : (
            <p role="status" className="text-muted-foreground">
              {t('feedback.myComplaints.closedNote')}
            </p>
          )}
          {complaint.can_reopen ? (
            <div className="space-y-1">
              <Button variant="outline" onClick={() => setReopening(true)}>
                {t('feedback.myComplaints.reopen')}
              </Button>
              {complaint.reopen_until ? (
                <p className="text-xs text-muted-foreground">
                  {t('feedback.myComplaints.reopenUntil', { when: format.dateTime(complaint.reopen_until) })}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
        {reopening ? (
          <ConfirmDialog
            title={t('feedback.myComplaints.reopenTitle')}
            confirmLabel={t('feedback.myComplaints.reopen')}
            askReason
            reasonRequired
            reasonLabel={t('feedback.myComplaints.reopenReason')}
            onConfirm={async (reason) => {
              await feedbackApi.reopenMyComplaint(org, complaint.id, reason)
              onChanged()
            }}
            onClose={() => setReopening(false)}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  )
}

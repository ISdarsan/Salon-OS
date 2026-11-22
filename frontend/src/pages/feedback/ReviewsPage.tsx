import { Star } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { Pager } from '@/components/Pager'
import { BranchFilter, CardList, CardRow, ReviewStatusBadge, Stars, TextArea } from '@/components/complaints/shared'
import { useFb, type FbKey } from '@/components/complaints/useFb'
import { useKept } from '@/components/complaints/useKept'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { PageHeader } from '@/components/inventory/ui'
import { useAction } from '@/components/inventory/useAction'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { feedbackApi } from '@/services/feedbackService'
import { catalogueApi, staffApi } from '@/services/phase3Service'
import { REVIEW_STATUSES, type Review, type ReviewStatus } from '@/types/feedback'

const PAGE = 25

const NEXT: Record<ReviewStatus, readonly ReviewStatus[]> = {
  PENDING: ['PUBLISHED', 'HIDDEN', 'FLAGGED', 'REJECTED'],
  PUBLISHED: ['HIDDEN', 'FLAGGED', 'REJECTED'],
  HIDDEN: ['PUBLISHED', 'FLAGGED', 'REJECTED'],
  FLAGGED: ['PUBLISHED', 'HIDDEN', 'REJECTED'],
  REJECTED: ['PENDING'],
}
const ACTION_KEY: Record<ReviewStatus, FbKey> = {
  PENDING: 'feedback.reviews.restore',
  PUBLISHED: 'feedback.reviews.publish',
  HIDDEN: 'feedback.reviews.hide',
  FLAGGED: 'feedback.reviews.flag',
  REJECTED: 'feedback.reviews.reject',
}

/**
 * Reviews for the branches the caller can see. Reviews are private feedback inside SalonOS; moderation changes who
 * can see a review and never alters the customer's words. Staff see only published reviews about themselves.
 */
export function ReviewsPage() {
  const { t } = useFb()
  useDocumentTitle('feedback.nav.reviews')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const permissions = usePermissions()
  const isManagement = permissions.canAnywhere(Perm.REVIEW_READ)
  const [branch, setBranch] = useState('')
  const [min, setMin] = useState('')
  const [max, setMax] = useState('')
  const [status, setStatus] = useState('')
  const [serviceId, setServiceId] = useState('')
  const [staffId, setStaffId] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [offset, setOffset] = useState(0)
  const [openId, setOpenId] = useState<string | null>(null)
  const reset = () => setOffset(0)
  const filters = {
    branch_id: branch,
    rating_min: min,
    rating_max: max,
    status,
    service_id: serviceId,
    staff_id: staffId,
    low_only: lowOnly,
    q: q.trim(),
    date_from: from,
    date_to: to,
  }
  const list = useResource(
    (signal) => feedbackApi.reviews(org, { ...filters, limit: PAGE, offset }, signal),
    [org, branch, min, max, status, serviceId, staffId, lowOnly, q, from, to, offset],
    !!org,
  )
  const services = useResource(
    (signal) => catalogueApi.services(org, { limit: 200 }, signal),
    [org],
    !!org && isManagement,
  )
  const staff = useResource(
    (signal) => staffApi.list(org, { status: 'active', limit: 200 }, signal),
    [org],
    !!org && isManagement,
  )
  const ratings = [1, 2, 3, 4, 5]

  return (
    <section className="space-y-5">
      <PageHeader
        title={t('feedback.reviews.title')}
        description={isManagement ? t('feedback.reviews.description') : t('feedback.reviews.staffDescription')}
      />
      <form
        role="search"
        className="grid gap-3 rounded-2xl border bg-card p-4 shadow-card sm:grid-cols-2 lg:grid-cols-4"
        onSubmit={(e) => e.preventDefault()}
      >
        {isManagement ? (
          <BranchFilter
            value={branch}
            onChange={(v) => {
              setBranch(v)
              reset()
            }}
          />
        ) : null}
        <SelectField
          label={t('feedback.reviews.ratingMin')}
          value={min}
          onChange={(e) => {
            setMin(e.target.value)
            reset()
          }}
        >
          <option value="">{t('feedback.common.any')}</option>
          {ratings.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t('feedback.reviews.ratingMax')}
          value={max}
          onChange={(e) => {
            setMax(e.target.value)
            reset()
          }}
        >
          <option value="">{t('feedback.common.any')}</option>
          {ratings.map((n) => (
            <option key={n} value={n}>
              {n}
            </option>
          ))}
        </SelectField>
        {isManagement ? (
          <SelectField
            label={t('feedback.common.status')}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              reset()
            }}
          >
            <option value="">{t('feedback.common.any')}</option>
            {REVIEW_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`feedback.reviewStatus.${s}` as FbKey)}
              </option>
            ))}
          </SelectField>
        ) : null}
        {isManagement ? (
          <SelectField
            label={t('feedback.reviews.service')}
            value={serviceId}
            onChange={(e) => {
              setServiceId(e.target.value)
              reset()
            }}
          >
            <option value="">{t('feedback.common.any')}</option>
            {services.data?.items.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
        ) : null}
        {isManagement ? (
          <SelectField
            label={t('feedback.reviews.staff')}
            value={staffId}
            onChange={(e) => {
              setStaffId(e.target.value)
              reset()
            }}
          >
            <option value="">{t('feedback.common.any')}</option>
            {staff.data?.items.map((s) => (
              <option key={s.id} value={s.id}>
                {s.display_name ?? s.full_name}
              </option>
            ))}
          </SelectField>
        ) : null}
        <FormField
          label={t('feedback.reviews.searchLabel')}
          type="search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value)
            reset()
          }}
        />
        <FormField
          label={t('feedback.common.from')}
          type="date"
          value={from}
          onChange={(e) => {
            setFrom(e.target.value)
            reset()
          }}
        />
        <FormField
          label={t('feedback.common.to')}
          type="date"
          value={to}
          onChange={(e) => {
            setTo(e.target.value)
            reset()
          }}
        />
        {isManagement ? (
          <div className="flex items-end">
            <CheckField
              label={t('feedback.reviews.lowOnly')}
              checked={lowOnly}
              onChange={(e) => {
                setLowOnly(e.target.checked)
                reset()
              }}
            />
          </div>
        ) : null}
      </form>
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Star}
        emptyTitle={t('feedback.reviews.empty')}
        loadFailed={t('feedback.common.loadFailed')}
      >
        {(page) => (
          <div className="space-y-3">
            <ReviewRows rows={page.items} isManagement={isManagement} onOpen={setOpenId} />
            <Pager offset={page.offset} limit={page.limit} total={page.total} onChange={setOffset} />
          </div>
        )}
      </DataBoundary>
      {openId ? <ReviewSheet org={org} id={openId} onClose={() => setOpenId(null)} onChanged={list.reload} /> : null}
    </section>
  )
}

function ReviewRows({
  rows,
  isManagement,
  onOpen,
}: {
  rows: Review[]
  isManagement: boolean
  onOpen: (id: string) => void
}) {
  const { t } = useFb()
  const format = useFormatters()
  return (
    <CardList>
      {rows.map((r) => (
        <CardRow
          key={r.id}
          accent={
            r.status === 'FLAGGED' || (r.low_rating && isManagement)
              ? 'warn'
              : r.status === 'PUBLISHED'
                ? 'good'
                : undefined
          }
        >
          <div className="min-w-0 flex-1 basis-56 space-y-1">
            <Stars value={r.rating} />
            {r.feedback ? (
              <p className="line-clamp-2 text-sm">{r.feedback}</p>
            ) : (
              <p className="text-sm text-muted-foreground">{t('feedback.reviews.noText')}</p>
            )}
            <div className="text-xs text-muted-foreground">
              {r.customer_name ? `${r.customer_name} · ` : ''}
              {r.branch_name}
              {r.service_name ? ` · ${r.service_name}` : ''}
              {r.staff_name ? ` · ${r.staff_name}` : ''} · {format.dateTime(r.created_at)}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {r.low_rating && isManagement ? (
              <span className="text-xs font-medium">{t('feedback.reviews.low')}</span>
            ) : null}
            {r.withdrawn_at ? <span className="text-xs">{t('feedback.reviews.withdrawn')}</span> : null}
            {isManagement ? <ReviewStatusBadge status={r.status} /> : null}
            <Button size="sm" variant="outline" onClick={() => onOpen(r.id)}>
              {t('feedback.myComplaints.open')}
            </Button>
          </div>
        </CardRow>
      ))}
    </CardList>
  )
}

function ReviewSheet({
  org,
  id,
  onClose,
  onChanged,
}: {
  org: string
  id: string
  onClose: () => void
  onChanged: () => void
}) {
  const { t } = useFb()
  const detail = useResource((signal) => feedbackApi.review(org, id, signal), [org, id])
  const shown = useKept(detail.data)
  const reload = () => {
    detail.reload()
    onChanged()
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{t('feedback.reviews.detail')}</SheetTitle>
          <SheetDescription>{detail.data ? `${detail.data.branch_name}` : ''}</SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-4">
          {shown && !detail.error ? (
            <ReviewBody org={org} r={shown} onChanged={reload} />
          ) : (
            <DataBoundary
              resource={detail}
              isEmpty={() => false}
              emptyTitle={t('feedback.reviews.empty')}
              loadFailed={t('feedback.common.loadFailed')}
            >
              {(r) => <ReviewBody org={org} r={r} onChanged={reload} />}
            </DataBoundary>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}

function ReviewBody({ org, r, onChanged }: { org: string; r: Review; onChanged: () => void }) {
  const { t } = useFb()
  const format = useFormatters()
  const permissions = usePermissions()
  const [moving, setMoving] = useState<ReviewStatus | null>(null)
  const [opening, setOpening] = useState(false)
  const canOpen = permissions.can(Perm.COMPLAINT_LOG, r.branch_id) && permissions.can(Perm.REVIEW_READ, r.branch_id)
  const changed = r.edited_at !== null && (r.original_rating !== r.rating || r.original_feedback !== r.feedback)
  return (
    <div className="space-y-5 text-sm">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Stars value={r.rating} />
          {r.can_moderate || permissions.can(Perm.REVIEW_READ, r.branch_id) ? (
            <ReviewStatusBadge status={r.status} />
          ) : null}
        </div>
        <p className="text-muted-foreground">
          {r.customer_name ? `${r.customer_name} · ` : ''}
          {r.service_name ? `${r.service_name} · ` : ''}
          {r.staff_name ? `${r.staff_name} · ` : ''}
          {format.dateTime(r.created_at)}
        </p>
        {r.withdrawn_at ? <p className="font-medium">{t('feedback.reviews.withdrawn')}</p> : null}
        {r.edited_at ? <p className="text-muted-foreground">{t('feedback.reviews.editedFlag')}</p> : null}
      </div>
      {r.feedback ? (
        <p className="whitespace-pre-wrap">{r.feedback}</p>
      ) : (
        <p className="text-muted-foreground">{t('feedback.reviews.noText')}</p>
      )}
      {changed ? (
        <div className="rounded-lg border bg-muted p-3">
          <p className="text-xs font-medium">{t('feedback.reviews.original', { rating: r.original_rating })}</p>
          <p className="whitespace-pre-wrap">{r.original_feedback ?? t('feedback.reviews.noText')}</p>
        </div>
      ) : null}

      {r.can_moderate ? (
        <div className="space-y-2">
          <h3 className="font-semibold">{t('feedback.reviews.moderation')}</h3>
          <p className="text-xs text-muted-foreground">{t('feedback.reviews.moderationNote')}</p>
          <div className="flex flex-wrap gap-2">
            {NEXT[r.status].map((s) => (
              <Button
                key={s}
                size="sm"
                variant={s === 'REJECTED' ? 'destructive' : 'outline'}
                onClick={() => setMoving(s)}
              >
                {t(ACTION_KEY[s])}
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      <div className="space-y-2">
        <h3 className="font-semibold">{t('feedback.reviews.responses')}</h3>
        {r.responses.length === 0 ? (
          <p className="text-muted-foreground">{t('feedback.reviews.noResponses')}</p>
        ) : (
          <ul className="space-y-2">
            {r.responses.map((x) => (
              <li key={x.id} className="rounded-lg bg-muted p-3">
                <p className="text-xs text-muted-foreground">
                  {x.author_name ? `${t('feedback.reviews.by', { name: x.author_name })} · ` : ''}
                  {format.dateTime(x.created_at)}
                </p>
                <p className="whitespace-pre-wrap">{x.body}</p>
              </li>
            ))}
          </ul>
        )}
        {r.can_respond ? <RespondForm org={org} id={r.id} onChanged={onChanged} /> : null}
      </div>

      {canOpen ? (
        <div>
          <Button variant="outline" onClick={() => setOpening(true)}>
            {t('feedback.reviews.openComplaint')}
          </Button>
        </div>
      ) : null}

      {r.history.length > 0 ? (
        <div className="space-y-1">
          <h3 className="font-semibold">{t('feedback.reviews.history')}</h3>
          <ol className="space-y-1">
            {r.history.map((h, i) => (
              <li key={`${h.created_at}-${i}`} className="text-xs text-muted-foreground">
                <span className="font-medium text-foreground">
                  {t(`feedback.reviewStatus.${h.to_status}` as FbKey)}
                </span>{' '}
                · {format.dateTime(h.created_at)}
                {h.actor_name ? ` · ${t('feedback.reviews.by', { name: h.actor_name })}` : ''}
                {h.reason ? ` — ${h.reason}` : ''}
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      {moving ? (
        <ConfirmDialog
          title={t('feedback.reviews.moderationReasonTitle', { status: t(`feedback.reviewStatus.${moving}` as FbKey) })}
          confirmLabel={t(ACTION_KEY[moving])}
          askReason={moving !== 'PUBLISHED' && moving !== 'PENDING'}
          reasonRequired={moving === 'HIDDEN' || moving === 'FLAGGED' || moving === 'REJECTED'}
          reasonLabel={t('feedback.common.reason')}
          destructive={moving === 'REJECTED'}
          onConfirm={async (reason) => {
            await feedbackApi.moderate(org, r.id, { to_status: moving, ...(reason ? { reason } : {}) })
            onChanged()
          }}
          onClose={() => setMoving(null)}
        />
      ) : null}
      {opening ? <OpenComplaintSheet org={org} r={r} onClose={() => setOpening(false)} /> : null}
    </div>
  )
}

function RespondForm({ org, id, onChanged }: { org: string; id: string; onChanged: () => void }) {
  const { t } = useFb()
  const [body, setBody] = useState('')
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!body.trim()) return
    void act.run(async () => {
      await feedbackApi.respond(org, id, body.trim())
      setBody('')
      onChanged()
    })
  }
  return (
    <form className="space-y-2" onSubmit={submit}>
      <TextArea label={t('feedback.reviews.responseLabel')} value={body} onChange={setBody} rows={3} maxLength={2000} />
      <FormError error={act.failure} />
      <Button type="submit" size="sm" disabled={act.busy || !body.trim()}>
        {act.busy ? t('feedback.common.working') : t('feedback.reviews.send')}
      </Button>
    </form>
  )
}

function OpenComplaintSheet({ org, r, onClose }: { org: string; r: Review; onClose: () => void }) {
  const { t } = useFb()
  const categories = useResource((signal) => feedbackApi.categories(org, signal), [org])
  const [categoryId, setCategoryId] = useState('')
  const [subject, setSubject] = useState(t('feedback.reviews.complaintDefaultSubject', { rating: r.rating }))
  const [description, setDescription] = useState('')
  const act = useAction()
  const options = categories.data?.filter((c) => c.is_active) ?? []
  const category = categoryId || options[0]?.id || ''
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      await feedbackApi.openComplaint(org, r.id, {
        category_id: category,
        subject: subject.trim(),
        description: description.trim(),
      })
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
          <SheetTitle>{t('feedback.reviews.openComplaintTitle')}</SheetTitle>
          <SheetDescription>{t('feedback.reviews.openComplaintHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-3 px-4 pb-4" onSubmit={submit}>
          <SelectField
            label={t('feedback.reviews.complaintCategory')}
            value={category}
            onChange={(e) => setCategoryId(e.target.value)}
            required
          >
            {options.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('feedback.reviews.complaintSubject')}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            minLength={3}
            maxLength={200}
            required
          />
          <TextArea
            label={t('feedback.reviews.complaintDescription')}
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
            <Button type="submit" disabled={act.busy || !category}>
              {act.busy ? t('feedback.common.working') : t('feedback.reviews.openComplaint')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

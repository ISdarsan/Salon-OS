import { MessageSquareWarning } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { Pager } from '@/components/Pager'
import {
  BranchFilter,
  CardList,
  CardRow,
  ComplaintStatusBadge,
  PriorityBadge,
  TextArea,
} from '@/components/complaints/shared'
import { useFb, type FbKey } from '@/components/complaints/useFb'
import { useKept } from '@/components/complaints/useKept'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { useAction } from '@/components/inventory/useAction'
import { PageHeader } from '@/components/inventory/ui'
import { MetricTile } from '@/components/ui/surface'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { Perm } from '@/lib/permissions'
import { cn } from '@/lib/utils'
import { feedbackApi } from '@/services/feedbackService'
import { customerApi } from '@/services/phase4Service'
import { staffApi } from '@/services/phase3Service'
import {
  COMPLAINT_STATUSES,
  NEXT_STATUSES,
  PRIORITIES,
  type Complaint,
  type ComplaintDetail,
  type ComplaintStatus,
  type Priority,
} from '@/types/feedback'
import type { Customer } from '@/types/api'

const PAGE = 25

/**
 * Complaints for the branches the caller can see (row-level security narrows the list; staff see only the
 * complaints they are involved in). Internal notes are marked and never reach the customer.
 */
export function ComplaintsPage() {
  const { t } = useFb()
  useDocumentTitle('feedback.nav.complaints')
  const { current } = useOrganization()
  const org = current?.id ?? ''
  const permissions = usePermissions()
  const isManagement = permissions.canAnywhere(Perm.COMPLAINT_READ)
  const [branch, setBranch] = useState('')
  const [status, setStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [unassigned, setUnassigned] = useState(false)
  const [overdue, setOverdue] = useState(false)
  const [offset, setOffset] = useState(0)
  const [openId, setOpenId] = useState<string | null>(null)
  const [logging, setLogging] = useState(false)
  const reset = () => setOffset(0)

  const filters = {
    branch_id: branch,
    status,
    priority,
    category_id: categoryId,
    q: q.trim(),
    date_from: from,
    date_to: to,
    unassigned,
    overdue,
  }
  const list = useResource(
    (signal) => feedbackApi.complaints(org, { ...filters, limit: PAGE, offset }, signal),
    [org, branch, status, priority, categoryId, q, from, to, unassigned, overdue, offset],
    !!org,
  )
  const summary = useResource(
    (signal) => feedbackApi.summary(org, branch || undefined, signal),
    [org, branch],
    !!org && isManagement,
  )
  const categories = useResource((signal) => feedbackApi.categories(org, signal), [org], !!org && isManagement)
  const canLog = permissions.canAnywhere(Perm.COMPLAINT_LOG)

  return (
    <section className="space-y-5">
      <PageHeader
        title={t('feedback.manage.title')}
        description={isManagement ? t('feedback.manage.description') : t('feedback.manage.staffDescription')}
      />
      {isManagement && summary.data ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <MetricTile order={0} label={t('feedback.manage.summaryOpen')} value={summary.data.open_total} />
          <MetricTile
            order={1}
            label={t('feedback.manage.summaryUnassigned')}
            value={summary.data.unassigned}
            tone={summary.data.unassigned > 0 ? 'warn' : 'neutral'}
          />
          <MetricTile
            order={2}
            label={t('feedback.manage.summaryOverdue')}
            value={summary.data.overdue}
            tone={summary.data.overdue > 0 ? 'warn' : 'neutral'}
          />
        </div>
      ) : null}
      {canLog ? (
        <div>
          <Button onClick={() => setLogging(true)}>{t('feedback.manage.log')}</Button>
        </div>
      ) : null}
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
          label={t('feedback.common.status')}
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            reset()
          }}
        >
          <option value="">{t('feedback.common.any')}</option>
          {COMPLAINT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`feedback.status.${s}` as FbKey)}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t('feedback.common.priority')}
          value={priority}
          onChange={(e) => {
            setPriority(e.target.value)
            reset()
          }}
        >
          <option value="">{t('feedback.common.any')}</option>
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {t(`feedback.priority.${p}` as FbKey)}
            </option>
          ))}
        </SelectField>
        {isManagement ? (
          <SelectField
            label={t('feedback.common.category')}
            value={categoryId}
            onChange={(e) => {
              setCategoryId(e.target.value)
              reset()
            }}
          >
            <option value="">{t('feedback.common.any')}</option>
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </SelectField>
        ) : null}
        <FormField
          label={t('feedback.manage.searchLabel')}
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
          <div className="flex flex-col justify-end gap-1">
            <CheckField
              label={t('feedback.manage.unassignedOnly')}
              checked={unassigned}
              onChange={(e) => {
                setUnassigned(e.target.checked)
                reset()
              }}
            />
            <CheckField
              label={t('feedback.manage.overdueOnly')}
              checked={overdue}
              onChange={(e) => {
                setOverdue(e.target.checked)
                reset()
              }}
            />
          </div>
        ) : null}
      </form>
      <DataBoundary
        resource={list}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={MessageSquareWarning}
        emptyTitle={t('feedback.manage.empty')}
        loadFailed={t('feedback.common.loadFailed')}
      >
        {(page) => (
          <div className="space-y-3">
            <ComplaintRows rows={page.items} onOpen={setOpenId} />
            <Pager offset={page.offset} limit={page.limit} total={page.total} onChange={setOffset} />
          </div>
        )}
      </DataBoundary>
      {openId ? (
        <ComplaintDetailSheet
          org={org}
          id={openId}
          categories={categories.data ?? []}
          onClose={() => setOpenId(null)}
          onChanged={() => {
            list.reload()
            summary.reload()
          }}
        />
      ) : null}
      {logging ? (
        <LogSheet
          org={org}
          categories={categories.data ?? []}
          onClose={() => setLogging(false)}
          onLogged={(created) => {
            list.reload()
            summary.reload()
            setOpenId(created.id)
          }}
        />
      ) : null}
    </section>
  )
}

function ComplaintRows({ rows, onOpen }: { rows: Complaint[]; onOpen: (id: string) => void }) {
  const { t } = useFb()
  const format = useFormatters()
  return (
    <CardList>
      {rows.map((c) => (
        <CardRow
          key={c.id}
          accent={
            c.priority === 'urgent' || c.priority === 'high'
              ? 'warn'
              : c.status === 'RESOLVED' || c.status === 'CLOSED'
                ? 'good'
                : undefined
          }
        >
          <div className="min-w-0 flex-1 basis-56">
            <div className="font-medium">{c.subject}</div>
            <div className="text-xs text-muted-foreground">
              {c.customer_name ?? t('feedback.manage.customer')} · {c.branch_name} · {c.category_name} ·{' '}
              {format.dateTime(c.submitted_at)}
            </div>
            <div className="text-xs text-muted-foreground">
              {c.assigned_staff_name
                ? t('feedback.manage.assignedTo', { name: c.assigned_staff_name })
                : t('feedback.manage.unassigned')}
              {c.due_at ? ` · ${t('feedback.manage.dueOn', { when: format.dateTime(c.due_at) })}` : ''}
              {c.submitted_via === 'staff' ? ` · ${t('feedback.manage.loggedByStaff')}` : ''}
              {c.reopen_count > 0 ? ` · ${t('feedback.manage.reopened', { count: c.reopen_count })}` : ''}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <PriorityBadge priority={c.priority} />
            <ComplaintStatusBadge status={c.status} />
            <Button size="sm" variant="outline" onClick={() => onOpen(c.id)}>
              {t('feedback.myComplaints.open')}
            </Button>
          </div>
        </CardRow>
      ))}
    </CardList>
  )
}

// ================================================================================================ detail sheet
function ComplaintDetailSheet({
  org,
  id,
  categories,
  onClose,
  onChanged,
}: {
  org: string
  id: string
  categories: { id: string; name: string; is_active: boolean }[]
  onClose: () => void
  onChanged: () => void
}) {
  const { t } = useFb()
  const detail = useResource((signal) => feedbackApi.complaint(org, id, signal), [org, id])
  const shown = useKept(detail.data)
  const reload = () => {
    detail.reload()
    onChanged()
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{detail.data?.subject ?? t('feedback.manage.detail')}</SheetTitle>
          <SheetDescription>
            {detail.data ? `${detail.data.branch_name} · ${detail.data.category_name}` : ''}
          </SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-4">
          {shown && !detail.error ? (
            <DetailBody org={org} d={shown} categories={categories} onChanged={reload} />
          ) : (
            <DataBoundary
              resource={detail}
              isEmpty={() => false}
              emptyTitle={t('feedback.manage.empty')}
              loadFailed={t('feedback.common.loadFailed')}
            >
              {(d) => <DetailBody org={org} d={d} categories={categories} onChanged={reload} />}
            </DataBoundary>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}

function DetailBody({
  org,
  d,
  categories,
  onChanged,
}: {
  org: string
  d: ComplaintDetail
  categories: { id: string; name: string; is_active: boolean }[]
  onChanged: () => void
}) {
  const { t } = useFb()
  const format = useFormatters()
  const closed = d.status === 'CLOSED'
  const [move, setMove] = useState<ComplaintStatus | null>(null)
  const next = NEXT_STATUSES[d.status].filter((s) =>
    s === 'RESOLVED' || s === 'REJECTED' ? d.can_resolve : d.can_manage,
  )
  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center gap-2 rounded-2xl bg-muted/60 p-4 ring-1 ring-border">
        <ComplaintStatusBadge status={d.status} />
        <PriorityBadge priority={d.priority} />
        <span className="text-muted-foreground">
          {d.customer_name ?? t('feedback.manage.customer')} · {format.dateTime(d.submitted_at)}
        </span>
      </div>
      {d.review_id ? <p className="text-muted-foreground">{t('feedback.manage.relatedReview')}</p> : null}
      <div className="rounded-2xl border bg-card p-4 shadow-card">
        <h3 className="mb-1 font-semibold">{t('feedback.manage.description2')}</h3>
        <p className="whitespace-pre-wrap">{d.description}</p>
      </div>
      {d.resolution_notes ? (
        <div className="rounded-2xl border border-primary/30 bg-primary/8 p-4">
          <h3 className="font-semibold text-primary">{t('feedback.manage.resolution')}</h3>
          <p className="whitespace-pre-wrap">{d.resolution_notes}</p>
        </div>
      ) : null}

      <Conversation org={org} d={d} onChanged={onChanged} closed={closed} />

      {d.can_manage && !closed ? (
        <div className="space-y-4 rounded-2xl border bg-card p-4 shadow-card">
          <h3 className="font-semibold">{t('feedback.manage.actions')}</h3>
          <AssignForm org={org} d={d} onChanged={onChanged} />
          <DetailsForm org={org} d={d} categories={categories} onChanged={onChanged} />
        </div>
      ) : null}

      <div className="space-y-2 rounded-2xl border bg-card p-4 shadow-card">
        <h3 className="font-semibold">{t('feedback.manage.moveTo')}</h3>
        {next.length === 0 ? (
          <p className="text-muted-foreground">{t('feedback.manage.moveToNone')}</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {next.map((s) => (
              <Button key={s} size="sm" variant="outline" onClick={() => setMove(s)}>
                {t(`feedback.status.${s}` as FbKey)}
              </Button>
            ))}
          </div>
        )}
      </div>

      {d.history.length > 0 ? (
        <div className="space-y-2">
          <h3 className="font-semibold">{t('feedback.manage.history')}</h3>
          <ol className="ml-1.5 space-y-3 border-l-2 border-border pl-4">
            {d.history.map((h, i) => (
              <li
                key={`${h.created_at}-${i}`}
                className="relative text-xs text-muted-foreground before:absolute before:top-1 before:-left-[1.3rem] before:size-2 before:rounded-full before:bg-[var(--copper)] before:content-['']"
              >
                <span className="font-medium text-foreground">{t(`feedback.status.${h.to_status}` as FbKey)}</span> ·{' '}
                {format.dateTime(h.created_at)}
                {h.actor_name ? ` · ${t('feedback.manage.by', { name: h.actor_name })}` : ''}
                {h.reason ? ` — ${h.reason}` : ''}
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      {move ? (
        <ConfirmDialog
          title={t(
            move === 'RESOLVED' || move === 'REJECTED'
              ? 'feedback.manage.resolveTitle'
              : 'feedback.manage.statusReasonTitle',
            {
              status: t(`feedback.status.${move}` as FbKey),
            },
          )}
          confirmLabel={t('feedback.manage.confirm')}
          askReason
          reasonRequired={
            move === 'RESOLVED' || move === 'REJECTED' || move === 'WAITING_FOR_CUSTOMER' || move === 'REOPENED'
          }
          reasonLabel={
            move === 'RESOLVED' || move === 'REJECTED'
              ? t('feedback.manage.resolutionNotes')
              : move === 'WAITING_FOR_CUSTOMER'
                ? t('feedback.manage.waitingQuestion')
                : move === 'REOPENED'
                  ? t('feedback.manage.reopenReason')
                  : t('feedback.common.reason')
          }
          destructive={move === 'REJECTED'}
          onConfirm={async (reason) => {
            const final = move === 'RESOLVED' || move === 'REJECTED'
            await feedbackApi.changeStatus(org, d.id, {
              to_status: move,
              ...(final ? { resolution_notes: reason } : reason ? { reason } : {}),
            })
            onChanged()
          }}
          onClose={() => setMove(null)}
        />
      ) : null}
    </div>
  )
}

function Conversation({
  org,
  d,
  onChanged,
  closed,
}: {
  org: string
  d: ComplaintDetail
  onChanged: () => void
  closed: boolean
}) {
  const { t } = useFb()
  const format = useFormatters()
  const [body, setBody] = useState('')
  const [visibility, setVisibility] = useState<'customer' | 'internal'>('internal')
  const act = useAction()
  const canWrite = !closed && (d.can_manage || d.can_note)
  const send = (event: FormEvent) => {
    event.preventDefault()
    if (!body.trim()) return
    void act.run(async () => {
      await feedbackApi.addMessage(org, d.id, { visibility: d.can_manage ? visibility : 'internal', body: body.trim() })
      setBody('')
      onChanged()
    })
  }
  return (
    <div className="space-y-2">
      <h3 className="font-semibold">{t('feedback.manage.conversation')}</h3>
      {d.messages.length === 0 ? (
        <p className="text-muted-foreground">{t('feedback.manage.noMessages')}</p>
      ) : (
        <ul className="space-y-2">
          {d.messages.map((m) => (
            <li
              key={m.id}
              className={cn(
                'rounded-2xl border p-3',
                m.visibility === 'internal' ? 'border-[var(--copper)]/50 bg-[var(--copper)]/10' : 'bg-muted',
              )}
            >
              <p className="text-xs font-medium">
                {m.visibility === 'internal' ? t('feedback.manage.internalBadge') : t('feedback.manage.customerBadge')}
              </p>
              <p className="text-xs text-muted-foreground">
                {m.author_role === 'customer'
                  ? (d.customer_name ?? t('feedback.manage.customer'))
                  : (m.author_name ?? '')}{' '}
                · {format.dateTime(m.created_at)}
              </p>
              <p className="whitespace-pre-wrap">{m.body}</p>
            </li>
          ))}
        </ul>
      )}
      {canWrite ? (
        <form className="space-y-2" onSubmit={send}>
          {d.can_manage ? (
            <fieldset className="space-y-1">
              <legend className="text-sm font-medium">{t('feedback.manage.visibilityGroup')}</legend>
              {(['internal', 'customer'] as const).map((v) => (
                <label key={v} className="flex items-center gap-2">
                  <input type="radio" name="visibility" checked={visibility === v} onChange={() => setVisibility(v)} />
                  {v === 'internal' ? t('feedback.manage.internal') : t('feedback.manage.toCustomer')}
                </label>
              ))}
            </fieldset>
          ) : null}
          <TextArea label={t('feedback.manage.writeAs')} value={body} onChange={setBody} rows={3} maxLength={4000} />
          <FormError error={act.failure} />
          <Button type="submit" disabled={act.busy || !body.trim()}>
            {act.busy ? t('feedback.common.working') : t('feedback.manage.send')}
          </Button>
        </form>
      ) : null}
    </div>
  )
}

function AssignForm({ org, d, onChanged }: { org: string; d: ComplaintDetail; onChanged: () => void }) {
  const { t } = useFb()
  const staff = useResource(
    (signal) => staffApi.list(org, { branch_id: d.branch_id, status: 'active', limit: 200 }, signal),
    [org, d.branch_id],
  )
  const [staffId, setStaffId] = useState(d.assigned_staff_id ?? '')
  const [note, setNote] = useState('')
  const act = useAction()
  const resolved = d.status === 'RESOLVED' || d.status === 'REJECTED'
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      await feedbackApi.assign(org, d.id, { staff_id: staffId, ...(note.trim() ? { note: note.trim() } : {}) })
      setNote('')
      onChanged()
    })
  }
  if (resolved) return null
  return (
    <form className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border" onSubmit={submit}>
      <SelectField
        label={t('feedback.manage.assignTo')}
        value={staffId}
        onChange={(e) => setStaffId(e.target.value)}
        help={t('feedback.manage.assignHelp')}
      >
        <option value="">{t('feedback.common.choose')}</option>
        {staff.data?.items.map((s) => (
          <option key={s.id} value={s.id}>
            {s.display_name ?? s.full_name}
          </option>
        ))}
      </SelectField>
      <FormField label={t('feedback.manage.assignNote')} value={note} onChange={(e) => setNote(e.target.value)} />
      <FormError error={act.failure} />
      <Button type="submit" size="sm" disabled={act.busy || !staffId}>
        {act.busy ? t('feedback.common.working') : t('feedback.manage.assign')}
      </Button>
    </form>
  )
}

function DetailsForm({
  org,
  d,
  categories,
  onChanged,
}: {
  org: string
  d: ComplaintDetail
  categories: { id: string; name: string; is_active: boolean }[]
  onChanged: () => void
}) {
  const { t } = useFb()
  const [priority, setPriority] = useState<Priority>(d.priority)
  const [due, setDue] = useState(d.due_at ? d.due_at.slice(0, 10) : '')
  const [categoryId, setCategoryId] = useState(d.category_id)
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void act.run(async () => {
      await feedbackApi.updateComplaint(org, d.id, {
        priority,
        category_id: categoryId,
        ...(due ? { due_at: `${due}T00:00:00Z` } : { clear_due_at: true }),
      })
      onChanged()
    })
  }
  return (
    <form className="space-y-2 rounded-xl bg-muted/40 p-3 ring-1 ring-border" onSubmit={submit}>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField
          label={t('feedback.manage.setPriority')}
          value={priority}
          onChange={(e) => setPriority(e.target.value as Priority)}
        >
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {t(`feedback.priority.${p}` as FbKey)}
            </option>
          ))}
        </SelectField>
        <FormField
          label={t('feedback.manage.setDue')}
          type="date"
          value={due}
          onChange={(e) => setDue(e.target.value)}
        />
        {categories.length ? (
          <SelectField
            label={t('feedback.common.category')}
            value={categoryId}
            onChange={(e) => setCategoryId(e.target.value)}
          >
            {categories
              .filter((c) => c.is_active || c.id === d.category_id)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
          </SelectField>
        ) : null}
      </div>
      <FormError error={act.failure} />
      <Button type="submit" size="sm" variant="outline" disabled={act.busy}>
        {act.busy ? t('feedback.common.working') : t('feedback.manage.saveDetails')}
      </Button>
    </form>
  )
}

// ====================================================================================================== log
function LogSheet({
  org,
  categories,
  onClose,
  onLogged,
}: {
  org: string
  categories: { id: string; name: string; is_active: boolean }[]
  onClose: () => void
  onLogged: (created: ComplaintDetail) => void
}) {
  const { t } = useFb()
  const permissions = usePermissions()
  const { branches, selectedBranchId } = useBranch()
  const allowed = branches.filter((b) => permissions.can(Perm.COMPLAINT_LOG, b.id))
  const [branchId, setBranchId] = useState(
    selectedBranchId && allowed.some((b) => b.id === selectedBranchId) ? selectedBranchId : (allowed[0]?.id ?? ''),
  )
  const active = categories.filter((c) => c.is_active)
  const [categoryId, setCategoryId] = useState('')
  const [query, setQuery] = useState('')
  const [customer, setCustomer] = useState<Customer | null>(null)
  const [subject, setSubject] = useState('')
  const [description, setDescription] = useState('')
  const found = useResource(
    (signal) => customerApi.search(org, query.trim(), signal),
    [org, query],
    query.trim().length >= 2,
  )
  const cats = useResource((signal) => feedbackApi.categories(org, signal), [org], categories.length === 0)
  const options = (categories.length ? categories : (cats.data ?? [])).filter((c) => c.is_active)
  const category = categoryId || options[0]?.id || active[0]?.id || ''
  const act = useAction()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!customer) return
    void act.run(async () => {
      const created = await feedbackApi.logComplaint(org, {
        customer_id: customer.id,
        branch_id: branchId,
        category_id: category,
        subject: subject.trim(),
        description: description.trim(),
      })
      onLogged(created)
      onClose()
    })
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t('feedback.manage.logTitle')}</SheetTitle>
          <SheetDescription>{t('feedback.manage.logHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-3 px-4 pb-4" onSubmit={submit}>
          <SelectField
            label={t('feedback.manage.logBranch')}
            value={branchId}
            onChange={(e) => setBranchId(e.target.value)}
            required
          >
            {allowed.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </SelectField>
          {customer ? (
            <div className="flex items-center justify-between gap-2 rounded-lg bg-muted/40 p-2 ring-1 ring-border text-sm">
              <span>{t('feedback.manage.chosenCustomer', { name: customer.full_name })}</span>
              <Button type="button" size="sm" variant="ghost" onClick={() => setCustomer(null)}>
                {t('feedback.common.cancel')}
              </Button>
            </div>
          ) : (
            <div className="space-y-2">
              <FormField
                label={t('feedback.manage.findCustomer')}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('feedback.manage.findCustomerHelp')}</p>
              {found.data && found.data.items.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('feedback.manage.noCustomer')}</p>
              ) : null}
              <ul className="space-y-1">
                {found.data?.items.map((c) => (
                  <li key={c.id}>
                    <Button
                      type="button"
                      variant="outline"
                      className="w-full justify-start"
                      onClick={() => setCustomer(c)}
                    >
                      {c.full_name}
                      {c.phone ? ` · ${c.phone}` : ''}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <SelectField
            label={t('feedback.common.category')}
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
            <Button type="submit" disabled={act.busy || !customer || !branchId || !category}>
              {act.busy ? t('feedback.common.working') : t('feedback.manage.logSubmit')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

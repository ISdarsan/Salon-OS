import { PageHeader } from '@/components/ui/page-header'
import { CalendarOff } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { LeaveStatusBadge } from '@/components/LeaveStatusBadge'
import { CheckField } from '@/components/forms/CheckField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { Pager } from '@/components/Pager'
import { Button } from '@/components/ui/button'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { formatDateKey } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { leaveApi } from '@/services/phase4Service'
import type { LeaveRequest } from '@/types/api'

const PAGE_SIZE = 25

export function LeaveApprovalsPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.leaveApprovals')
  const { current } = useOrganization()
  const permissions = usePermissions()
  const organizationId = current?.id ?? ''
  const [status, setStatus] = useState('PENDING')
  const [offset, setOffset] = useState(0)
  const [deciding, setDeciding] = useState<{ request: LeaveRequest; decision: 'APPROVED' | 'REJECTED' } | null>(null)

  const requests = useResource(
    (signal) => leaveApi.list(organizationId, { limit: PAGE_SIZE, offset, ...(status ? { status } : {}) }, signal),
    [organizationId, status, offset],
    !!organizationId,
  )
  const types = useResource((signal) => leaveApi.types(organizationId, signal), [organizationId], !!organizationId)
  const canManageTypes = permissions.can(Perm.LEAVE_MANAGE)

  const [typeName, setTypeName] = useState('')
  const [needsProof, setNeedsProof] = useState(false)
  const [unpaid, setUnpaid] = useState(false)
  const [typeFailure, setTypeFailure] = useState<unknown>(null)
  const addType = async (event: FormEvent) => {
    event.preventDefault()
    if (!typeName.trim()) return
    setTypeFailure(null)
    try {
      await leaveApi.createType(organizationId, {
        name: typeName.trim(),
        requires_attachment: needsProof,
        is_paid: !unpaid,
      })
      setTypeName('')
      setNeedsProof(false)
      setUnpaid(false)
      types.reload()
    } catch (error) {
      setTypeFailure(error)
    }
  }

  const range = (r: LeaveRequest) =>
    r.start_date === r.end_date
      ? formatDateKey(r.start_date, i18n.language)
      : `${formatDateKey(r.start_date, i18n.language)} – ${formatDateKey(r.end_date, i18n.language)}`

  return (
    <section className="space-y-6">
      <PageHeader title={t('leave.approvalsTitle')} description={t('leave.approvalsDescription')} />
      <div className="max-w-xs">
        <SelectField
          label={t('leave.filterStatus')}
          value={status}
          onChange={(event) => {
            setStatus(event.target.value)
            setOffset(0)
          }}
        >
          <option value="">{t('calendar.allStatuses')}</option>
          {(['PENDING', 'MANAGER_APPROVED', 'APPROVED', 'REJECTED', 'CANCELLED'] as const).map((s) => (
            <option key={s} value={s}>
              {t(`leaveStatus.${s}`)}
            </option>
          ))}
        </SelectField>
      </div>

      <DataBoundary
        resource={requests}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={CalendarOff}
        emptyTitle={t('leave.noRequestsTitle')}
        emptyDescription={t('leave.noRequestsDescription')}
        loadFailed={t('leave.loadFailed')}
      >
        {(page) => (
          <>
            <ul className="space-y-2">
              {page.items.map((r) => (
                <li key={r.id} className="space-y-2 rounded-xl border p-4 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-medium">
                      {r.staff_name} · {r.leave_type_name}
                    </p>
                    <LeaveStatusBadge status={r.status} />
                  </div>
                  <p>{range(r)}</p>
                  {r.reason ? <p className="text-muted-foreground">{r.reason}</p> : null}
                  {r.attachment_reference ? (
                    <p className="text-muted-foreground">{t('leave.attachment', { ref: r.attachment_reference })}</p>
                  ) : null}
                  {r.first_decided_at ? (
                    <p className="text-muted-foreground">
                      {t('leave.firstApprovedBy', { comment: r.first_comment ? `: “${r.first_comment}”` : '' })}
                    </p>
                  ) : null}
                  {r.manager_comment ? <p className="italic">“{r.manager_comment}”</p> : null}
                  {r.booking_clashes ? (
                    <p role="alert" className="rounded-md border border-warning/50 bg-warning/10 p-2 font-medium">
                      {t('leave.clashAlert', { count: r.booking_clashes })}
                    </p>
                  ) : null}
                  {(r.status === 'PENDING' && permissions.canAnywhere(Perm.LEAVE_APPROVE)) ||
                  (r.status === 'MANAGER_APPROVED' && permissions.canAnywhere(Perm.LEAVE_FINAL)) ? (
                    <div className="flex gap-2">
                      <Button size="sm" onClick={() => setDeciding({ request: r, decision: 'APPROVED' })}>
                        {t('leave.approve')}
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setDeciding({ request: r, decision: 'REJECTED' })}
                      >
                        {t('leave.reject')}
                      </Button>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
            <Pager offset={offset} limit={PAGE_SIZE} total={page.total} onChange={setOffset} />
          </>
        )}
      </DataBoundary>

      <section className="space-y-3 rounded-xl border p-4" aria-labelledby="leave-types-heading">
        <div>
          <h2 id="leave-types-heading" className="text-base font-medium">
            {t('leave.typesTitle')}
          </h2>
          <p className="text-sm text-muted-foreground">{t('leave.typesHelp')}</p>
        </div>
        {types.data?.length === 0 ? <p className="text-sm text-muted-foreground">{t('leave.noTypes')}</p> : null}
        <ul className="flex flex-wrap gap-2">
          {types.data?.map((type) => (
            <li key={type.id} className="rounded-full border px-3 py-1 text-sm">
              {type.name}
              {type.requires_attachment ? ` · ${t('leave.needsProof')}` : ''}
              {type.is_paid === false ? ` · ${t('leave.unpaid')}` : ''}
            </li>
          ))}
        </ul>
        {canManageTypes ? (
          <form className="max-w-sm space-y-3" onSubmit={(event) => void addType(event)}>
            <FormField label={t('leave.typeName')} value={typeName} onChange={(e) => setTypeName(e.target.value)} />
            <CheckField
              label={t('leave.typeNeedsProof')}
              checked={needsProof}
              onChange={(e) => setNeedsProof(e.target.checked)}
            />
            <CheckField label={t('leave.typeUnpaid')} checked={unpaid} onChange={(e) => setUnpaid(e.target.checked)} />
            <Button type="submit" variant="outline">
              {t('actions.add')}
            </Button>
          </form>
        ) : null}
        <FormError error={typeFailure} />
      </section>

      {deciding ? (
        <ConfirmDialog
          title={
            deciding.decision === 'REJECTED'
              ? t('leave.rejectTitle')
              : deciding.request.status === 'PENDING'
                ? t('leave.approveFirstTitle')
                : t('leave.approveTitle')
          }
          description={`${deciding.request.staff_name ?? ''} · ${range(deciding.request)}${
            deciding.decision === 'APPROVED' && deciding.request.status === 'PENDING'
              ? ` — ${t('leave.approveFirstHelp')}`
              : ''
          }`}
          confirmLabel={deciding.decision === 'APPROVED' ? t('leave.approve') : t('leave.reject')}
          askReason
          reasonRequired={deciding.decision === 'REJECTED'}
          reasonLabel={t('leave.comment')}
          destructive={deciding.decision === 'REJECTED'}
          onConfirm={(comment) =>
            leaveApi
              .decide(organizationId, deciding.request.id, deciding.decision, comment || null)
              .then(requests.reload)
          }
          onClose={() => setDeciding(null)}
        />
      ) : null}
    </section>
  )
}

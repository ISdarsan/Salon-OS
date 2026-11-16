import { ClipboardCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Pager } from '@/components/Pager'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import { addDays, dateKey, deviceTimeZone, formatDateKey, formatTimeIn } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { staffApi } from '@/services/phase3Service'
import { attendanceApi } from '@/services/phase4Service'
import type { Attendance, AttendanceStatus } from '@/types/api'

const STATUSES: AttendanceStatus[] = ['PRESENT', 'ABSENT', 'LATE', 'HALF_DAY', 'ON_LEAVE', 'PENDING_REVIEW']
const PAGE_SIZE = 50

/** Records only: no thresholds are applied, so "late" and "half day" are set by a person, with a reason. */
export function AttendanceOverviewPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.attendance')
  const { current } = useOrganization()
  const { selectedBranchId, branches } = useBranch()
  const permissions = usePermissions()
  const { timeZone } = useSchedulingZone()
  const organizationId = current?.id ?? ''
  const [today] = useState(() => dateKey(new Date(), timeZone))
  const [from, setFrom] = useState(addDays(today, -6))
  const [to, setTo] = useState(today)
  const [offset, setOffset] = useState(0)
  const [correcting, setCorrecting] = useState<Attendance | null>(null)
  const [recording, setRecording] = useState(false)

  const records = useResource(
    (signal) =>
      attendanceApi.list(
        organizationId,
        { from, to, limit: PAGE_SIZE, offset, ...(selectedBranchId ? { branch_id: selectedBranchId } : {}) },
        signal,
      ),
    [organizationId, from, to, offset, selectedBranchId],
    !!organizationId,
  )
  const canCorrect = selectedBranchId
    ? permissions.can(Perm.ATTENDANCE_CORRECT, selectedBranchId)
    : permissions.canAnywhere(Perm.ATTENDANCE_CORRECT)
  const branchName = (id: string) => branches.find((b) => b.id === id)?.name ?? ''
  const time = (value: string | null, zone: string | null) =>
    value ? formatTimeIn(value, zone ?? deviceTimeZone(), i18n.language) : '—'

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{t('attendance.title')}</h1>
          <p className="max-w-2xl text-muted-foreground">{t('attendance.description')}</p>
        </div>
        {canCorrect && selectedBranchId ? (
          <Button onClick={() => setRecording(true)}>{t('attendance.record')}</Button>
        ) : null}
      </div>
      <p role="note" className="rounded-lg border p-3 text-sm text-muted-foreground">
        {t('attendance.notVerified')}
      </p>
      <div className="grid max-w-md gap-3 sm:grid-cols-2">
        <FormField
          label={t('attendance.from')}
          type="date"
          value={from}
          onChange={(e) => {
            setFrom(e.target.value)
            setOffset(0)
          }}
        />
        <FormField
          label={t('attendance.to')}
          type="date"
          value={to}
          onChange={(e) => {
            setTo(e.target.value)
            setOffset(0)
          }}
        />
      </div>

      <DataBoundary
        resource={records}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={ClipboardCheck}
        emptyTitle={t('attendance.emptyTitle')}
        emptyDescription={t('attendance.emptyDescription')}
        loadFailed={t('attendance.loadFailed')}
      >
        {(page) => (
          <>
            <div className="overflow-x-auto rounded-xl border">
              <table className="w-full text-left text-sm">
                <thead className="border-b bg-muted/40 text-muted-foreground">
                  <tr>
                    {(['date', 'person', 'branch', 'in', 'out', 'status', 'actions'] as const).map((column) => (
                      <th key={column} scope="col" className="px-4 py-2 font-medium">
                        {t(`attendance.columns.${column}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((row) => (
                    <tr key={row.id} className="border-b last:border-0">
                      <td className="px-4 py-3">
                        {formatDateKey(row.attendance_date, i18n.language, { year: undefined })}
                      </td>
                      <th scope="row" className="px-4 py-3 font-medium">
                        {row.staff_name}
                      </th>
                      <td className="px-4 py-3">{branchName(row.branch_id)}</td>
                      <td className="px-4 py-3">{time(row.punched_in_at, row.timezone)}</td>
                      <td className="px-4 py-3">
                        {row.punched_in_at && !row.punched_out_at
                          ? t('attendance.open')
                          : time(row.punched_out_at, row.timezone)}
                      </td>
                      <td className="px-4 py-3">
                        {t(`attendanceStatus.${row.status}`)}
                        {row.source === 'manual' ? ` · ${t('attendance.corrected')}` : ''}
                      </td>
                      <td className="px-4 py-3">
                        {permissions.can(Perm.ATTENDANCE_CORRECT, row.branch_id) ? (
                          <Button size="sm" variant="outline" onClick={() => setCorrecting(row)}>
                            {t('attendance.correct')}
                          </Button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager offset={offset} limit={PAGE_SIZE} total={page.total} onChange={setOffset} />
          </>
        )}
      </DataBoundary>

      {correcting ? (
        <CorrectionSheet
          organizationId={organizationId}
          record={correcting}
          onClose={() => setCorrecting(null)}
          onSaved={() => {
            setCorrecting(null)
            records.reload()
          }}
        />
      ) : null}
      {recording && selectedBranchId ? (
        <RecordSheet
          organizationId={organizationId}
          branchId={selectedBranchId}
          defaultDate={today}
          onClose={() => setRecording(false)}
          onSaved={() => {
            setRecording(false)
            records.reload()
          }}
        />
      ) : null}
    </section>
  )
}

function useSubmit(onSaved: () => void) {
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const submit = async (action: () => Promise<unknown>) => {
    setBusy(true)
    setFailure(null)
    try {
      await action()
      onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  return { busy, failure, submit }
}

function CorrectionSheet({
  organizationId,
  record,
  onClose,
  onSaved,
}: {
  organizationId: string
  record: Attendance
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<string>(record.status)
  const [reopen, setReopen] = useState(false)
  const [reason, setReason] = useState('')
  const [missing, setMissing] = useState(false)
  const { busy, failure, submit } = useSubmit(onSaved)

  const save = (event: FormEvent) => {
    event.preventDefault()
    if (reason.trim().length < 3) return setMissing(true)
    setMissing(false)
    void submit(() =>
      attendanceApi.correct(organizationId, record.id, {
        reason: reason.trim(),
        ...(status !== record.status ? { status } : {}),
        ...(reopen ? { clear_punch_out: true } : {}),
      }),
    )
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-md">
        <SheetHeader>
          <SheetTitle>{t('attendance.correctTitle', { name: record.staff_name ?? '' })}</SheetTitle>
          <SheetDescription>{t('attendance.correctHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-4 px-4" onSubmit={save} noValidate>
          <SelectField
            label={t('attendance.columns.status')}
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`attendanceStatus.${s}`)}
              </option>
            ))}
          </SelectField>
          {record.punched_out_at ? (
            <CheckField label={t('attendance.reopen')} checked={reopen} onChange={(e) => setReopen(e.target.checked)} />
          ) : null}
          <FormField
            label={t('attendance.reason')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            error={missing ? { key: 'confirm.reasonRequired' } : null}
          />
          <FormError error={failure} />
          <Button type="submit" disabled={busy}>
            {busy ? t('actions.saving') : t('attendance.saveCorrection')}
          </Button>
        </form>
      </SheetContent>
    </Sheet>
  )
}

function RecordSheet({
  organizationId,
  branchId,
  defaultDate,
  onClose,
  onSaved,
}: {
  organizationId: string
  branchId: string
  defaultDate: string
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation()
  const people = useResource(
    (signal) => staffApi.list(organizationId, { branch_id: branchId, limit: 200 }, signal),
    [organizationId, branchId],
  )
  const [staffId, setStaffId] = useState('')
  const [date, setDate] = useState(defaultDate)
  const [status, setStatus] = useState<string>('ABSENT')
  const [reason, setReason] = useState('')
  const [missing, setMissing] = useState(false)
  const { busy, failure, submit } = useSubmit(onSaved)

  const save = (event: FormEvent) => {
    event.preventDefault()
    if (!staffId || reason.trim().length < 3) return setMissing(true)
    setMissing(false)
    void submit(() =>
      attendanceApi.record(organizationId, {
        staff_id: staffId,
        branch_id: branchId,
        attendance_date: date,
        status,
        reason: reason.trim(),
      }),
    )
  }
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-md">
        <SheetHeader>
          <SheetTitle>{t('attendance.record')}</SheetTitle>
          <SheetDescription>{t('attendance.recordHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-4 px-4" onSubmit={save} noValidate>
          <SelectField
            label={t('attendance.columns.person')}
            value={staffId}
            onChange={(e) => setStaffId(e.target.value)}
          >
            <option value="">{t('actions.choose')}</option>
            {people.data?.items.map((p) => (
              <option key={p.id} value={p.id}>
                {p.full_name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('attendance.columns.date')}
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
          <SelectField
            label={t('attendance.columns.status')}
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {(['ABSENT', 'ON_LEAVE', 'PENDING_REVIEW'] as const).map((s) => (
              <option key={s} value={s}>
                {t(`attendanceStatus.${s}`)}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('attendance.reason')}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            error={missing ? { key: 'attendance.recordMissing' } : null}
          />
          <FormError error={failure} />
          <Button type="submit" disabled={busy}>
            {busy ? t('actions.saving') : t('actions.save')}
          </Button>
        </form>
      </SheetContent>
    </Sheet>
  )
}

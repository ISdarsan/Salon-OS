import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { usePermissions } from '@/features/permissions/usePermissions'
import { useResource } from '@/hooks/useResource'
import { deviceTimeZone, formatDayIn, formatTimeIn, toLocalInput, zonedLocalToInstant } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { ApiError } from '@/services/apiClient'
import { appointmentApi } from '@/services/phase4Service'
import type { Appointment } from '@/types/api'
import { AppointmentStatusBadge } from './AppointmentStatusBadge'
import { StylistChoice } from './pickers'

type Panel = null | 'confirm' | 'reschedule' | 'assign'
type Dialog = null | 'reject' | 'cancel' | 'no-show'

interface AppointmentSheetProps {
  organizationId: string
  appointment: Appointment
  onClose: () => void
  /** Called after any change so the calendar reloads. */
  onChanged: () => void
}

export function AppointmentSheet({ organizationId, appointment, onClose, onChanged }: AppointmentSheetProps) {
  const { t, i18n } = useTranslation()
  const permissions = usePermissions()
  const can = (permission: string) => permissions.can(permission, appointment.branch_id)
  const zone = appointment.timezone ?? deviceTimeZone()
  const [panel, setPanel] = useState<Panel>(null)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [staffId, setStaffId] = useState(appointment.staff?.id ?? appointment.requested_staff?.id ?? '')
  const [newStart, setNewStart] = useState(toLocalInput(appointment.starts_at, zone))
  const [reason, setReason] = useState('')
  const [override, setOverride] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [note, setNote] = useState('')

  const canRead = can(Perm.APPOINTMENT_READ)
  const history = useResource(
    (signal) => appointmentApi.history(organizationId, appointment.id, signal),
    [organizationId, appointment.id, appointment.status, appointment.starts_at],
    canRead,
  )
  const notes = useResource(
    (signal) => appointmentApi.notes(organizationId, appointment.id, signal),
    [organizationId, appointment.id],
    canRead,
  )

  const active = appointment.status === 'PENDING' || appointment.status === 'CONFIRMED'
  const unavailable = failure instanceof ApiError && failure.code === 'stylist_unavailable' ? failure : null
  const startIso = zonedLocalToInstant(newStart, zone).toISOString()

  const run = async (action: () => Promise<unknown>, after?: () => void) => {
    setBusy(true)
    setFailure(null)
    try {
      await action()
      onChanged()
      after?.()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  const submitNote = (event: FormEvent) => {
    event.preventDefault()
    if (!note.trim()) return
    void run(
      () => appointmentApi.addNote(organizationId, appointment.id, note.trim()),
      () => {
        setNote('')
        notes.reload()
      },
    )
  }

  const timeText = `${formatDayIn(appointment.starts_at, zone, i18n.language)}, ${formatTimeIn(appointment.starts_at, zone, i18n.language)}${
    appointment.ends_at ? ` – ${formatTimeIn(appointment.ends_at, zone, i18n.language)}` : ''
  }`

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{appointment.customer?.full_name ?? t('calendar.unknownCustomer')}</SheetTitle>
          <SheetDescription>{timeText}</SheetDescription>
        </SheetHeader>
        <div className="space-y-5 px-4 pb-6">
          <div className="flex flex-wrap items-center gap-2">
            <AppointmentStatusBadge status={appointment.status} />
            <span className="text-sm text-muted-foreground">{t(`serviceState.${appointment.service_state}`)}</span>
            <span className="text-sm text-muted-foreground">{t(`source.${appointment.source}`)}</span>
          </div>

          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            <dt className="text-muted-foreground">{t('calendar.services')}</dt>
            <dd>
              <ul>
                {appointment.services.map((line) => (
                  <li key={`${line.service_id}-${line.variant_id ?? ''}`}>
                    {line.name}
                    {line.variant_label ? ` (${line.variant_label})` : ''} ·{' '}
                    {line.duration_minutes
                      ? t('actions.minutes', { count: line.duration_minutes })
                      : t('pickers.durationNotSet')}
                  </li>
                ))}
              </ul>
            </dd>
            <dt className="text-muted-foreground">{t('calendar.stylist')}</dt>
            <dd>{appointment.staff?.name ?? t('calendar.unassigned')}</dd>
            {appointment.requested_staff ? (
              <>
                <dt className="text-muted-foreground">{t('calendar.preferred')}</dt>
                <dd>{appointment.requested_staff.name}</dd>
              </>
            ) : null}
            {appointment.customer?.phone ? (
              <>
                <dt className="text-muted-foreground">{t('calendar.phone')}</dt>
                <dd>{appointment.customer.phone}</dd>
              </>
            ) : null}
            {appointment.customer_note ? (
              <>
                <dt className="text-muted-foreground">{t('calendar.customerNote')}</dt>
                <dd>{appointment.customer_note}</dd>
              </>
            ) : null}
            {appointment.cancelled_reason ? (
              <>
                <dt className="text-muted-foreground">{t('calendar.cancelReason')}</dt>
                <dd>{appointment.cancelled_reason}</dd>
              </>
            ) : null}
          </dl>

          {appointment.needs_manual_scheduling ? (
            <p role="note" className="rounded-lg border border-[var(--copper)]/40 bg-[var(--copper)]/10 p-3 text-sm">
              {t('calendar.manualScheduling')}
            </p>
          ) : null}

          <FormError error={failure} />
          {failure instanceof ApiError && failure.reasons.length > 0 ? (
            <ul className="list-disc space-y-1 pl-5 text-sm text-destructive" aria-label={t('availability.whyNot')}>
              {failure.reasons.map((r) => (
                <li key={r}>{t(`availability.reasons.${r}` as never)}</li>
              ))}
            </ul>
          ) : null}

          {/* ---- actions, shown only when the person holds the permission and the status allows it ---- */}
          <div className="flex flex-wrap gap-2" aria-label={t('calendar.actions')}>
            {appointment.status === 'PENDING' && can(Perm.APPOINTMENT_CONFIRM) ? (
              <>
                <Button onClick={() => setPanel(panel === 'confirm' ? null : 'confirm')}>
                  {t('calendar.confirm')}
                </Button>
                <Button variant="outline" onClick={() => setDialog('reject')}>
                  {t('calendar.reject')}
                </Button>
              </>
            ) : null}
            {appointment.status === 'CONFIRMED' && can(Perm.APPOINTMENT_PROGRESS) ? (
              <Button
                disabled={busy}
                onClick={() => void run(() => appointmentApi.status(organizationId, appointment.id, 'IN_PROGRESS'))}
              >
                {t('calendar.start')}
              </Button>
            ) : null}
            {appointment.status === 'IN_PROGRESS' && can(Perm.APPOINTMENT_PROGRESS) ? (
              <Button
                disabled={busy}
                onClick={() => void run(() => appointmentApi.status(organizationId, appointment.id, 'COMPLETED'))}
              >
                {t('calendar.complete')}
              </Button>
            ) : null}
            {active && can(Perm.APPOINTMENT_UPDATE) ? (
              <Button variant="outline" onClick={() => setPanel(panel === 'reschedule' ? null : 'reschedule')}>
                {t('calendar.reschedule')}
              </Button>
            ) : null}
            {active && can(Perm.APPOINTMENT_ASSIGN) ? (
              <Button variant="outline" onClick={() => setPanel(panel === 'assign' ? null : 'assign')}>
                {t('calendar.assign')}
              </Button>
            ) : null}
            {appointment.status === 'CONFIRMED' && can(Perm.APPOINTMENT_UPDATE) ? (
              <Button variant="outline" onClick={() => setDialog('no-show')}>
                {t('calendar.noShow')}
              </Button>
            ) : null}
            {appointment.status === 'CONFIRMED' && can(Perm.APPOINTMENT_CANCEL) ? (
              <Button variant="destructive" onClick={() => setDialog('cancel')}>
                {t('calendar.cancel')}
              </Button>
            ) : null}
          </div>

          {panel === 'confirm' || panel === 'assign' ? (
            <div className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
              <StylistChoice
                organizationId={organizationId}
                branchId={appointment.branch_id}
                startsAt={appointment.starts_at}
                services={appointment.services.map((s) => ({ serviceId: s.service_id, variantId: s.variant_id }))}
                value={staffId}
                onChange={setStaffId}
                label={t('calendar.stylist')}
                noneLabel={t('booking.assignLater')}
              />
              {unavailable?.overridable && can(Perm.APPOINTMENT_ASSIGN) ? (
                <CheckField
                  label={t('booking.overrideSchedule')}
                  checked={override}
                  onChange={(event) => setOverride(event.target.checked)}
                />
              ) : null}
              <Button
                disabled={busy}
                onClick={() =>
                  void run(
                    () =>
                      panel === 'confirm'
                        ? appointmentApi.confirm(organizationId, appointment.id, {
                            staff_id: staffId || null,
                            override_schedule: override,
                          })
                        : appointmentApi.assign(organizationId, appointment.id, staffId || null, override),
                    () => setPanel(null),
                  )
                }
              >
                {panel === 'confirm' ? t('calendar.confirmWith') : t('calendar.saveStylist')}
              </Button>
            </div>
          ) : null}

          {panel === 'reschedule' ? (
            <div className="space-y-3 rounded-xl bg-muted/40 p-3 ring-1 ring-border">
              <FormField
                label={t('booking.startsAt')}
                type="datetime-local"
                value={newStart}
                onChange={(event) => setNewStart(event.target.value)}
              />
              <FormField
                label={t('calendar.reason')}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
              {unavailable?.overridable && can(Perm.APPOINTMENT_ASSIGN) ? (
                <CheckField
                  label={t('booking.overrideSchedule')}
                  checked={override}
                  onChange={(event) => setOverride(event.target.checked)}
                />
              ) : null}
              <Button
                disabled={busy}
                onClick={() =>
                  void run(
                    () =>
                      appointmentApi.reschedule(organizationId, appointment.id, {
                        starts_at: startIso,
                        reason: reason.trim().length >= 3 ? reason.trim() : null,
                        override_schedule: override,
                      }),
                    () => setPanel(null),
                  )
                }
              >
                {t('calendar.saveNewTime')}
              </Button>
            </div>
          ) : null}

          {canRead ? (
            <>
              <section aria-labelledby="notes-heading" className="space-y-2">
                <h3 id="notes-heading" className="text-sm font-medium">
                  {t('calendar.internalNotes')}
                </h3>
                <p className="text-xs text-muted-foreground">{t('calendar.internalNotesHelp')}</p>
                <ul className="space-y-1 text-sm">
                  {notes.data?.map((n) => (
                    <li key={n.id} className="rounded-md bg-muted px-3 py-1.5">
                      {n.body}
                    </li>
                  ))}
                  {notes.data?.length === 0 ? <li className="text-muted-foreground">{t('calendar.noNotes')}</li> : null}
                </ul>
                {can(Perm.APPOINTMENT_UPDATE) || can(Perm.APPOINTMENT_CREATE) ? (
                  <form className="flex items-end gap-2" onSubmit={submitNote}>
                    <div className="flex-1">
                      <FormField
                        label={t('calendar.addNote')}
                        value={note}
                        onChange={(event) => setNote(event.target.value)}
                      />
                    </div>
                    <Button type="submit" variant="outline" disabled={busy || !note.trim()}>
                      {t('actions.add')}
                    </Button>
                  </form>
                ) : null}
              </section>

              <section aria-labelledby="history-heading" className="space-y-2">
                <h3 id="history-heading" className="text-sm font-medium">
                  {t('calendar.history')}
                </h3>
                <ol className="space-y-1 text-sm">
                  {history.data?.map((h) => (
                    <li key={h.id} className="flex flex-wrap gap-x-2 text-muted-foreground">
                      <span>
                        {formatDayIn(h.created_at, zone, i18n.language)}{' '}
                        {formatTimeIn(h.created_at, zone, i18n.language)}
                      </span>
                      <span className="text-foreground">{t(`historyEvent.${h.event_type}` as never)}</span>
                      {h.from_status && h.to_status ? (
                        <span>
                          {t(`apptStatus.${h.from_status}` as never)} → {t(`apptStatus.${h.to_status}` as never)}
                        </span>
                      ) : null}
                      {h.reason ? <span>“{h.reason}”</span> : null}
                    </li>
                  ))}
                </ol>
              </section>
            </>
          ) : null}
        </div>

        {dialog === 'reject' ? (
          <ConfirmDialog
            title={t('calendar.rejectTitle')}
            description={t('calendar.rejectHelp')}
            confirmLabel={t('calendar.reject')}
            askReason
            reasonRequired
            destructive
            onConfirm={(text) => appointmentApi.reject(organizationId, appointment.id, text).then(onChanged)}
            onClose={() => setDialog(null)}
          />
        ) : null}
        {dialog === 'cancel' ? (
          <ConfirmDialog
            title={t('calendar.cancelTitle')}
            description={t('calendar.cancelHelp')}
            confirmLabel={t('calendar.cancel')}
            askReason
            reasonRequired
            destructive
            onConfirm={(text) => appointmentApi.cancel(organizationId, appointment.id, text).then(onChanged)}
            onClose={() => setDialog(null)}
          />
        ) : null}
        {dialog === 'no-show' ? (
          <ConfirmDialog
            title={t('calendar.noShowTitle')}
            description={t('calendar.noShowHelp')}
            confirmLabel={t('calendar.noShow')}
            onConfirm={() => appointmentApi.status(organizationId, appointment.id, 'NO_SHOW').then(onChanged)}
            onClose={() => setDialog(null)}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  )
}

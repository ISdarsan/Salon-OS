import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { deviceTimeZone, formatDayIn, formatTimeIn, zonedLocalToInstant } from '@/lib/datetime'
import { portalApi } from '@/services/portalService'
import type { PortalAppointment, PortalMe } from '@/types/portal'

/** Shown on every customer screen that needs a customer record while the salon is still confirming the account link. */
export function LinkPendingNotice({ me }: { me: PortalMe | null }) {
  const { t } = useTranslation()
  if (me?.state !== 'link_pending') return null
  return (
    <p role="status" className="rounded-xl border border-[var(--copper)]/40 bg-[var(--copper)]/10 p-4 text-sm">
      {t('cportal.linkPending')}
    </p>
  )
}

export function AppointmentCard({
  appointment,
  organizationId,
  onChanged,
}: {
  appointment: PortalAppointment
  organizationId: string
  onChanged: () => void
}) {
  const { t, i18n } = useTranslation()
  const zone = appointment.timezone ?? deviceTimeZone()
  const [dialog, setDialog] = useState<'withdraw' | 'change' | null>(null)
  return (
    <li className="reveal lift space-y-3 rounded-2xl border bg-card p-4 text-sm shadow-card">
      <div className="flex items-start gap-3">
        <div
          aria-hidden="true"
          className="flex size-14 shrink-0 flex-col items-center justify-center rounded-xl bg-sidebar text-sidebar-accent-foreground"
        >
          <span className="text-[0.6rem] font-medium tracking-widest text-sidebar-primary uppercase">
            {new Intl.DateTimeFormat(i18n.language, { month: 'short', timeZone: zone }).format(
              new Date(appointment.starts_at),
            )}
          </span>
          <span className="text-xl leading-none font-semibold tabular-nums">
            {new Intl.DateTimeFormat(i18n.language, { day: 'numeric', timeZone: zone }).format(
              new Date(appointment.starts_at),
            )}
          </span>
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-semibold">
            {formatDayIn(appointment.starts_at, zone, i18n.language)},{' '}
            {formatTimeIn(appointment.starts_at, zone, i18n.language)}
          </p>
          <p className="text-muted-foreground">{appointment.branch_name}</p>
        </div>
        <AppointmentStatusBadge status={appointment.status} />
      </div>
      <p>{appointment.services.join(', ')}</p>
      <p className="text-muted-foreground">
        {appointment.stylist_name
          ? t('cportal.stylistIs', { name: appointment.stylist_name })
          : appointment.preferred_stylist_name
            ? t('cportal.stylistPreferred', { name: appointment.preferred_stylist_name })
            : t('cportal.stylistNone')}
      </p>
      {appointment.status === 'PENDING' ? <p className="text-muted-foreground">{t('cportal.awaiting')}</p> : null}
      {appointment.needs_manual_review ? <p className="text-muted-foreground">{t('cportal.manualReview')}</p> : null}
      {appointment.can_withdraw || appointment.can_request_change ? (
        <div className="flex flex-wrap gap-2">
          {appointment.can_withdraw ? (
            <Button size="sm" variant="outline" onClick={() => setDialog('withdraw')}>
              {t('cportal.withdraw')}
            </Button>
          ) : null}
          {appointment.can_request_change ? (
            <Button size="sm" variant="outline" onClick={() => setDialog('change')}>
              {t('cportal.askChange')}
            </Button>
          ) : null}
        </div>
      ) : null}
      {dialog === 'withdraw' ? (
        <ConfirmDialog
          title={t('cportal.withdrawTitle')}
          description={t('cportal.withdrawHelp')}
          confirmLabel={t('cportal.withdraw')}
          destructive
          onConfirm={() => portalApi.withdraw(organizationId, appointment.id).then(onChanged)}
          onClose={() => setDialog(null)}
        />
      ) : null}
      {dialog === 'change' ? (
        <ChangeSheet
          organizationId={organizationId}
          appointment={appointment}
          zone={zone}
          onClose={() => setDialog(null)}
          onSent={onChanged}
        />
      ) : null}
    </li>
  )
}

function ChangeSheet({
  organizationId,
  appointment,
  zone,
  onClose,
  onSent,
}: {
  organizationId: string
  appointment: PortalAppointment
  zone: string
  onClose: () => void
  onSent: () => void
}) {
  const { t } = useTranslation()
  const [kind, setKind] = useState<'reschedule' | 'cancel'>('reschedule')
  const [message, setMessage] = useState('')
  const [preferred, setPreferred] = useState('')
  const [missing, setMissing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [sent, setSent] = useState(false)
  // Refresh the list only when the sheet closes, so the confirmation message is not swept away by a reload.
  const close = () => {
    onClose()
    if (sent) onSent()
  }

  const submit = async () => {
    if (!message.trim()) return setMissing(true)
    setMissing(false)
    setBusy(true)
    setFailure(null)
    try {
      await portalApi.requestChange(organizationId, appointment.id, {
        kind,
        message: message.trim(),
        ...(kind === 'reschedule' && preferred
          ? { preferred_starts_at: zonedLocalToInstant(preferred, zone).toISOString() }
          : {}),
      })
      setSent(true)
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => !open && close()}>
      <SheetContent side="bottom" className="mx-auto w-full max-w-lg rounded-t-xl pb-4 sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>{t('cportal.changeTitle')}</SheetTitle>
          <SheetDescription>{t('cportal.changeHelp')}</SheetDescription>
        </SheetHeader>
        <div className="space-y-4 px-4">
          {sent ? (
            <p role="status" className="text-sm font-medium">
              {t('cportal.changeSent')}
            </p>
          ) : (
            <>
              <SelectField
                label={t('cportal.changeKind')}
                value={kind}
                onChange={(e) => setKind(e.target.value as 'reschedule' | 'cancel')}
              >
                <option value="reschedule">{t('cportal.changeReschedule')}</option>
                <option value="cancel">{t('cportal.changeCancel')}</option>
              </SelectField>
              {kind === 'reschedule' ? (
                <FormField
                  label={t('cportal.changePreferred')}
                  type="datetime-local"
                  value={preferred}
                  onChange={(e) => setPreferred(e.target.value)}
                />
              ) : null}
              <FormField
                label={t('cportal.changeMessage')}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                error={missing ? { key: 'cportal.changeMessageRequired' } : null}
              />
              <FormError error={failure} />
            </>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={close}>
              {sent ? t('actions.close') : t('actions.cancel')}
            </Button>
            {sent ? null : (
              <Button type="button" disabled={busy} onClick={() => void submit()}>
                {busy ? t('actions.saving') : t('cportal.changeSend')}
              </Button>
            )}
          </div>
        </div>
      </SheetContent>
    </Sheet>
  )
}

export function BackToPortal() {
  const { t } = useTranslation()
  return (
    <Link to="/customer" className="text-sm underline-offset-4 hover:underline">
      {t('cportal.backHome')}
    </Link>
  )
}

import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useBranch } from '@/features/branch/useBranch'
import { usePermissions } from '@/features/permissions/usePermissions'
import { deviceTimeZone, zonedLocalToInstant } from '@/lib/datetime'
import { Perm } from '@/lib/permissions'
import { ApiError } from '@/services/apiClient'
import { appointmentApi, customerApi } from '@/services/phase4Service'
import { CustomerPicker, ServicePicker, StylistChoice, type CustomerChoice, type ServiceSelection } from './pickers'

interface BookingSheetProps {
  organizationId: string
  mode: 'appointment' | 'walk-in'
  /** Pre-filled wall-clock start ('YYYY-MM-DDTHH:mm') when opened from a calendar slot. */
  initialStart?: string
  onClose: () => void
  onSaved: () => void
}

/**
 * One form for receptionist-created appointments and walk-ins. It never invents a duration or an end time:
 * when a chosen service has no confirmed duration the person may state an end time themselves or leave it for
 * manual scheduling.
 */
export function BookingSheet({ organizationId, mode, initialStart = '', onClose, onSaved }: BookingSheetProps) {
  const { t } = useTranslation()
  const { branches, selectedBranchId } = useBranch()
  const permissions = usePermissions()
  const walkIn = mode === 'walk-in'

  const [chosenBranch, setBranchId] = useState('')
  const branchId = chosenBranch || selectedBranchId || (branches.length === 1 ? (branches[0]?.id ?? '') : '')
  const [customer, setCustomer] = useState<CustomerChoice>(null)
  const [services, setServices] = useState<ServiceSelection[]>([])
  const [start, setStart] = useState(initialStart)
  const [end, setEnd] = useState('')
  const [staffId, setStaffId] = useState('')
  const [note, setNote] = useState('')
  const [internalNote, setInternalNote] = useState('')
  const [confirmNow, setConfirmNow] = useState(false)
  const [override, setOverride] = useState(false)
  const [problems, setProblems] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const branch = branches.find((b) => b.id === branchId)
  const timeZone = branch?.timezone ?? deviceTimeZone()
  const canAssign = branchId ? permissions.can(Perm.APPOINTMENT_ASSIGN, branchId) : false
  const canConfirm = branchId ? permissions.can(Perm.APPOINTMENT_CONFIRM, branchId) : false
  const startIso = !walkIn && start ? zonedLocalToInstant(start, timeZone).toISOString() : null
  const conflict = failure instanceof ApiError && failure.code === 'stylist_unavailable' ? failure : null

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const found: string[] = []
    if (!branchId) found.push(t('booking.errors.branch'))
    if (!customer || (customer.kind === 'new' && !customer.fullName.trim())) found.push(t('booking.errors.customer'))
    if (services.length === 0) found.push(t('booking.errors.services'))
    if (!walkIn && !start) found.push(t('booking.errors.start'))
    setProblems(found)
    if (found.length > 0 || !customer) return

    setBusy(true)
    setFailure(null)
    const lines = services.map((s) => ({ service_id: s.serviceId, variant_id: s.variantId }))
    try {
      if (walkIn) {
        await appointmentApi.walkIn(organizationId, {
          branch_id: branchId,
          services: lines,
          ...(customer.kind === 'existing'
            ? { customer_id: customer.customer.id }
            : {
                new_customer: {
                  full_name: customer.fullName.trim(),
                  ...(customer.phone.trim() ? { phone: customer.phone.trim() } : {}),
                },
              }),
          ...(staffId ? (canAssign ? { staff_id: staffId } : { requested_staff_id: staffId }) : {}),
          ...(note.trim() ? { customer_note: note.trim() } : {}),
          override_schedule: override,
        })
      } else {
        const customerId =
          customer.kind === 'existing'
            ? customer.customer.id
            : (
                await customerApi.create(organizationId, {
                  full_name: customer.fullName.trim(),
                  phone: customer.phone.trim() || null,
                })
              ).id
        await appointmentApi.create(organizationId, {
          branch_id: branchId,
          customer_id: customerId,
          services: lines,
          starts_at: zonedLocalToInstant(start, timeZone).toISOString(),
          ...(end ? { ends_at: zonedLocalToInstant(end, timeZone).toISOString() } : {}),
          ...(staffId ? (canAssign ? { staff_id: staffId } : { requested_staff_id: staffId }) : {}),
          ...(note.trim() ? { customer_note: note.trim() } : {}),
          ...(internalNote.trim() ? { internal_note: internalNote.trim() } : {}),
          confirm: confirmNow && canConfirm,
          override_schedule: override,
        })
      }
      onSaved()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{walkIn ? t('booking.walkInTitle') : t('booking.newTitle')}</SheetTitle>
          <SheetDescription>{walkIn ? t('booking.walkInHelp') : t('booking.newHelp')}</SheetDescription>
        </SheetHeader>
        <form className="space-y-4 px-4 pb-6" onSubmit={(event) => void submit(event)} noValidate>
          {!selectedBranchId && branches.length !== 1 ? (
            <SelectField
              label={t('booking.branch')}
              value={branchId}
              onChange={(event) => setBranchId(event.target.value)}
            >
              <option value="">{t('actions.choose')}</option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </SelectField>
          ) : (
            <p className="text-sm text-muted-foreground">{t('booking.branchFixed', { name: branch?.name ?? '' })}</p>
          )}

          <CustomerPicker
            organizationId={organizationId}
            value={customer}
            onChange={setCustomer}
            branchId={branchId || null}
          />
          <ServicePicker organizationId={organizationId} value={services} onChange={setServices} />

          {walkIn ? (
            <p className="text-sm text-muted-foreground">{t('booking.arrivalNow')}</p>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                label={t('booking.startsAt')}
                type="datetime-local"
                value={start}
                onChange={(event) => setStart(event.target.value)}
              />
              <FormField
                label={t('booking.endsAt')}
                type="datetime-local"
                value={end}
                onChange={(event) => setEnd(event.target.value)}
              />
              <p className="text-xs text-muted-foreground sm:col-span-2">
                {branch?.timezone
                  ? t('booking.timesIn', { zone: branch.timezone })
                  : t('booking.timesInDevice', { zone: timeZone })}
              </p>
            </div>
          )}

          {branchId ? (
            <StylistChoice
              organizationId={organizationId}
              branchId={branchId}
              startsAt={startIso}
              services={services}
              value={staffId}
              onChange={setStaffId}
              label={canAssign ? t('booking.stylist') : t('booking.preferredStylist')}
              noneLabel={t('booking.assignLater')}
            />
          ) : null}

          <div className="space-y-1.5">
            <label htmlFor="booking-note" className="text-sm font-medium">
              {t('booking.customerNote')}
            </label>
            <textarea
              id="booking-note"
              rows={2}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm"
            />
          </div>
          {!walkIn ? (
            <div className="space-y-1.5">
              <label htmlFor="booking-internal" className="text-sm font-medium">
                {t('booking.internalNote')}
              </label>
              <textarea
                id="booking-internal"
                rows={2}
                value={internalNote}
                onChange={(event) => setInternalNote(event.target.value)}
                className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm"
              />
              <p className="text-xs text-muted-foreground">{t('booking.internalNoteHelp')}</p>
            </div>
          ) : null}
          {!walkIn && canConfirm ? (
            <CheckField
              label={t('booking.confirmNow')}
              checked={confirmNow}
              onChange={(event) => setConfirmNow(event.target.checked)}
            />
          ) : null}

          {problems.length > 0 ? (
            <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-destructive">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          ) : null}
          <FormError error={failure} />
          {failure instanceof ApiError && failure.reasons.length > 0 ? (
            <ul className="list-disc space-y-1 pl-5 text-sm text-destructive" aria-label={t('availability.whyNot')}>
              {failure.reasons.map((reason) => (
                <li key={reason}>{t(`availability.reasons.${reason}` as never)}</li>
              ))}
            </ul>
          ) : null}
          {conflict?.overridable && canAssign ? (
            <CheckField
              label={t('booking.overrideSchedule')}
              checked={override}
              onChange={(event) => setOverride(event.target.checked)}
            />
          ) : null}

          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              {t('actions.cancel')}
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? t('actions.saving') : walkIn ? t('booking.registerWalkIn') : t('booking.create')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}

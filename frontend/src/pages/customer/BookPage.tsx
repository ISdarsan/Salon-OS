import { CalendarPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { DataBoundary } from '@/components/DataBoundary'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { ServicePicker, StylistChoice, type ServiceSelection } from '@/components/scheduling/pickers'
import { Button } from '@/components/ui/button'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { deviceTimeZone, formatDayIn, formatTimeIn, zonedLocalToInstant } from '@/lib/datetime'
import { appointmentApi } from '@/services/phase4Service'
import type { Appointment } from '@/types/api'

/**
 * Customer self-service: request an appointment and follow its status. A request stays PENDING until a receptionist
 * or manager confirms it; the screen says so, and no internal notes or other customers' data are ever shown.
 */
export function BookPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.book')
  const { current } = useOrganization()
  const { branches, selectedBranchId } = useBranch()
  const organizationId = current?.id ?? ''

  const [chosenBranch, setBranchId] = useState('')
  const branchId = chosenBranch || selectedBranchId || (branches.length === 1 ? (branches[0]?.id ?? '') : '')
  const [services, setServices] = useState<ServiceSelection[]>([])
  const [start, setStart] = useState('')
  const [staffId, setStaffId] = useState('')
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [sent, setSent] = useState(false)
  const [withdrawing, setWithdrawing] = useState<Appointment | null>(null)
  const [changing, setChanging] = useState<Appointment | null>(null)

  const branch = branches.find((b) => b.id === branchId)
  const zone = branch?.timezone ?? deviceTimeZone()
  const mine = useResource(
    (signal) => appointmentApi.list(organizationId, { limit: 100 }, signal),
    [organizationId],
    !!organizationId,
  )

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!branchId || services.length === 0 || !start) return setProblem(t('book.errors.required'))
    setProblem(null)
    setBusy(true)
    setFailure(null)
    setSent(false)
    try {
      await appointmentApi.request(organizationId, {
        branch_id: branchId,
        services: services.map((s) => ({ service_id: s.serviceId, variant_id: s.variantId })),
        starts_at: zonedLocalToInstant(start, zone).toISOString(),
        ...(staffId ? { requested_staff_id: staffId } : {}),
        ...(note.trim() ? { customer_note: note.trim() } : {}),
      })
      setServices([])
      setStart('')
      setStaffId('')
      setNote('')
      setSent(true)
      mine.reload()
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="mx-auto max-w-2xl space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{t('book.title')}</h1>
        <p className="text-muted-foreground">{t('book.description')}</p>
      </div>

      <form
        className="space-y-4 rounded-2xl border p-5"
        onSubmit={(event) => void submit(event)}
        noValidate
        aria-label={t('book.request')}
      >
        <h2 className="text-base font-medium">{t('book.request')}</h2>
        {branches.length !== 1 ? (
          <SelectField
            label={t('booking.branch')}
            value={branchId}
            onChange={(e) => {
              setBranchId(e.target.value)
              setStaffId('')
            }}
          >
            <option value="">{t('actions.choose')}</option>
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </SelectField>
        ) : (
          <p className="text-sm text-muted-foreground">{t('booking.branchFixed', { name: branches[0]?.name ?? '' })}</p>
        )}
        <ServicePicker organizationId={organizationId} value={services} onChange={setServices} />
        <FormField
          label={t('book.when')}
          type="datetime-local"
          value={start}
          onChange={(e) => setStart(e.target.value)}
        />
        {branchId ? (
          <StylistChoice
            organizationId={organizationId}
            branchId={branchId}
            startsAt={null}
            services={services}
            value={staffId}
            onChange={setStaffId}
            label={t('booking.preferredStylist')}
            showAvailability={false}
            noneLabel={t('book.noPreference')}
          />
        ) : null}
        <div className="space-y-1.5">
          <label htmlFor="book-note" className="text-sm font-medium">
            {t('booking.customerNote')}
          </label>
          <textarea
            id="book-note"
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm"
          />
        </div>
        <p className="text-xs text-muted-foreground">{t('book.pendingNotice')}</p>
        {problem ? (
          <p role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        ) : null}
        {sent ? (
          <p role="status" className="text-sm font-medium">
            {t('book.sent')}
          </p>
        ) : null}
        <FormError error={failure} />
        <Button type="submit" disabled={busy}>
          {busy ? t('actions.saving') : t('book.submit')}
        </Button>
      </form>

      <section aria-labelledby="my-bookings" className="space-y-2">
        <h2 id="my-bookings" className="text-base font-medium">
          {t('book.myBookings')}
        </h2>
        <DataBoundary
          resource={mine}
          isEmpty={(page) => page.items.length === 0}
          emptyIcon={CalendarPlus}
          emptyTitle={t('book.emptyTitle')}
          emptyDescription={t('book.emptyDescription')}
          loadFailed={t('calendar.loadFailed')}
        >
          {(page) => (
            <ul className="space-y-2">
              {page.items.map((item) => (
                <li key={item.id} className="space-y-2 rounded-xl border p-4 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">
                      {formatDayIn(item.starts_at, item.timezone ?? zone, i18n.language)},{' '}
                      {formatTimeIn(item.starts_at, item.timezone ?? zone, i18n.language)}
                    </span>
                    <AppointmentStatusBadge status={item.status} />
                  </div>
                  <p className="text-muted-foreground">{item.services.map((s) => s.name).join(', ')}</p>
                  {item.staff ? (
                    <p>
                      {t('calendar.stylist')}: {item.staff.name}
                    </p>
                  ) : item.requested_staff ? (
                    <p>
                      {t('calendar.preferred')}: {item.requested_staff.name}
                    </p>
                  ) : null}
                  {item.status === 'PENDING' ? <p className="text-muted-foreground">{t('book.awaiting')}</p> : null}
                  {item.cancelled_reason ? <p>{item.cancelled_reason}</p> : null}
                  <div className="flex flex-wrap gap-2">
                    {item.status === 'PENDING' ? (
                      <Button size="sm" variant="outline" onClick={() => setWithdrawing(item)}>
                        {t('book.withdraw')}
                      </Button>
                    ) : null}
                    {item.status === 'PENDING' || item.status === 'CONFIRMED' ? (
                      <Button size="sm" variant="outline" onClick={() => setChanging(item)}>
                        {t('book.askChange')}
                      </Button>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </DataBoundary>
      </section>

      {withdrawing ? (
        <ConfirmDialog
          title={t('book.withdrawTitle')}
          description={t('book.withdrawHelp')}
          confirmLabel={t('book.withdraw')}
          destructive
          onConfirm={() => appointmentApi.cancel(organizationId, withdrawing.id, null).then(mine.reload)}
          onClose={() => setWithdrawing(null)}
        />
      ) : null}
      {changing ? (
        <ConfirmDialog
          title={t('book.changeTitle')}
          description={t('book.changeHelp')}
          confirmLabel={t('book.sendChange')}
          askReason
          reasonRequired
          reasonLabel={t('book.changeMessage')}
          onConfirm={(message) =>
            appointmentApi.changeRequest(organizationId, changing.id, { kind: 'reschedule', message }).then(mine.reload)
          }
          onClose={() => setChanging(null)}
        />
      ) : null}
    </section>
  )
}

import { PageHeader } from '@/components/ui/page-header'
import { CalendarClock, CheckCircle2 } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { AppointmentStatusBadge } from '@/components/scheduling/AppointmentStatusBadge'
import { Button } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { deviceTimeZone, formatDayIn, formatTimeIn, zonedLocalToInstant } from '@/lib/datetime'
import { useFormatters } from '@/lib/format'
import { cn } from '@/lib/utils'
import { ApiError } from '@/services/apiClient'
import { portalApi } from '@/services/portalService'
import type { PortalAppointment } from '@/types/portal'
import { LinkPendingNotice } from './portalUi'
import { usePortalMe } from './usePortalMe'

const STEPS = ['branch', 'services', 'stylist', 'time', 'review'] as const
type Step = (typeof STEPS)[number]

/**
 * Request an appointment in five steps. The result is always a PENDING request that the salon confirms; the customer
 * can only state a PREFERRED stylist. Times appear only when the server can verify them; otherwise the customer asks for
 * a time and the salon reviews it (nothing is guessed).
 */
export function BookPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('cportal.nav.book')
  const format = useFormatters()
  const { organizationId, me } = usePortalMe()
  const [step, setStep] = useState<Step>('branch')
  const [branchId, setBranchId] = useState('')
  const [picked, setPicked] = useState<Record<string, string | null>>({})
  const [stylistId, setStylistId] = useState('')
  const [date, setDate] = useState('')
  const [slot, setSlot] = useState('')
  const [manual, setManual] = useState('')
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)
  const [done, setDone] = useState<PortalAppointment | null>(null)

  const branches = useResource(
    (signal) => portalApi.branches(organizationId, signal),
    [organizationId],
    !!organizationId,
  )
  const effectiveBranch = branchId || (branches.data?.length === 1 ? (branches.data[0]?.id ?? '') : '')
  const branch = branches.data?.find((b) => b.id === effectiveBranch)
  const zone = branch?.timezone ?? deviceTimeZone()
  const catalogue = useResource(
    (signal) => portalApi.catalogue(organizationId, effectiveBranch || undefined, signal),
    [organizationId, effectiveBranch],
    !!organizationId && !!effectiveBranch,
  )
  const stylists = useResource(
    (signal) => portalApi.stylists(organizationId, effectiveBranch, signal),
    [organizationId, effectiveBranch],
    !!organizationId && !!effectiveBranch,
  )
  const selectedIds = Object.keys(picked)
  const serviceParams = selectedIds.map((id) => (picked[id] ? `${id}:${picked[id]}` : id))
  const availability = useResource(
    (signal) =>
      portalApi.availability(
        organizationId,
        { branch_id: effectiveBranch, date, services: serviceParams, ...(stylistId ? { staff_id: stylistId } : {}) },
        signal,
      ),
    [organizationId, effectiveBranch, date, serviceParams.join(','), stylistId],
    step === 'time' && !!date && !!effectiveBranch && selectedIds.length > 0,
  )

  const slots = (availability.data?.slots ?? []).filter((s) => !stylistId || s.stylist_ids.includes(stylistId))
  const startsAt = slot || (manual ? zonedLocalToInstant(manual, zone).toISOString() : '')
  const stylistName = stylists.data?.find((s) => s.id === stylistId)?.name
  const chosenServices = catalogue.data?.services.filter((s) => s.id in picked) ?? []

  const go = (target: Step) => {
    setProblem(null)
    setStep(target)
  }
  const next = () => {
    if (step === 'branch' && !effectiveBranch) return setProblem(t('cportal.book.errors.branch'))
    if (step === 'services' && selectedIds.length === 0) return setProblem(t('cportal.book.errors.services'))
    if (step === 'time' && !startsAt) return setProblem(t('cportal.book.errors.time'))
    go(STEPS[STEPS.indexOf(step) + 1] ?? 'review')
  }

  const submit = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const result = await portalApi.book(organizationId, {
        branch_id: effectiveBranch,
        services: selectedIds.map((id) => ({ service_id: id, variant_id: picked[id] ?? null })),
        starts_at: startsAt,
        ...(stylistId ? { requested_staff_id: stylistId } : {}),
        ...(note.trim() ? { customer_note: note.trim() } : {}),
      })
      setDone(result)
    } catch (error) {
      setFailure(error)
      if (error instanceof ApiError && error.code === 'slot_unavailable') {
        setSlot('')
        availability.reload()
        setStep('time')
      }
      if (error instanceof ApiError && error.code === 'outside_business_hours') {
        setStep('time')
      }
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    const month = new Intl.DateTimeFormat(i18n.language, { month: 'short', timeZone: zone }).format(new Date(done.starts_at))
    const day = new Intl.DateTimeFormat(i18n.language, { day: 'numeric', timeZone: zone }).format(new Date(done.starts_at))
    return (
      <section className="page-enter mx-auto max-w-lg space-y-6 text-center" aria-live="polite">
        <span className="pop-in mx-auto grid size-16 place-items-center rounded-full bg-primary text-primary-foreground">
          <CheckCircle2 className="size-8" aria-hidden="true" />
        </span>
        <div className="space-y-1.5">
          <h1 className="hero-title text-3xl">{t('cportal.book.sentTitle')}</h1>
          <p className="text-muted-foreground">{t('cportal.book.sentText')}</p>
        </div>
        <div className="reveal relative mx-auto flex max-w-sm overflow-hidden rounded-[1.75rem] border bg-card text-left shadow-raised">
          <div className="relative flex w-28 shrink-0 flex-col items-center justify-center gap-0.5 bg-sidebar px-2 py-6 text-center text-sidebar-accent-foreground">
            <span className="text-[0.62rem] font-semibold tracking-[0.16em] text-sidebar-primary uppercase">{month}</span>
            <span className="hero-title text-4xl leading-none">{day}</span>
          </div>
          <div className="min-w-0 flex-1 space-y-2 p-5">
            <div className="flex items-start justify-between gap-2">
              <span className="font-semibold">{formatTimeIn(done.starts_at, zone, i18n.language)}</span>
              <AppointmentStatusBadge status={done.status} />
            </div>
            <p className="text-sm">{done.services.join(', ')}</p>
            <p className="text-sm text-muted-foreground">
              {done.availability_verified ? t('cportal.book.verified') : t('cportal.book.notVerified')}
            </p>
          </div>
        </div>
        <Button render={<Link to="/customer/appointments" />} size="lg">
          {t('cportal.book.viewAppointments')}
        </Button>
      </section>
    )
  }

  const currentIndex = STEPS.indexOf(step)

  return (
    <section className="mx-auto max-w-5xl space-y-6">
      <PageHeader title={t('cportal.nav.book')} description={t('cportal.book.intro')} />
      <LinkPendingNotice me={me.data} />

      {/* A running line, not a wizard of numbered circles: the whole journey stays readable at a glance, and the
          appointment itself (not a step count) is the thing being built. */}
      <div className="space-y-2">
        <ol className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1" aria-label={t('cportal.book.progress')}>
          {STEPS.filter((s) => s !== 'review').map((s, index, arr) => {
            const stepIndex = STEPS.indexOf(s)
            const reached = stepIndex <= currentIndex
            const active = s === step
            return (
              <li key={s} className="flex items-baseline gap-2.5">
                {(() => {
                  const label = (
                    <button
                      type="button"
                      disabled={!reached}
                      aria-current={active ? 'step' : undefined}
                      onClick={() => reached && go(s)}
                      className={cn(
                        'font-heading text-lg transition-colors disabled:cursor-default sm:text-xl',
                        active ? 'text-foreground underline decoration-[var(--copper)] decoration-2 underline-offset-[0.3em]' : reached ? 'text-foreground/70 hover:text-foreground' : 'text-muted-foreground/50',
                      )}
                    >
                      {t(`cportal.book.steps.${s}`)}
                    </button>
                  )
                  // The current step's label is the page's one on-screen heading, so it stays discoverable to
                  // assistive tech and keeps a real heading even though the step title is no longer a separate line.
                  return active ? <h2 className="inline">{label}</h2> : label
                })()}
                {index < arr.length - 1 ? <span aria-hidden="true" className="text-muted-foreground/40">·</span> : null}
              </li>
            )
          })}
        </ol>
        <div className="h-px w-full bg-border">
          <div
            className="h-px bg-primary transition-[width] duration-500 ease-out"
            style={{ width: `${(Math.min(currentIndex, STEPS.length - 2) / (STEPS.length - 2)) * 100}%` }}
          />
        </div>
      </div>

      {step === 'review' ? <h2 className="font-heading text-lg sm:text-xl">{t('cportal.book.steps.review')}</h2> : null}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start">
        <div key={step} className="reveal space-y-4 lg:order-1">
      {step === 'branch' ? (
        <div className="space-y-2">
          {branches.data?.length === 1 ? (
            <p className="text-sm">{t('cportal.book.onlyBranch', { name: branches.data[0]?.name ?? '' })}</p>
          ) : (
            <ul className="space-y-2">
              {branches.data?.map((b) => (
                <li key={b.id}>
                  <label className="lift press flex min-h-16 cursor-pointer items-center gap-3 rounded-2xl border bg-card p-4 shadow-card has-checked:border-primary has-checked:bg-accent/60 has-checked:shadow-raised has-focus-visible:ring-2 has-focus-visible:ring-ring">
                    <input
                      type="radio"
                      name="branch"
                      checked={effectiveBranch === b.id}
                      onChange={() => setBranchId(b.id)}
                      className="size-4 accent-primary"
                    />
                    <span>
                      <span className="block font-medium">{b.name}</span>
                      {b.city ? <span className="block text-sm text-muted-foreground">{b.city}</span> : null}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          {branches.data?.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('cportal.book.noBranches')}</p>
          ) : null}
        </div>
      ) : null}

      {step === 'services' ? (
        <div className="space-y-2">
          {catalogue.data?.services.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('cportal.noServicesDescription')}</p>
          ) : null}
          <ul className="space-y-2">
            {catalogue.data?.services.map((service) => {
              const on = service.id in picked
              return (
                <li key={service.id} className="space-y-2 rounded-2xl border bg-card p-4 shadow-card">
                  <label className="flex min-h-10 cursor-pointer items-center gap-3">
                    <input
                      type="checkbox"
                      className="size-4 accent-primary"
                      checked={on}
                      onChange={(e) =>
                        setPicked((current) => {
                          const copy = { ...current }
                          if (e.target.checked) copy[service.id] = null
                          else delete copy[service.id]
                          return copy
                        })
                      }
                    />
                    <span className="font-medium">{service.name}</span>
                  </label>
                  {on && service.variants.length > 0 ? (
                    <SelectField
                      label={t('cportal.book.option', { service: service.name })}
                      value={picked[service.id] ?? ''}
                      onChange={(e) => setPicked((c) => ({ ...c, [service.id]: e.target.value || null }))}
                    >
                      <option value="">{t('cportal.book.anyOption')}</option>
                      {service.variants.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label ?? t('cportal.standardOption')} —{' '}
                          {v.price === null ? t('cportal.priceNotPublished') : format.currency(Number(v.price))}
                        </option>
                      ))}
                    </SelectField>
                  ) : null}
                </li>
              )
            })}
          </ul>
        </div>
      ) : null}

      {step === 'stylist' ? (
        <div className="space-y-2">
          <SelectField
            label={t('cportal.book.preferredStylist')}
            value={stylistId}
            onChange={(e) => setStylistId(e.target.value)}
          >
            <option value="">{t('cportal.book.noPreference')}</option>
            {stylists.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
          <p className="text-sm text-muted-foreground">{t('cportal.book.preferenceHelp')}</p>
        </div>
      ) : null}

      {step === 'time' ? (
        <div className="space-y-3">
          <FormField
            label={t('cportal.book.date')}
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value)
              setSlot('')
            }}
          />
          {date && availability.loading ? <p className="text-sm text-muted-foreground">{t('common.loading')}</p> : null}
          {availability.error ? <FormError error={availability.error} /> : null}
          {failure ? <FormError error={failure} /> : null}
          {availability.data && !availability.data.manual_review_required ? (
            slots.length > 0 ? (
              <div
                role="radiogroup"
                aria-label={t('cportal.book.availableTimes')}
                className="grid grid-cols-3 gap-2 sm:grid-cols-4"
              >
                {slots.map((s) => (
                  <button
                    key={s.starts_at}
                    type="button"
                    role="radio"
                    aria-checked={slot === s.starts_at}
                    onClick={() => {
                      setSlot(s.starts_at)
                      setManual('')
                    }}
                    className={`min-h-11 rounded-lg border text-sm font-medium focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none ${slot === s.starts_at ? 'border-primary bg-primary text-primary-foreground' : 'hover:bg-muted'}`}
                  >
                    {formatTimeIn(s.starts_at, zone, i18n.language)}
                  </button>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground">{t('cportal.book.noSlots')}</p>
            )
          ) : null}
          {availability.data?.manual_review_required ? (
            <div className="space-y-3 rounded-xl border border-[var(--copper)]/40 bg-[var(--copper)]/10 p-4">
              <p className="text-sm font-medium">{t('cportal.book.manualTitle')}</p>
              <p className="text-sm">{t('cportal.book.manualText')}</p>
              <ul className="list-disc pl-5 text-xs text-muted-foreground">
                {availability.data.reasons.map((r) => (
                  <li key={r}>{t(`cportal.reasons.${r}` as never)}</li>
                ))}
              </ul>
              <FormField
                label={t('cportal.book.preferredTime')}
                type="datetime-local"
                value={manual}
                onChange={(e) => {
                  setManual(e.target.value)
                  setSlot('')
                }}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      {step === 'review' ? (
        <div className="space-y-4 rounded-2xl border border-dashed p-5">
          <p className="text-sm text-muted-foreground">{t('cportal.book.reviewIntro')}</p>
          <div className="space-y-1.5">
            <label htmlFor="portal-note" className="text-sm font-medium">
              {t('booking.customerNote')}
            </label>
            <textarea
              id="portal-note"
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              className="w-full rounded-lg border border-input bg-background px-2.5 py-2 text-sm"
            />
          </div>
          <p className="text-sm text-muted-foreground">{t('cportal.book.pendingNotice')}</p>
          <FormError error={failure} />
        </div>
      ) : null}

          {problem ? (
            <p role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          ) : null}

          <div className="flex justify-between gap-2 pt-2">
            <Button
              variant="outline"
              disabled={step === 'branch'}
              onClick={() => go(STEPS[Math.max(0, STEPS.indexOf(step) - 1)] ?? 'branch')}
            >
              {t('actions.previous')}
            </Button>
            {step === 'review' ? (
              <Button size="lg" disabled={busy || me.data?.state === 'link_pending'} onClick={() => void submit()}>
                {busy ? t('actions.saving') : t('cportal.book.send')}
              </Button>
            ) : (
              <Button size="lg" onClick={next}>
                {t('actions.next')}
              </Button>
            )}
          </div>
        </div>

        {/* The appointment being composed, visible and growing from the very first choice - not a hidden state kept
            back for a final "review" screen. */}
        <aside className="lg:sticky lg:top-4 lg:order-2">
          <LiveTicket
            branchName={branch?.name}
            services={chosenServices.map((s) => s.name)}
            stylistName={stylistName}
            startsAt={startsAt || null}
            manual={!!manual}
            zone={zone}
            language={i18n.language}
          />
        </aside>
      </div>
    </section>
  )
}

/**
 * The booking's one constant: what has been chosen so far, filling in as the customer moves through the journey.
 * Replaces a separate "review" screen with something present at every step.
 */
function LiveTicket({
  branchName,
  services,
  stylistName,
  startsAt,
  manual,
  zone,
  language,
}: {
  branchName: string | undefined
  services: string[]
  stylistName: string | undefined
  startsAt: string | null
  manual: boolean
  zone: string
  language: string
}) {
  const { t, i18n } = useTranslation()
  const hasAnything = !!branchName || services.length > 0 || !!stylistName || !!startsAt
  return (
    <div className="overflow-hidden rounded-[1.75rem] border bg-card shadow-card">
      {startsAt ? (
        <div className="flex items-center gap-4 bg-sidebar px-5 py-4 text-sidebar-accent-foreground">
          <div className="flex flex-col items-center leading-none">
            <span className="text-[0.6rem] font-semibold tracking-[0.14em] text-sidebar-primary uppercase">
              {new Intl.DateTimeFormat(language, { month: 'short', timeZone: zone }).format(new Date(startsAt))}
            </span>
            <span className="hero-title text-3xl">
              {new Intl.DateTimeFormat(language, { day: 'numeric', timeZone: zone }).format(new Date(startsAt))}
            </span>
          </div>
          <div className="min-w-0">
            <p className="font-semibold">{formatTimeIn(startsAt, zone, i18n.language)}</p>
            <p className="truncate text-xs text-sidebar-foreground/70">
              {formatDayIn(startsAt, zone, i18n.language)}
              {manual ? ` · ${t('cportal.book.toBeConfirmed')}` : ''}
            </p>
          </div>
        </div>
      ) : (
        <div className="flex items-center gap-3 border-b bg-muted/40 px-5 py-4">
          <CalendarClock className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm text-muted-foreground">{t('cportal.book.ticketPending')}</p>
        </div>
      )}
      <dl className="space-y-3 p-5 text-sm">
        {!hasAnything ? (
          <p className="text-sm text-muted-foreground">{t('cportal.book.ticketEmpty')}</p>
        ) : (
          <>
            {branchName ? (
              <div>
                <dt className="text-xs tracking-wide text-muted-foreground uppercase">{t('cportal.book.reviewBranch')}</dt>
                <dd>{branchName}</dd>
              </div>
            ) : null}
            {services.length > 0 ? (
              <div>
                <dt className="text-xs tracking-wide text-muted-foreground uppercase">{t('cportal.book.reviewServices')}</dt>
                <dd>{services.join(', ')}</dd>
              </div>
            ) : null}
            {stylistName ? (
              <div>
                <dt className="text-xs tracking-wide text-muted-foreground uppercase">{t('cportal.book.reviewStylist')}</dt>
                <dd>{stylistName}</dd>
              </div>
            ) : null}
          </>
        )}
      </dl>
    </div>
  )
}

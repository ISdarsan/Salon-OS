import { CheckCircle2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { DataBoundary } from '@/components/DataBoundary'
import { FormError } from '@/components/FormError'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { Button, buttonVariants } from '@/components/ui/button'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { addDays, dateKey, formatDayIn, formatTimeIn } from '@/lib/datetime'
import { ApiError } from '@/services/apiClient'
import { publicApi } from '@/services/publicService'
import type { OtpIssued, PublicBookingCreated, PublicService } from '@/types/public'
import { PublicLayout } from './PublicLayout'

const STEPS = ['branch', 'services', 'time', 'details'] as const
type Step = (typeof STEPS)[number]

/** `<service id>` or `<service id>:<option id>`, the form the slots endpoint takes. */
const token = (serviceId: string, variantId: string | undefined) =>
  variantId ? `${serviceId}:${variantId}` : serviceId

/**
 * Book without an account: branch, services, a time the server has verified as free, then a code sent to the phone.
 * The result is a held request the salon confirms; the page never invents a time and never shows other people's data.
 */
export function PublicBookingPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('pub.book.title')
  const { slug = '' } = useParams()
  const [step, setStep] = useState<Step>('branch')
  const [branchId, setBranchId] = useState('')
  const [picked, setPicked] = useState<Record<string, string>>({}) // service id -> option id ('' = standard)
  const [stylistId, setStylistId] = useState('')
  const [date, setDate] = useState('')
  const [slot, setSlot] = useState('')
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [note, setNote] = useState('')
  const [issued, setIssued] = useState<OtpIssued | null>(null)
  const [verified, setVerified] = useState(false)
  const [wait, setWait] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const [failure, setFailure] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<PublicBookingCreated | null>(null)

  const branches = useResource((signal) => publicApi.branches(slug, signal), [slug], !!slug)
  const onlyBranch = branches.data?.length === 1 ? (branches.data[0]?.id ?? '') : ''
  const activeBranch = branchId || onlyBranch
  const branch = branches.data?.find((b) => b.id === activeBranch)
  const zone = branch?.timezone ?? 'UTC'
  const services = useResource(
    (signal) => publicApi.services(slug, activeBranch, signal),
    [slug, activeBranch],
    !!activeBranch,
  )
  const stylists = useResource(
    (signal) => publicApi.stylists(slug, activeBranch, signal),
    [slug, activeBranch],
    !!activeBranch,
  )
  const chosen = Object.entries(picked).map(([id, option]) => token(id, option || undefined))
  const slots = useResource(
    (signal) => publicApi.slots(slug, activeBranch, date, chosen, stylistId || undefined, signal),
    [slug, activeBranch, date, chosen.join(','), stylistId],
    step === 'time' && !!activeBranch && !!date && chosen.length > 0,
  )

  useEffect(() => {
    if (wait <= 0) return
    const timer = window.setTimeout(() => setWait((w) => w - 1), 1000)
    return () => window.clearTimeout(timer)
  }, [wait])

  const [now] = useState(() => new Date())
  const today = dateKey(now, zone)
  const stepIndex = STEPS.indexOf(step)

  const go = (next: Step) => {
    setProblem(null)
    setFailure(null)
    setStep(next)
  }
  const toggle = (service: PublicService) =>
    setPicked((current) => {
      const next = { ...current }
      if (service.id in next) delete next[service.id]
      else if (Object.keys(next).length < 5) next[service.id] = service.variants[0]?.id ?? ''
      return next
    })

  const sendCode = async () => {
    setProblem(null)
    setFailure(null)
    if (phone.trim().length < 8) return setProblem(t('pub.book.needPhone'))
    setBusy(true)
    try {
      const result = await publicApi.requestCode(slug, phone.trim())
      setIssued(result)
      setVerified(false)
      setWait(result.resend_after_seconds)
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  const checkCode = async () => {
    setProblem(null)
    setFailure(null)
    if (!issued || !/^[0-9]{6}$/.test(code)) return setProblem(t('pub.book.needCode'))
    setBusy(true)
    try {
      await publicApi.verifyCode(slug, { phone: phone.trim(), verification_id: issued.verification_id, code })
      setVerified(true)
    } catch (error) {
      setFailure(error)
    } finally {
      setBusy(false)
    }
  }
  const submit = async () => {
    setProblem(null)
    setFailure(null)
    if (!name.trim()) return setProblem(t('pub.book.needName'))
    if (!issued || !verified) return setProblem(t('pub.book.needVerified'))
    setBusy(true)
    try {
      setDone(
        await publicApi.book(slug, {
          branch_id: activeBranch,
          services: Object.entries(picked).map(([service_id, option]) => ({
            service_id,
            variant_id: option || null,
          })),
          starts_at: slot,
          stylist_id: stylistId || null,
          name: name.trim(),
          phone: phone.trim(),
          verification_id: issued.verification_id,
          note: note.trim() || null,
        }),
      )
    } catch (error) {
      if (error instanceof ApiError && error.code === 'slot_unavailable') {
        setProblem(t('pub.book.slotTaken'))
        setSlot('')
        setStep('time')
        slots.reload()
      } else setFailure(error)
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return (
      <PublicLayout>
        <section className="space-y-4 rounded-2xl border p-5" aria-live="polite">
          <CheckCircle2 className="size-8 text-primary" aria-hidden="true" />
          <h1 className="text-xl font-semibold">{t('pub.book.doneTitle')}</h1>
          <p className="text-sm text-muted-foreground">{t('pub.book.doneBody')}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="font-medium">{t('pub.book.when')}</dt>
            <dd>
              {formatDayIn(done.starts_at, zone, i18n.language)}, {formatTimeIn(done.starts_at, zone, i18n.language)}
            </dd>
            {done.stylist_name ? (
              <>
                <dt className="font-medium">{t('pub.book.with')}</dt>
                <dd>{done.stylist_name}</dd>
              </>
            ) : null}
            <dt className="font-medium">{t('pub.book.holdUntil')}</dt>
            <dd>
              {formatDayIn(done.expires_at, zone, i18n.language)}, {formatTimeIn(done.expires_at, zone, i18n.language)}
            </dd>
          </dl>
          <p className="text-sm text-muted-foreground">{t('pub.book.manageHelp')}</p>
          <Link to={`/booking/${done.manage_token}`} className={`${buttonVariants()} w-full`}>
            {t('pub.book.manage')}
          </Link>
        </section>
      </PublicLayout>
    )
  }

  return (
    <PublicLayout>
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold">{t('pub.book.title')}</h1>
        <p className="text-sm text-muted-foreground">{t('pub.book.lead')}</p>
      </div>
      <ol className="flex gap-2 text-xs" aria-label={t('pub.book.stepOf', { n: stepIndex + 1, total: STEPS.length })}>
        {STEPS.map((s, i) => (
          <li
            key={s}
            aria-current={s === step ? 'step' : undefined}
            className={`flex-1 rounded-full border px-2 py-1 text-center ${s === step ? 'border-primary bg-primary text-primary-foreground' : i < stepIndex ? 'bg-muted' : 'text-muted-foreground'}`}
          >
            {t(`pub.book.steps.${s}`)}
          </li>
        ))}
      </ol>

      {step === 'branch' ? (
        <section className="space-y-3" aria-labelledby="pub-branch">
          <h2 id="pub-branch" className="text-base font-medium">
            {t('pub.book.pickBranch')}
          </h2>
          <DataBoundary
            resource={branches}
            isEmpty={(d) => d.length === 0}
            emptyTitle={t('pub.book.noBranches')}
            loadFailed={t('pub.loadFailed')}
          >
            {(list) => (
              <ul className="space-y-2">
                {list.map((b) => (
                  <li key={b.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setBranchId(b.id)
                        setPicked({})
                        go('services')
                      }}
                      className="min-h-12 w-full rounded-xl border px-4 py-3 text-left hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
                    >
                      <span className="block font-medium">{b.name}</span>
                      {b.city || b.address ? (
                        <span className="block text-sm text-muted-foreground">
                          {[b.address, b.city].filter(Boolean).join(', ')}
                        </span>
                      ) : null}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </DataBoundary>
          {onlyBranch ? (
            <Button className="w-full" onClick={() => go('services')}>
              {t('pub.book.next')}
            </Button>
          ) : null}
        </section>
      ) : null}

      {step === 'services' ? (
        <section className="space-y-3" aria-labelledby="pub-services">
          <h2 id="pub-services" className="text-base font-medium">
            {t('pub.book.pickServices')}
          </h2>
          <DataBoundary
            resource={services}
            isEmpty={(d) => d.length === 0}
            emptyTitle={t('pub.book.noServices')}
            loadFailed={t('pub.loadFailed')}
          >
            {(list) => (
              <ul className="space-y-2">
                {list.map((s) => {
                  const on = s.id in picked
                  return (
                    <li key={s.id} className={`rounded-xl border p-3 ${on ? 'border-primary' : ''}`}>
                      <label className="flex min-h-11 cursor-pointer items-start gap-3">
                        <input
                          type="checkbox"
                          className="mt-1 size-5"
                          checked={on}
                          onChange={() => toggle(s)}
                          aria-describedby={s.description ? `d-${s.id}` : undefined}
                        />
                        <span className="flex-1">
                          <span className="block font-medium">{s.name}</span>
                          {s.description ? (
                            <span id={`d-${s.id}`} className="block text-sm text-muted-foreground">
                              {s.description}
                            </span>
                          ) : null}
                          {s.duration_minutes ? (
                            <span className="block text-xs text-muted-foreground">
                              {t('pub.book.minutes', { n: s.duration_minutes })}
                            </span>
                          ) : null}
                        </span>
                      </label>
                      {on && s.variants.length > 0 ? (
                        <div className="mt-2 pl-8">
                          <SelectField
                            label={`${s.name}: ${t('pub.book.option')}`}
                            value={picked[s.id] ?? ''}
                            onChange={(event) => setPicked({ ...picked, [s.id]: event.target.value })}
                          >
                            {s.variants.map((v) => (
                              <option key={v.id} value={v.id}>
                                {v.label} · {t('pub.book.minutes', { n: v.duration_minutes })}
                                {v.price ? ` · ${v.price_is_starting ? `${t('pub.book.from')} ` : ''}${v.price}` : ''}
                              </option>
                            ))}
                          </SelectField>
                        </div>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            )}
          </DataBoundary>
          {problem ? (
            <p role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          ) : null}
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => go('branch')}>
              {t('pub.book.back')}
            </Button>
            <Button
              className="flex-1"
              onClick={() => (chosen.length ? go('time') : setProblem(t('pub.book.needServices')))}
            >
              {t('pub.book.next')}
            </Button>
          </div>
        </section>
      ) : null}

      {step === 'time' ? (
        <section className="space-y-3" aria-labelledby="pub-time">
          <h2 id="pub-time" className="sr-only">
            {t('pub.book.steps.time')}
          </h2>
          <SelectField
            label={t('pub.book.stylist')}
            value={stylistId}
            onChange={(event) => {
              setStylistId(event.target.value)
              setSlot('')
            }}
          >
            <option value="">{t('pub.book.anyStylist')}</option>
            {(stylists.data ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </SelectField>
          <FormField
            label={t('pub.book.date')}
            type="date"
            min={today}
            max={addDays(today, 30)}
            value={date}
            onChange={(event) => {
              setDate(event.target.value)
              setSlot('')
            }}
          />
          {date ? (
            <DataBoundary
              resource={slots}
              isEmpty={(d) => d.slots.length === 0}
              emptyTitle={t('pub.book.noSlots')}
              loadFailed={t('pub.loadFailed')}
            >
              {(d) => (
                <div role="radiogroup" aria-label={t('pub.book.slotsLabel')} className="grid grid-cols-3 gap-2">
                  {d.slots.map((s) => (
                    <button
                      key={s.starts_at}
                      type="button"
                      role="radio"
                      aria-checked={slot === s.starts_at}
                      onClick={() => setSlot(s.starts_at)}
                      className={`min-h-11 rounded-lg border text-sm font-medium focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none ${slot === s.starts_at ? 'border-primary bg-primary text-primary-foreground' : 'hover:bg-muted'}`}
                    >
                      {formatTimeIn(s.starts_at, d.timezone, i18n.language)}
                    </button>
                  ))}
                </div>
              )}
            </DataBoundary>
          ) : null}
          {problem ? (
            <p role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          ) : null}
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => go('services')}>
              {t('pub.book.back')}
            </Button>
            <Button className="flex-1" onClick={() => (slot ? go('details') : setProblem(t('pub.book.needTime')))}>
              {t('pub.book.next')}
            </Button>
          </div>
        </section>
      ) : null}

      {step === 'details' ? (
        <section className="space-y-4" aria-labelledby="pub-details">
          <h2 id="pub-details" className="sr-only">
            {t('pub.book.steps.details')}
          </h2>
          <FormField
            label={t('pub.book.name')}
            autoComplete="name"
            value={name}
            maxLength={100}
            onChange={(event) => setName(event.target.value)}
          />
          <div className="space-y-2">
            <FormField
              label={t('pub.book.phone')}
              type="tel"
              inputMode="tel"
              autoComplete="tel"
              value={phone}
              onChange={(event) => {
                setPhone(event.target.value)
                setVerified(false)
                setIssued(null)
              }}
            />
            <p className="text-xs text-muted-foreground">{t('pub.book.phoneHelp')}</p>
            <Button variant="outline" disabled={busy || wait > 0} onClick={() => void sendCode()}>
              {t('pub.book.sendCode')}
            </Button>
            {wait > 0 ? <p className="text-xs text-muted-foreground">{t('pub.book.resendIn', { n: wait })}</p> : null}
          </div>
          {issued && !verified ? (
            <div className="space-y-2">
              <p className="text-sm" role="status">
                {t('pub.book.codeSent')}
              </p>
              <FormField
                label={t('pub.book.code')}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))}
              />
              <Button variant="outline" disabled={busy} onClick={() => void checkCode()}>
                {t('pub.book.verify')}
              </Button>
            </div>
          ) : null}
          {verified ? (
            <p role="status" className="flex items-center gap-2 text-sm text-primary">
              <CheckCircle2 className="size-4" aria-hidden="true" />
              {t('pub.book.verified')}
            </p>
          ) : null}
          <FormField
            label={t('pub.book.note')}
            maxLength={500}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
          {problem ? (
            <p role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          ) : null}
          <FormError error={failure} />
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => go('time')}>
              {t('pub.book.back')}
            </Button>
            <Button className="flex-1" disabled={busy} onClick={() => void submit()}>
              {busy ? t('pub.book.submitting') : t('pub.book.submit')}
            </Button>
          </div>
        </section>
      ) : null}
    </PublicLayout>
  )
}

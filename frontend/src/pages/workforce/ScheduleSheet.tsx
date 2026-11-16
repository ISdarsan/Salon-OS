import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckField } from '@/components/forms/CheckField'
import { FormField } from '@/components/forms/FormField'
import { SelectField } from '@/components/forms/SelectField'
import { FormError } from '@/components/FormError'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { shortTime } from '@/lib/datetime'
import { scheduleApi } from '@/services/phase4Service'
import type { ScheduleRow, StaffSchedule } from '@/types/api'

const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const

interface DayState {
  on: boolean
  start: string
  end: string
  breakStart: string
  breakEnd: string
}

/** Start from the person's current pattern (if any). Nothing is pre-filled for a person with no schedule. */
function initialDays(rows: ScheduleRow[]): Record<number, DayState> {
  const live = rows.filter((row) => row.effective_to === null)
  return Object.fromEntries(
    WEEKDAYS.map((weekday) => {
      const row = live.find((r) => r.weekday === weekday)
      const brk = row?.breaks[0]
      return [
        weekday,
        {
          on: !!row,
          start: row ? shortTime(row.start_time) : '',
          end: row ? shortTime(row.end_time) : '',
          breakStart: brk ? shortTime(brk.start_time) : '',
          breakEnd: brk ? shortTime(brk.end_time) : '',
        },
      ]
    }),
  )
}

interface ScheduleSheetProps {
  organizationId: string
  branchId: string
  person: StaffSchedule
  canManage: boolean
  onClose: () => void
  onSaved: () => void
}

export function ScheduleSheet({ organizationId, branchId, person, canManage, onClose, onSaved }: ScheduleSheetProps) {
  const { t } = useTranslation()
  const [effectiveFrom, setEffectiveFrom] = useState('')
  const [days, setDays] = useState(() => initialDays(person.rows))
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<unknown>(null)

  const [overrideDate, setOverrideDate] = useState('')
  const [overrideKind, setOverrideKind] = useState<'day_off' | 'custom_hours'>('day_off')
  const [overrideStart, setOverrideStart] = useState('')
  const [overrideEnd, setOverrideEnd] = useState('')
  const [overrideReason, setOverrideReason] = useState('')

  const patch = (weekday: number, change: Partial<DayState>) =>
    setDays((current) => ({ ...current, [weekday]: { ...(current[weekday] as DayState), ...change } }))

  const run = async (action: () => Promise<unknown>) => {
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

  const saveWeek = (event: FormEvent) => {
    event.preventDefault()
    if (!effectiveFrom) return setProblem(t('schedules.errors.effectiveFrom'))
    const picked = WEEKDAYS.filter((weekday) => days[weekday]?.on)
    for (const weekday of picked) {
      const d = days[weekday] as DayState
      if (!d.start || !d.end || d.end <= d.start)
        return setProblem(t('schedules.errors.hours', { day: t(`weekdays.d${weekday}`) }))
      if ((d.breakStart || d.breakEnd) && (!d.breakStart || !d.breakEnd || d.breakEnd <= d.breakStart)) {
        return setProblem(t('schedules.errors.break', { day: t(`weekdays.d${weekday}`) }))
      }
    }
    setProblem(null)
    void run(() =>
      scheduleApi.save(organizationId, person.staff_id, {
        branch_id: branchId,
        effective_from: effectiveFrom,
        days: picked.map((weekday) => {
          const d = days[weekday] as DayState
          return {
            weekday,
            start_time: `${d.start}:00`,
            end_time: `${d.end}:00`,
            breaks: d.breakStart ? [{ start_time: `${d.breakStart}:00`, end_time: `${d.breakEnd}:00` }] : [],
          }
        }),
      }),
    )
  }

  const addOverride = (event: FormEvent) => {
    event.preventDefault()
    if (!overrideDate) return setProblem(t('schedules.errors.overrideDate'))
    if (overrideKind === 'custom_hours' && (!overrideStart || !overrideEnd || overrideEnd <= overrideStart)) {
      return setProblem(t('schedules.errors.overrideHours'))
    }
    setProblem(null)
    void run(() =>
      scheduleApi.addOverride(organizationId, person.staff_id, {
        branch_id: branchId,
        on_date: overrideDate,
        kind: overrideKind,
        ...(overrideKind === 'custom_hours'
          ? { start_time: `${overrideStart}:00`, end_time: `${overrideEnd}:00` }
          : {}),
        ...(overrideReason.trim().length >= 3 ? { reason: overrideReason.trim() } : {}),
      }),
    )
  }

  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{person.name}</SheetTitle>
          <SheetDescription>{t('schedules.sheetHelp')}</SheetDescription>
        </SheetHeader>
        <div className="space-y-6 px-4 pb-6">
          {!person.schedule_configured ? (
            <p role="note" className="rounded-lg border p-3 text-sm text-muted-foreground">
              {t('schedules.notConfigured')}
            </p>
          ) : null}

          <form className="space-y-4" onSubmit={saveWeek} noValidate aria-label={t('schedules.weekly')}>
            <h3 className="text-sm font-medium">{t('schedules.weekly')}</h3>
            {canManage ? (
              <FormField
                label={t('schedules.effectiveFrom')}
                type="date"
                value={effectiveFrom}
                onChange={(event) => setEffectiveFrom(event.target.value)}
              />
            ) : null}
            <ul className="space-y-3">
              {WEEKDAYS.map((weekday) => {
                const d = days[weekday] as DayState
                return (
                  <li key={weekday} className="space-y-2 rounded-lg border p-3">
                    <CheckField
                      label={t(`weekdays.d${weekday}`)}
                      checked={d.on}
                      disabled={!canManage}
                      onChange={(event) => patch(weekday, { on: event.target.checked })}
                    />
                    {d.on ? (
                      <div className="grid grid-cols-2 gap-3">
                        <FormField
                          label={t('schedules.start')}
                          type="time"
                          value={d.start}
                          disabled={!canManage}
                          onChange={(e) => patch(weekday, { start: e.target.value })}
                        />
                        <FormField
                          label={t('schedules.end')}
                          type="time"
                          value={d.end}
                          disabled={!canManage}
                          onChange={(e) => patch(weekday, { end: e.target.value })}
                        />
                        <FormField
                          label={t('schedules.breakStart')}
                          type="time"
                          value={d.breakStart}
                          disabled={!canManage}
                          onChange={(e) => patch(weekday, { breakStart: e.target.value })}
                        />
                        <FormField
                          label={t('schedules.breakEnd')}
                          type="time"
                          value={d.breakEnd}
                          disabled={!canManage}
                          onChange={(e) => patch(weekday, { breakEnd: e.target.value })}
                        />
                      </div>
                    ) : null}
                  </li>
                )
              })}
            </ul>
            {canManage ? (
              <Button type="submit" disabled={busy}>
                {busy ? t('actions.saving') : t('schedules.saveWeekly')}
              </Button>
            ) : null}
          </form>

          <section className="space-y-3" aria-labelledby="overrides-heading">
            <h3 id="overrides-heading" className="text-sm font-medium">
              {t('schedules.overrides')}
            </h3>
            {person.overrides.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('schedules.noOverrides')}</p>
            ) : null}
            <ul className="space-y-1 text-sm">
              {person.overrides.map((o) => (
                <li key={o.id} className="flex items-center justify-between gap-2 rounded-md bg-muted px-3 py-1.5">
                  <span>
                    {o.on_date} ·{' '}
                    {o.kind === 'day_off'
                      ? t('schedules.dayOff')
                      : `${shortTime(o.start_time ?? '')}–${shortTime(o.end_time ?? '')}`}
                    {o.reason ? ` · ${o.reason}` : ''}
                  </span>
                  {canManage ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => void run(() => scheduleApi.cancelOverride(organizationId, o.id))}
                    >
                      {t('schedules.cancelOverride')}
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
            {canManage ? (
              <form
                className="space-y-3 rounded-lg border p-3"
                onSubmit={addOverride}
                noValidate
                aria-label={t('schedules.addOverride')}
              >
                <FormField
                  label={t('schedules.overrideDate')}
                  type="date"
                  value={overrideDate}
                  onChange={(e) => setOverrideDate(e.target.value)}
                />
                <SelectField
                  label={t('schedules.overrideKind')}
                  value={overrideKind}
                  onChange={(e) => setOverrideKind(e.target.value as 'day_off' | 'custom_hours')}
                >
                  <option value="day_off">{t('schedules.dayOff')}</option>
                  <option value="custom_hours">{t('schedules.customHours')}</option>
                </SelectField>
                {overrideKind === 'custom_hours' ? (
                  <div className="grid grid-cols-2 gap-3">
                    <FormField
                      label={t('schedules.start')}
                      type="time"
                      value={overrideStart}
                      onChange={(e) => setOverrideStart(e.target.value)}
                    />
                    <FormField
                      label={t('schedules.end')}
                      type="time"
                      value={overrideEnd}
                      onChange={(e) => setOverrideEnd(e.target.value)}
                    />
                  </div>
                ) : null}
                <FormField
                  label={t('schedules.overrideReason')}
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                />
                <Button type="submit" variant="outline" disabled={busy}>
                  {t('schedules.addOverride')}
                </Button>
              </form>
            ) : null}
          </section>

          {problem ? (
            <p role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          ) : null}
          <FormError error={failure} />
        </div>
      </SheetContent>
    </Sheet>
  )
}

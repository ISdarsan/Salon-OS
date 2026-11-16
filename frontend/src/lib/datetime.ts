/**
 * Time-zone aware helpers for the scheduling screens.
 *
 * Every timestamp from the API is an absolute instant (ISO with offset). People think in the branch's local time,
 * so we convert at the edges only: instants -> branch-local text for display, branch-local text -> instants when
 * submitting. If a branch has no timezone configured the device's zone is used, and the UI says so; nothing is
 * assumed silently.
 */

export function deviceTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
}

/** Minutes the zone is ahead of UTC at the given instant. */
export function zoneOffsetMinutes(instantMs: number, timeZone: string): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(new Date(instantMs))
  const get = (type: string) => Number(parts.find((p) => p.type === type)?.value)
  const asUtc = Date.UTC(get('year'), get('month') - 1, get('day'), get('hour'), get('minute'), get('second'))
  return Math.round((asUtc - Math.floor(instantMs / 1000) * 1000) / 60000)
}

/** 'YYYY-MM-DDTHH:mm' wall-clock text in `timeZone` -> the absolute instant. */
export function zonedLocalToInstant(local: string, timeZone: string): Date {
  const [datePart = '', timePart = '00:00'] = local.split('T')
  const [y = 0, m = 1, d = 1] = datePart.split('-').map(Number)
  const [hh = 0, mm = 0] = timePart.split(':').map(Number)
  const guess = Date.UTC(y, m - 1, d, hh, mm)
  const first = guess - zoneOffsetMinutes(guess, timeZone) * 60000
  return new Date(guess - zoneOffsetMinutes(first, timeZone) * 60000)
}

function parts(instant: Date | string, timeZone: string) {
  const formatted = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).formatToParts(new Date(instant))
  const get = (type: string) => formatted.find((p) => p.type === type)?.value ?? '00'
  return { y: get('year'), m: get('month'), d: get('day'), hh: get('hour'), mm: get('minute') }
}

/** 'YYYY-MM-DD' of the instant in the zone. */
export function dateKey(instant: Date | string, timeZone: string): string {
  const p = parts(instant, timeZone)
  return `${p.y}-${p.m}-${p.d}`
}

/** Value for <input type="datetime-local"> showing the instant in the zone. */
export function toLocalInput(instant: Date | string, timeZone: string): string {
  const p = parts(instant, timeZone)
  return `${p.y}-${p.m}-${p.d}T${p.hh}:${p.mm}`
}

export function addDays(key: string, days: number): string {
  const [y = 0, m = 1, d = 1] = key.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10)
}

/** ISO weekday of a 'YYYY-MM-DD' key: Monday = 1 ... Sunday = 7. */
export function isoWeekday(key: string): number {
  const [y = 0, m = 1, d = 1] = key.split('-').map(Number)
  const day = new Date(Date.UTC(y, m - 1, d)).getUTCDay()
  return day === 0 ? 7 : day
}

export function startOfWeek(key: string): string {
  return addDays(key, 1 - isoWeekday(key))
}

export function startOfMonth(key: string): string {
  return `${key.slice(0, 7)}-01`
}

export function addMonths(key: string, months: number): string {
  const [y = 0, m = 1] = key.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1 + months, 1)).toISOString().slice(0, 10)
}

/** The instant a local calendar day starts in the zone. */
export function dayStart(key: string, timeZone: string): Date {
  return zonedLocalToInstant(`${key}T00:00`, timeZone)
}

export function formatTimeIn(instant: Date | string, timeZone: string, language: string): string {
  return new Intl.DateTimeFormat(language === 'ml' ? 'ml-IN' : 'en-IN', {
    timeZone,
    hour: 'numeric',
    minute: '2-digit',
  }).format(new Date(instant))
}

export function formatDayIn(instant: Date | string, timeZone: string, language: string): string {
  return new Intl.DateTimeFormat(language === 'ml' ? 'ml-IN' : 'en-IN', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
  }).format(new Date(instant))
}

export function formatDateKey(key: string, language: string, options?: Intl.DateTimeFormatOptions): string {
  const [y = 0, m = 1, d = 1] = key.split('-').map(Number)
  return new Intl.DateTimeFormat(language === 'ml' ? 'ml-IN' : 'en-IN', {
    timeZone: 'UTC',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    ...options,
  }).format(new Date(Date.UTC(y, m - 1, d)))
}

/** "10:00:00" -> "10:00" */
export function shortTime(value: string): string {
  return value.slice(0, 5)
}

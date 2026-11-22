import type { Appointment } from '@/types/api'

/** Re-colours a dark region: components inside read the chassis palette instead of the ivory sheet's. */
export const ON_DARK =
  '[--foreground:var(--sidebar-accent-foreground)] [--muted-foreground:oklch(0.76_0.016_85)] [--muted:var(--sidebar-accent)] [--primary:var(--sidebar-primary)] [--primary-foreground:var(--sidebar-primary-foreground)] [--border:var(--sidebar-border)] [--card:var(--sidebar-accent)]'

export interface DaySummary {
  /** Appointments still on the day's books (not cancelled, not no-show). */
  total: number
  done: number
  inService: number
  upcoming: number
  setAside: number
  /** Share of the day's appointments completed, 0 to 1; null when there are none. */
  progress: number | null
}

/** Counts of today's appointments by what they mean for the floor. Cancelled and no-show are set aside, not hidden. */
export function daySummary(appointments: Appointment[]): DaySummary {
  const live = appointments.filter((a) => a.status !== 'CANCELLED' && a.status !== 'NO_SHOW')
  const done = live.filter((a) => a.status === 'COMPLETED').length
  const inService = live.filter((a) => a.status === 'IN_PROGRESS').length
  return {
    total: live.length,
    done,
    inService,
    upcoming: live.length - done - inService,
    setAside: appointments.length - live.length,
    progress: live.length === 0 ? null : done / live.length,
  }
}

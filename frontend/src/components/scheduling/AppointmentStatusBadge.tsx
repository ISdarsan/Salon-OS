import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import type { AppointmentStatus } from '@/types/api'

// Status is always shown as text as well as colour, so it never relies on colour alone.
const STYLES: Record<AppointmentStatus, string> = {
  PENDING: 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300',
  CONFIRMED: 'border-sky-500/40 bg-sky-500/10 text-sky-800 dark:text-sky-300',
  IN_PROGRESS: 'border-violet-500/40 bg-violet-500/10 text-violet-800 dark:text-violet-300',
  COMPLETED: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300',
  CANCELLED: 'border-border bg-muted text-muted-foreground line-through',
  NO_SHOW: 'border-rose-500/40 bg-rose-500/10 text-rose-800 dark:text-rose-300',
}

export function AppointmentStatusBadge({ status, className }: { status: AppointmentStatus; className?: string }) {
  const { t } = useTranslation()
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap',
        STYLES[status],
        className,
      )}
    >
      {t(`apptStatus.${status}`)}
    </span>
  )
}

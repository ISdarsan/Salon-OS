import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { cn } from '@/lib/utils'

/** A raised ivory panel: hairline edge, layered shadow, generous radius. The standard container for a block of content. */
export function Surface({
  title,
  action,
  children,
  className,
  padded = true,
}: {
  title?: string
  action?: ReactNode
  children: ReactNode
  className?: string
  padded?: boolean
}) {
  return (
    <section className={cn('min-w-0 rounded-2xl border bg-card shadow-card', padded && 'p-5', className)}>
      {title || action ? (
        <div className={cn('mb-4 flex items-center justify-between gap-3', !padded && 'px-5 pt-5')}>
          {title ? (
            <h2 className="flex items-center gap-2 text-sm font-semibold tracking-tight">
              <span aria-hidden="true" className="h-4 w-1 rounded-full bg-[var(--copper)]" />
              {title}
            </h2>
          ) : (
            <span />
          )}
          {action}
        </div>
      ) : null}
      {children}
    </section>
  )
}

/** A heading for a block that sits on the sheet itself (no card around it). */
export function SectionHeading({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <h2 className="flex items-center gap-2 text-base font-semibold tracking-tight">
        <span aria-hidden="true" className="h-4 w-1 rounded-full bg-[var(--copper)]" />
        {children}
      </h2>
      {action}
    </div>
  )
}

const TONE: Record<string, string> = {
  neutral: 'bg-accent text-accent-foreground',
  good: 'bg-primary/12 text-primary',
  warn: 'bg-[var(--copper)]/15 text-[var(--copper)]',
}

/**
 * One headline figure. It states its label and value plainly; the optional hint says what it means. With `to` the whole
 * tile is a link that lifts on hover. A warning tone is only for something that genuinely needs a look.
 */
export function MetricTile({
  label,
  value,
  hint,
  icon: Icon,
  tone = 'neutral',
  to,
  order = 0,
}: {
  label: string
  value: ReactNode
  hint?: string | undefined
  icon?: LucideIcon
  tone?: 'neutral' | 'good' | 'warn'
  to?: string
  order?: number
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm text-muted-foreground">{label}</p>
        {Icon ? (
          <span className={cn('grid size-8 shrink-0 place-items-center rounded-lg', TONE[tone])}>
            <Icon className="size-4" aria-hidden="true" />
          </span>
        ) : null}
      </div>
      <p className="mt-2 text-3xl leading-none font-semibold tracking-tight tabular-nums">{value}</p>
      {hint ? <p className="mt-2 text-xs text-muted-foreground">{hint}</p> : null}
    </>
  )
  const cls = cn(
    'reveal block rounded-2xl border bg-card p-4 shadow-card',
    to && 'lift press focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
    tone === 'warn' && 'border-[var(--copper)]/40',
  )
  const style = { ['--i' as string]: order }
  return to ? (
    <Link to={to} className={cls} style={style}>
      {body}
    </Link>
  ) : (
    <div className={cls} style={style}>
      {body}
    </div>
  )
}

/** A strip of filters on a raised panel, so a screen's controls read as one tool instead of loose fields. */
export function FilterBar({
  children,
  className,
  label,
}: {
  children: ReactNode
  className?: string
  label?: string
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn('grid gap-3 rounded-2xl border bg-card p-4 shadow-card md:grid-cols-3', className)}
    >
      {children}
    </div>
  )
}

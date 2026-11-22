import type { ReactNode } from 'react'

/**
 * The top of every routed screen: an optional small label, the title in the display face, a one-line description,
 * and the screen's main actions on the right. Wraps cleanly on a phone.
 */
export function PageHeader({
  title,
  description,
  actions,
  eyebrow,
}: {
  title: string
  description?: string | undefined
  actions?: ReactNode
  eyebrow?: string | undefined
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0 space-y-1.5">
        {eyebrow ? (
          <p className="text-[0.7rem] font-semibold tracking-[0.14em] text-muted-foreground uppercase">{eyebrow}</p>
        ) : null}
        <h1 className="text-3xl leading-tight font-semibold tracking-tight md:text-4xl">{title}</h1>
        {description ? <p className="max-w-2xl text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  )
}

import type { FormEventHandler, ReactNode } from 'react'

/**
 * The shared composition of a stock form: the details and the product lines on the left, and on the right a panel that
 * stays in view with the guidance, any error or confirmation, and the one action. On a phone it stacks, with the action
 * last, so the person always ends on the button.
 */
export function FormShell({
  onSubmit,
  title,
  details,
  lines,
  aside,
}: {
  onSubmit: FormEventHandler<HTMLFormElement>
  title?: string
  details: ReactNode
  lines?: ReactNode
  aside: ReactNode
}) {
  return (
    <form onSubmit={onSubmit} className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_19rem] lg:items-start">
      <div className="space-y-4">
        <div className="space-y-4 rounded-2xl border bg-card p-5 shadow-card">
          {title ? <h2 className="text-base font-semibold tracking-tight">{title}</h2> : null}
          {details}
        </div>
        {lines ? <div className="rounded-2xl border bg-card p-5 shadow-card">{lines}</div> : null}
      </div>
      <aside className="space-y-3 rounded-2xl border bg-card p-5 shadow-raised lg:sticky lg:top-4 [&_button[type=submit]]:w-full">
        {aside}
      </aside>
    </form>
  )
}

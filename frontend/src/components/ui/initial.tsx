/** The person's initial in a charcoal disc: a quiet anchor at the start of a row or card. */
export function Initial({ name }: { name: string | null | undefined }) {
  return (
    <span
      aria-hidden="true"
      className="grid size-10 shrink-0 place-items-center rounded-full bg-sidebar text-sm font-semibold text-sidebar-accent-foreground"
    >
      {(name ?? '?').trim().charAt(0).toUpperCase() || '?'}
    </span>
  )
}

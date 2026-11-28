import { Ellipsis } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useVisibleNav } from '@/hooks/useVisibleNav'
import { cn } from '@/lib/utils'

/** The one action worth a raised button, in order of preference. Only a screen this person may open is used. */
const PRIMARY = ['pos', 'walk-ins'] as const
const SECONDARY = ['schedule', 'my-day', 'bookings', 'invoices', 'my-attendance', 'attendance', 'reports'] as const

/**
 * Phone navigation for Signature: an espresso-plum dock with Home and the everyday screens on either side of a
 * raised champagne-gold primary action; everything else is behind "More". Without a primary action it is five
 * equal tabs.
 */
export function SignatureDock({ onMore }: { onMore: () => void }) {
  const { t } = useTranslation()
  const groups = useVisibleNav()
  const all = groups.flatMap((entry) => entry.items)
  const home = groups[0]?.group === 'home' ? groups[0].items.slice(0, 1) : []
  const primary = PRIMARY.flatMap((id) => all.filter((item) => item.id === id))[0]
  const secondary = SECONDARY.flatMap((id) => all.filter((item) => item.id === id)).filter((item) => item !== primary)
  const fill = [...home, ...secondary, ...all.filter((item) => item !== primary)].filter(
    (item, i, list) => list.indexOf(item) === i,
  )
  const slots = fill.slice(0, primary ? 3 : 4)
  const left = primary ? slots.slice(0, 2) : slots.slice(0, 2)
  const right = primary ? slots.slice(2) : slots.slice(2)

  const tab = cn(
    'flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-1 text-[0.68rem] font-medium text-sidebar-foreground/70 transition-colors focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:outline-none',
  )
  const link = (item: (typeof all)[number]) => (
    <NavLink key={item.id} to={item.to} end className={({ isActive }) => cn(tab, isActive && 'text-sidebar-primary')}>
      <item.icon className="size-5" aria-hidden="true" />
      <span className="max-w-full truncate">{t(item.labelKey)}</span>
    </NavLink>
  )

  return (
    <nav
      aria-label={t('nav.quick')}
      className="fixed inset-x-0 bottom-0 z-30 rounded-t-3xl border-t border-sidebar-border bg-sidebar px-2 pt-1.5 pb-[max(0.5rem,env(safe-area-inset-bottom))] text-sidebar-foreground shadow-overlay md:hidden"
    >
      <div className="mx-auto flex max-w-md items-end">
        {left.map(link)}
        {primary ? (
          <NavLink
            to={primary.to}
            end
            className="group relative -mt-6 flex min-w-20 flex-col items-center gap-1 px-1 text-[0.68rem] font-semibold text-sidebar-primary focus-visible:outline-none"
          >
            <span className="grid size-14 place-items-center rounded-full bg-sidebar-primary text-sidebar-primary-foreground shadow-raised ring-4 ring-sidebar transition-transform group-focus-visible:outline-2 group-focus-visible:outline-offset-4 group-focus-visible:outline-sidebar-ring group-[.active]:ring-sidebar-primary/40 active:scale-95">
              <primary.icon className="size-6" aria-hidden="true" />
            </span>
            <span className="max-w-full truncate">{t(primary.labelKey)}</span>
          </NavLink>
        ) : null}
        {right.map(link)}
        <button type="button" onClick={onMore} className={tab}>
          <Ellipsis className="size-5" aria-hidden="true" />
          <span>{t('nav.more')}</span>
        </button>
      </div>
    </nav>
  )
}

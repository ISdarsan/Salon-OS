import { Scissors } from 'lucide-react'
import type { ReactNode } from 'react'
import { LanguageSwitcher } from '@/components/navigation/LanguageSwitcher'
import { APP_NAME } from '@/config/app'

/** Frame for the pages anyone can open from a link: one column, large touch targets, no staff navigation. */
export function PublicLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col bg-background text-foreground">
      <header className="flex items-center justify-between border-b px-4 py-3 sm:px-8">
        <span className="flex items-center gap-2.5">
          <span className="grid size-9 place-items-center rounded-full bg-primary text-primary-foreground">
            <Scissors className="size-4" aria-hidden="true" />
          </span>
          <span className="font-display text-xl tracking-tight">{APP_NAME}</span>
        </span>
        <LanguageSwitcher />
      </header>
      <main id="main" className="mx-auto w-full max-w-xl flex-1 space-y-5 px-4 py-6 sm:py-10">
        {children}
      </main>
    </div>
  )
}

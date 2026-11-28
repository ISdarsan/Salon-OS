import { Scissors } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LanguageSwitcher } from '@/components/navigation/LanguageSwitcher'
import { APP_NAME } from '@/config/app'

/** Sign-in and registration frame: an espresso-plum screen with the form on an ivory sheet. */
export function AuthLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  return (
    <div className="relative flex min-h-svh flex-col overflow-hidden bg-sidebar text-sidebar-foreground">
      <div
        className="pointer-events-none absolute -top-40 -right-40 size-[34rem] rounded-full border border-sidebar-primary/30"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -top-24 -right-24 size-[26rem] rounded-full border border-sidebar-primary/15"
        aria-hidden="true"
      />
      <header className="relative flex items-center justify-between px-6 py-5 md:px-10">
        <span className="reveal flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-full bg-sidebar-primary text-sidebar-primary-foreground">
            <Scissors className="size-[1.15rem]" aria-hidden="true" />
          </span>
          <span className="font-display text-2xl tracking-tight text-sidebar-accent-foreground">{APP_NAME}</span>
        </span>
        <div className="[--background:var(--sidebar-accent)] [--card:var(--sidebar-accent)] [--foreground:var(--sidebar-accent-foreground)] [--muted-foreground:oklch(0.74_0.016_85)] [--border:var(--sidebar-border)] [--input:var(--sidebar-border)]">
          <LanguageSwitcher />
        </div>
      </header>
      <main className="relative flex flex-1 items-center justify-center px-4 pb-10">
        <div
          className="reveal w-full max-w-md rounded-3xl bg-background p-3 text-foreground shadow-overlay sm:p-5"
          style={{ ['--i' as string]: 2 }}
        >
          {children}
        </div>
      </main>
      <footer
        className="reveal relative px-6 pb-6 text-center text-xs tracking-[0.18em] text-sidebar-foreground/60 uppercase md:px-10 md:text-left"
        style={{ ['--i' as string]: 4 }}
      >
        {t('app.tagline')}
      </footer>
    </div>
  )
}

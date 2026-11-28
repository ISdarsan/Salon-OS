import { ArrowRight, CalendarPlus, Scissors } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/feedback/EmptyState'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useFormatters } from '@/lib/format'
import { portalApi } from '@/services/portalService'
import { AppointmentCard, LinkPendingNotice } from './portalUi'
import { usePortalMe } from './usePortalMe'

/**
 * The portal's landing scene: a welcome and the booking entry point beside the one thing that actually matters on a
 * given day (the next visit, or the invitation to book one), with a small, real taste of the menu below. Nothing
 * here is decorative stock content; every figure and name comes from this salon's own published data.
 */
export function CustomerHomePage() {
  const { t } = useTranslation()
  useDocumentTitle('cportal.nav.home')
  const format = useFormatters()
  const { current } = useOrganization()
  const { organizationId, me } = usePortalMe()
  const linked = me.data?.state === 'linked'
  const upcoming = useResource(
    (signal) => portalApi.appointments(organizationId, 'upcoming', signal),
    [organizationId],
    !!organizationId && linked,
  )
  const catalogue = useResource(
    (signal) => portalApi.catalogue(organizationId, undefined, signal),
    [organizationId],
    !!organizationId,
  )
  const next = upcoming.data?.items[0]
  const taste = (catalogue.data?.services ?? []).slice(0, 3)

  return (
    <section className="page-enter space-y-14">
      {/* No boxed hero: the opening is built from type, rhythm and a single rule, not a filled panel. */}
      <div className="grid gap-10 border-b pb-10 lg:grid-cols-[minmax(0,1fr)_1px_18rem] lg:items-start lg:gap-10">
        <div className="max-w-xl space-y-6">
          {current?.name ? (
            <p className="reveal flex items-center gap-3 text-xs font-semibold tracking-[0.22em] text-muted-foreground uppercase" style={{ ['--i' as string]: 0 }}>
              <span aria-hidden="true" className="h-px w-8 bg-[var(--copper)]" />
              {current.name}
            </p>
          ) : null}
          <h1 className="reveal hero-title text-5xl leading-[1.02] md:text-7xl" style={{ ['--i' as string]: 1 }}>
            {me.data?.customer_name ? t('cportal.welcomeName', { name: me.data.customer_name }) : t('cportal.welcome')}
          </h1>
          <p className="reveal max-w-sm text-base text-muted-foreground" style={{ ['--i' as string]: 3 }}>
            {t('cportal.welcomeText')}
          </p>
          <div className="reveal flex flex-wrap items-center gap-x-8 gap-y-3 pt-2" style={{ ['--i' as string]: 4 }}>
            <Link
              to="/customer/book"
              className="press lift inline-flex h-14 items-center gap-2.5 rounded-xl bg-[var(--copper)] px-6 text-base font-semibold text-white focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              <CalendarPlus className="size-5" aria-hidden="true" />
              {t('cportal.bookNow')}
            </Link>
            <Link
              to="/customer/services"
              className="group inline-flex items-center gap-1.5 text-base font-medium underline-offset-4 hover:underline"
            >
              {t('cportal.browseServices')}
              <ArrowRight className="size-4 transition-transform group-hover:translate-x-1" aria-hidden="true" />
            </Link>
          </div>
        </div>

        <span aria-hidden="true" className="hidden h-full bg-border lg:block" />

        <div className="reveal space-y-3" style={{ ['--i' as string]: 2 }}>
          <p className="text-xs font-semibold tracking-[0.2em] text-muted-foreground uppercase">
            {t('cportal.nextAppointment')}
          </p>
          {next ? (
            <ul>
              <AppointmentCard appointment={next} organizationId={organizationId} onChanged={upcoming.reload} featured />
            </ul>
          ) : (
            <Link to="/customer/book" className="group block space-y-2">
              <span className="hero-title block text-4xl leading-none text-muted-foreground/40">—</span>
              <span className="block text-sm text-muted-foreground">{t('cportal.noUpcomingTitle')}</span>
              <span className="inline-flex items-center gap-1 text-sm font-medium text-primary underline-offset-4 group-hover:underline">
                {t('cportal.bookNow')}
                <ArrowRight className="size-3.5 transition-transform group-hover:translate-x-1" aria-hidden="true" />
              </span>
            </Link>
          )}
        </div>
      </div>

      <LinkPendingNotice me={me.data} />

      {taste.length > 0 ? (
        <section aria-labelledby="taste-heading" className="reveal space-y-4" style={{ ['--i' as string]: 2 }}>
          <div className="flex items-end justify-between gap-3">
            <div>
              <p className="text-xs font-semibold tracking-[0.16em] text-muted-foreground uppercase">
                {t('cportal.menuEyebrow')}
              </p>
              <h2 id="taste-heading" className="hero-title text-2xl md:text-3xl">
                {t('cportal.menuHeading')}
              </h2>
            </div>
            <Link
              to="/customer/services"
              className="hidden shrink-0 items-center gap-1 text-sm font-medium text-primary underline-offset-4 hover:underline md:inline-flex"
            >
              {t('cportal.menuSeeAll')}
              <ArrowRight className="size-4" aria-hidden="true" />
            </Link>
          </div>
          <ul className="divide-y rounded-2xl border bg-card shadow-card">
            {taste.map((service) => {
              const variant = service.variants[0]
              return (
                <li key={service.id}>
                  <Link
                    to="/customer/services"
                    className="group flex items-center justify-between gap-4 px-5 py-4 transition-[background-color,transform] duration-200 hover:translate-x-1 hover:bg-accent/40"
                  >
                    <div className="min-w-0">
                      <p className="font-heading text-lg">{service.name}</p>
                      {service.description ? (
                        <p className="truncate text-sm text-muted-foreground">{service.description}</p>
                      ) : null}
                    </div>
                    <span className="flex shrink-0 items-center gap-2 text-sm font-semibold tabular-nums text-muted-foreground group-hover:text-foreground">
                      {variant?.price != null
                        ? `${variant.price_is_starting ? `${t('cportal.priceFrom')} ` : ''}${format.currency(Number(variant.price))}`
                        : t('cportal.priceNotPublished')}
                      <ArrowRight
                        className="size-3.5 -translate-x-1 opacity-0 transition-[transform,opacity] duration-200 group-hover:translate-x-0 group-hover:opacity-100"
                        aria-hidden="true"
                      />
                    </span>
                  </Link>
                </li>
              )
            })}
          </ul>
          <Link
            to="/customer/services"
            className="inline-flex items-center gap-1 text-sm font-medium text-primary underline-offset-4 hover:underline md:hidden"
          >
            {t('cportal.menuSeeAll')}
            <ArrowRight className="size-4" aria-hidden="true" />
          </Link>
        </section>
      ) : catalogue.data && !catalogue.loading ? (
        <EmptyState
          icon={Scissors}
          title={t('cportal.noServicesTitle')}
          description={t('cportal.noServicesDescription')}
        />
      ) : null}

      <p className="text-sm text-muted-foreground">
        <Link to="/customer/privacy" className="underline-offset-4 hover:underline">
          {t('cportal.privacyLink')}
        </Link>
      </p>
    </section>
  )
}

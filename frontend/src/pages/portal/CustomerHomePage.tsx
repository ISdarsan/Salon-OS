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
    <section className="page-enter space-y-10">
      <div className="relative overflow-hidden rounded-[2rem] bg-primary text-primary-foreground shadow-raised md:rounded-[2.5rem]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-32 -right-24 size-[26rem] rounded-full border border-primary-foreground/15"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-16 -right-8 size-[17rem] rounded-full border border-primary-foreground/10"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-28 -left-10 size-72 rounded-full bg-[var(--copper)]/20 blur-3xl"
        />
        <div className="relative grid gap-8 p-6 md:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] md:items-center md:gap-10 md:p-12 lg:p-14">
          <div className="reveal max-w-xl space-y-4" style={{ ['--i' as string]: 0 }}>
            {current?.name ? (
              <p className="text-xs font-semibold tracking-[0.2em] text-primary-foreground/60 uppercase">
                {current.name}
              </p>
            ) : null}
            <h1 className="hero-title text-4xl leading-[1.04] md:text-6xl">
              {me.data?.customer_name ? t('cportal.welcomeName', { name: me.data.customer_name }) : t('cportal.welcome')}
            </h1>
            <p className="max-w-sm text-base text-primary-foreground/75">{t('cportal.welcomeText')}</p>
            <div className="flex flex-wrap gap-3 pt-2">
              <Link
                to="/customer/book"
                className="press lift inline-flex h-14 items-center gap-2.5 rounded-xl bg-[var(--copper)] px-5 text-base font-semibold text-white focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none"
              >
                <CalendarPlus className="size-5" aria-hidden="true" />
                {t('cportal.bookNow')}
              </Link>
              <Link
                to="/customer/services"
                className="press inline-flex h-14 items-center gap-2.5 rounded-xl bg-primary-foreground/12 px-5 text-base font-medium transition-colors hover:bg-primary-foreground/20 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none"
              >
                <Scissors className="size-5" aria-hidden="true" />
                {t('cportal.browseServices')}
              </Link>
            </div>
          </div>

          <div className="reveal" style={{ ['--i' as string]: 1 }}>
            <p className="mb-3 text-xs font-semibold tracking-[0.18em] text-primary-foreground/55 uppercase">
              {t('cportal.nextAppointment')}
            </p>
            {next ? (
              <ul>
                <AppointmentCard appointment={next} organizationId={organizationId} onChanged={upcoming.reload} featured />
              </ul>
            ) : (
              <Link
                to="/customer/book"
                className="press lift block rounded-[1.75rem] border border-dashed border-primary-foreground/25 bg-primary-foreground/5 p-8 text-center backdrop-blur-sm transition-colors hover:bg-primary-foreground/10 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none"
              >
                <CalendarPlus className="mx-auto mb-3 size-8 text-primary-foreground/70" aria-hidden="true" />
                <p className="font-medium">{t('cportal.noUpcomingTitle')}</p>
                <p className="mt-1 text-sm text-primary-foreground/70">{t('cportal.noUpcomingDescription')}</p>
              </Link>
            )}
          </div>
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
                    className="group flex items-center justify-between gap-4 px-5 py-4 transition-colors hover:bg-accent/40"
                  >
                    <div className="min-w-0">
                      <p className="font-heading text-lg">{service.name}</p>
                      {service.description ? (
                        <p className="truncate text-sm text-muted-foreground">{service.description}</p>
                      ) : null}
                    </div>
                    <span className="shrink-0 text-sm font-semibold tabular-nums text-muted-foreground group-hover:text-foreground">
                      {variant?.price != null
                        ? `${variant.price_is_starting ? `${t('cportal.priceFrom')} ` : ''}${format.currency(Number(variant.price))}`
                        : t('cportal.priceNotPublished')}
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

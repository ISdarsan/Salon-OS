import { Footprints, UserRound } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DataBoundary } from '@/components/DataBoundary'
import { AppointmentSheet } from '@/components/scheduling/AppointmentSheet'
import { BookingSheet } from '@/components/scheduling/BookingSheet'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/ui/page-header'
import { useBranch } from '@/features/branch/useBranch'
import { useOrganization } from '@/features/organization/useOrganization'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { useResource } from '@/hooks/useResource'
import { useSchedulingZone } from '@/hooks/useSchedulingZone'
import { addDays, dateKey, dayStart, formatTimeIn } from '@/lib/datetime'
import { cn } from '@/lib/utils'
import { appointmentApi } from '@/services/phase4Service'
import type { ServiceState } from '@/types/api'

// Where a walk-in sits in the queue. Anything not yet started counts as waiting.
const LANES: { key: 'waiting' | 'in_service' | 'done'; states: ServiceState[]; dot: string }[] = [
  { key: 'waiting', states: ['waiting', 'scheduled', 'awaiting_confirmation'], dot: 'bg-[var(--copper)]' },
  { key: 'in_service', states: ['in_service'], dot: 'bg-primary' },
  { key: 'done', states: ['done', 'closed'], dot: 'bg-muted-foreground' },
]

/** Today's walk-ins for the selected branch as a queue: who is waiting, who is being served, who is done. */
export function WalkInsPage() {
  const { t, i18n } = useTranslation()
  useDocumentTitle('nav.walkIns')
  const { current } = useOrganization()
  const { selectedBranchId } = useBranch()
  const { timeZone } = useSchedulingZone()
  const organizationId = current?.id ?? ''
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [registering, setRegistering] = useState(false)

  const [today] = useState(() => dateKey(new Date(), timeZone))
  const queue = useResource(
    (signal) =>
      appointmentApi.list(
        organizationId,
        {
          source: ['walk_in'],
          from: dayStart(today, timeZone).toISOString(),
          to: dayStart(addDays(today, 1), timeZone).toISOString(),
          limit: 200,
          ...(selectedBranchId ? { branch_id: selectedBranchId } : {}),
        },
        signal,
      ),
    [organizationId, selectedBranchId, today, timeZone],
    !!organizationId,
  )
  const selected = queue.data?.items.find((a) => a.id === selectedId) ?? null

  return (
    <section className="space-y-5">
      <PageHeader
        title={t('walkIns.title')}
        description={t('walkIns.description')}
        actions={
          <>
            <Button variant="outline" onClick={queue.reload}>
              {t('walkIns.refresh')}
            </Button>
            <Button onClick={() => setRegistering(true)}>{t('walkIns.register')}</Button>
          </>
        }
      />
      <DataBoundary
        resource={queue}
        isEmpty={(page) => page.items.length === 0}
        emptyIcon={Footprints}
        emptyTitle={t('walkIns.emptyTitle')}
        emptyDescription={t('walkIns.emptyDescription')}
        loadFailed={t('walkIns.loadFailed')}
      >
        {(page) => (
          <div className="grid gap-4 lg:grid-cols-3">
            {LANES.map((lane) => {
              const items = page.items.filter((i) => lane.states.includes(i.service_state))
              return (
                <section
                  key={lane.key}
                  aria-label={t(`serviceState.${lane.key}`)}
                  className="min-w-0 rounded-2xl border bg-muted/40 p-3"
                >
                  <h2 className="flex items-center justify-between px-2 py-1.5 text-sm font-semibold">
                    <span className="flex items-center gap-2">
                      <span aria-hidden="true" className={cn('size-2 rounded-full', lane.dot)} />
                      {t(`serviceState.${lane.key}`)}
                    </span>
                    <span className="rounded-full bg-card px-2 py-0.5 text-xs text-muted-foreground tabular-nums shadow-card">
                      {items.length}
                    </span>
                  </h2>
                  <ul className="mt-2 space-y-2">
                    {items.map((item) => (
                      <li key={item.id} className="pop-in">
                        <button
                          type="button"
                          onClick={() => setSelectedId(item.id)}
                          className="lift press block w-full rounded-xl border bg-card p-3 text-left shadow-card focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                        >
                          <span className="flex items-baseline justify-between gap-2">
                            <span className="font-medium">
                              {item.customer?.full_name ?? t('calendar.unknownCustomer')}
                            </span>
                            <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                              <span className="sr-only">{t('walkIns.columns.arrived')}: </span>
                              {item.arrival_at
                                ? formatTimeIn(item.arrival_at, item.timezone ?? timeZone, i18n.language)
                                : '—'}
                            </span>
                          </span>
                          <span className="mt-1 block text-sm text-muted-foreground">
                            {item.services.map((s) => s.name).join(', ')}
                          </span>
                          <span className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
                            <UserRound className="size-3.5" aria-hidden="true" />
                            {item.staff?.name ??
                              (item.requested_staff
                                ? t('requests.preferred', { name: item.requested_staff.name })
                                : t('calendar.unassigned'))}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {items.length === 0 ? <p className="px-2 py-4 text-sm text-muted-foreground">—</p> : null}
                </section>
              )
            })}
          </div>
        )}
      </DataBoundary>
      {selected ? (
        <AppointmentSheet
          key={selected.id}
          organizationId={organizationId}
          appointment={selected}
          onClose={() => setSelectedId(null)}
          onChanged={queue.reload}
        />
      ) : null}
      {registering ? (
        <BookingSheet
          organizationId={organizationId}
          mode="walk-in"
          onClose={() => setRegistering(false)}
          onSaved={() => {
            setRegistering(false)
            queue.reload()
          }}
        />
      ) : null}
    </section>
  )
}
